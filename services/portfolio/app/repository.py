from datetime import date
from decimal import Decimal
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg_pool import AsyncConnectionPool

from libs.common import to_decimal


class PortfolioAlreadyExistsError(Exception):
    pass


class AccountClosedError(Exception):
    pass


async def create_portfolio(
    pool: AsyncConnectionPool,
    user_id: UUID,
    initial_capital: Decimal,
) -> dict:
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (str(user_id),))

                cur_closed = await conn.execute(
                    "SELECT 1 FROM closed_accounts WHERE user_id = %s",
                    (user_id,),
                )
                if await cur_closed.fetchone():
                    raise AccountClosedError("account chiuso, impossibile aprire un portafoglio")

                cur = await conn.execute(
                    """
                    INSERT INTO portfolios (user_id, initial_capital, cash_balance)
                    VALUES (%s, %s, %s)
                    RETURNING user_id, status, initial_capital, cash_balance, created_at, closed_at
                    """,
                    (user_id, initial_capital, initial_capital),
                )
                row = await cur.fetchone()
                return dict(row)
    except UniqueViolation as exc:
        raise PortfolioAlreadyExistsError("portafoglio gia esistente per questo utente") from exc


async def get_portfolio(pool: AsyncConnectionPool, user_id: UUID) -> dict | None:
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur = await conn.execute(
                """
                SELECT user_id, status, initial_capital, cash_balance, created_at, closed_at
                FROM portfolios
                WHERE user_id = %s
                """,
                (user_id,),
            )
            pf = await cur.fetchone()
            if pf is None:
                return None

            pos_cur = await conn.execute(
                """
                SELECT symbol, shares
                FROM holdings
                WHERE user_id = %s AND shares > 0
                ORDER BY symbol ASC
                """,
                (user_id,),
            )
            positions = [dict(r) for r in await pos_cur.fetchall()]
            result = dict(pf)
            result["positions"] = positions
            return result


async def close_portfolio(pool: AsyncConnectionPool, user_id: UUID) -> bool:
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (str(user_id),))
            await conn.execute(
                "INSERT INTO closed_accounts (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING",
                (user_id,),
            )
            cur = await conn.execute(
                "SELECT status FROM portfolios WHERE user_id = %s FOR UPDATE",
                (user_id,),
            )
            pf = await cur.fetchone()
            if pf is None:
                return False
            if pf["status"] == "ACTIVE":
                await conn.execute(
                    """
                    UPDATE portfolios
                    SET status = 'CLOSED', closed_at = NOW(), updated_at = NOW()
                    WHERE user_id = %s
                    """,
                    (user_id,),
                )
            return True


async def get_trade_execution(pool: AsyncConnectionPool, order_id: UUID) -> dict | None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            """
            SELECT order_id, status, rejection_code, resulting_cash, resulting_shares
            FROM trade_executions
            WHERE order_id = %s
            """,
            (order_id,),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def execute_trade_tx(
    pool: AsyncConnectionPool,
    *,
    order_id: UUID,
    user_id: UUID,
    symbol: str,
    side: str,
    quantity: int,
    unit_price: Decimal,
    price_date: date | None,
) -> tuple[dict, bool]:
    total_amount = to_decimal(unit_price * Decimal(quantity))

    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                cur_exec = await conn.execute(
                    """
                    SELECT order_id, status, rejection_code, resulting_cash, resulting_shares
                    FROM trade_executions
                    WHERE order_id = %s
                    """,
                    (order_id,),
                )
                existing = await cur_exec.fetchone()
                if existing:
                    return dict(existing), True

                cur_pf = await conn.execute(
                    """
                    SELECT user_id, status, cash_balance
                    FROM portfolios
                    WHERE user_id = %s
                    FOR UPDATE
                    """,
                    (user_id,),
                )
                pf = await cur_pf.fetchone()

                cur_exec_2 = await conn.execute(
                    """
                    SELECT order_id, status, rejection_code, resulting_cash, resulting_shares
                    FROM trade_executions
                    WHERE order_id = %s
                    """,
                    (order_id,),
                )
                existing_2 = await cur_exec_2.fetchone()
                if existing_2:
                    return dict(existing_2), True

                current_shares = 0
                if pf is not None:
                    cur_pos = await conn.execute(
                        """
                        SELECT shares
                        FROM holdings
                        WHERE user_id = %s AND symbol = %s
                        FOR UPDATE
                        """,
                        (user_id, symbol),
                    )
                    pos = await cur_pos.fetchone()
                    current_shares = int(pos["shares"]) if pos else 0

                rejection_code = ""
                if pf is None:
                    rejection_code = "PORTFOLIO_NOT_FOUND"
                    resulting_cash = Decimal("0.0000")
                    resulting_shares = 0
                elif pf["status"] != "ACTIVE":
                    rejection_code = "PORTFOLIO_CLOSED"
                    resulting_cash = to_decimal(pf["cash_balance"])
                    resulting_shares = current_shares
                elif side == "BUY" and to_decimal(pf["cash_balance"]) < total_amount:
                    rejection_code = "INSUFFICIENT_FUNDS"
                    resulting_cash = to_decimal(pf["cash_balance"])
                    resulting_shares = current_shares
                elif side == "SELL" and current_shares < quantity:
                    rejection_code = "INSUFFICIENT_HOLDINGS"
                    resulting_cash = to_decimal(pf["cash_balance"])
                    resulting_shares = current_shares
                else:
                    cash_now = to_decimal(pf["cash_balance"])
                    if side == "BUY":
                        resulting_cash = to_decimal(cash_now - total_amount)
                        resulting_shares = current_shares + quantity
                    else:
                        resulting_cash = to_decimal(cash_now + total_amount)
                        resulting_shares = current_shares - quantity

                    await conn.execute(
                        """
                        UPDATE portfolios
                        SET cash_balance = %s, updated_at = NOW()
                        WHERE user_id = %s
                        """,
                        (resulting_cash, user_id),
                    )
                    await conn.execute(
                        """
                        INSERT INTO holdings (user_id, symbol, shares, updated_at)
                        VALUES (%s, %s, %s, NOW())
                        ON CONFLICT (user_id, symbol) DO UPDATE SET
                            shares = EXCLUDED.shares,
                            updated_at = NOW()
                        """,
                        (user_id, symbol, resulting_shares),
                    )

                exec_status = "REJECTED" if rejection_code else "FILLED"
                cur_saved = await conn.execute(
                    """
                    INSERT INTO trade_executions (
                        order_id, user_id, symbol, side, quantity, unit_price,
                        total_amount, price_date, status, rejection_code,
                        resulting_cash, resulting_shares
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING order_id, status, rejection_code, resulting_cash, resulting_shares
                    """,
                    (
                        order_id,
                        user_id,
                        symbol,
                        side,
                        quantity,
                        unit_price,
                        total_amount,
                        price_date,
                        exec_status,
                        rejection_code,
                        resulting_cash,
                        resulting_shares,
                    ),
                )
                saved = await cur_saved.fetchone()
                return dict(saved), False
    except UniqueViolation:
        existing = await get_trade_execution(pool, order_id)
        if existing is not None:
            return existing, True
        raise
