from datetime import date
from decimal import Decimal
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg_pool import AsyncConnectionPool


class IdempotencyDuplicateError(Exception):
    pass


ORDER_COLUMNS = """
    order_id, idempotency_key, payload_hash, user_id, symbol, side, quantity,
    unit_price, total_amount, price_date, price_is_stale, status,
    rejection_code, resulting_cash, resulting_shares, created_at, updated_at
"""


async def get_by_idempotency_key(pool: AsyncConnectionPool, idempotency_key: UUID) -> dict | None:
    query = f"SELECT {ORDER_COLUMNS} FROM orders WHERE idempotency_key = %s"
    async with pool.connection() as conn:
        cur = await conn.execute(query, (idempotency_key,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_by_order_id(pool: AsyncConnectionPool, order_id: UUID) -> dict | None:
    query = f"SELECT {ORDER_COLUMNS} FROM orders WHERE order_id = %s"
    async with pool.connection() as conn:
        cur = await conn.execute(query, (order_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def list_by_user(pool: AsyncConnectionPool, user_id: UUID) -> list[dict]:
    query = f"SELECT {ORDER_COLUMNS} FROM orders WHERE user_id = %s ORDER BY created_at DESC"
    async with pool.connection() as conn:
        cur = await conn.execute(query, (user_id,))
        return [dict(r) for r in await cur.fetchall()]


async def insert_order(
    pool: AsyncConnectionPool,
    *,
    order_id: UUID,
    idempotency_key: UUID,
    payload_hash: str,
    user_id: UUID,
    symbol: str,
    side: str,
    quantity: int,
    unit_price: Decimal | None,
    total_amount: Decimal | None,
    price_date: date | None,
    price_is_stale: bool,
    status: str,
    rejection_code: str | None = None,
) -> dict:
    query = f"""
        INSERT INTO orders (
            order_id, idempotency_key, payload_hash, user_id, symbol, side, quantity,
            unit_price, total_amount, price_date, price_is_stale, status, rejection_code
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING {ORDER_COLUMNS}
    """
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                cur = await conn.execute(
                    query,
                    (
                        order_id,
                        idempotency_key,
                        payload_hash,
                        user_id,
                        symbol,
                        side,
                        quantity,
                        unit_price,
                        total_amount,
                        price_date,
                        price_is_stale,
                        status,
                        rejection_code,
                    ),
                )
                row = await cur.fetchone()
                return dict(row)
    except UniqueViolation as exc:
        raise IdempotencyDuplicateError("chiave di idempotenza gia presente") from exc


async def finalize_order(
    pool: AsyncConnectionPool,
    *,
    order_id: UUID,
    status: str,
    rejection_code: str | None,
    resulting_cash: Decimal,
    resulting_shares: int,
) -> dict:
    update_sql = f"""
        UPDATE orders
        SET status = %s,
            rejection_code = %s,
            resulting_cash = %s,
            resulting_shares = %s,
            updated_at = NOW()
        WHERE order_id = %s AND status = 'INITIATED'
        RETURNING {ORDER_COLUMNS}
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                update_sql,
                (status, rejection_code or None, resulting_cash, resulting_shares, order_id),
            )
            row = await cur.fetchone()
            if row:
                return dict(row)
            fallback = await conn.execute(
                f"SELECT {ORDER_COLUMNS} FROM orders WHERE order_id = %s",
                (order_id,),
            )
            existing = await fallback.fetchone()
            return dict(existing)
