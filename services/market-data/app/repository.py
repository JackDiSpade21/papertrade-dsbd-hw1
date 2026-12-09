from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg_pool import AsyncConnectionPool

from .providers import DailyBar


class WatchlistDuplicateError(Exception):
    pass


async def insert_watchlist_entry(pool: AsyncConnectionPool, user_id: UUID, symbol: str) -> dict:
    query = """
        INSERT INTO watchlist_entries (user_id, symbol)
        VALUES (%s, %s)
        RETURNING user_id, symbol, added_at
    """
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                cur = await conn.execute(query, (user_id, symbol))
                row = await cur.fetchone()
                return dict(row)
    except UniqueViolation as exc:
        raise WatchlistDuplicateError("simbolo gia presente in watchlist") from exc


async def list_watchlist_entries(pool: AsyncConnectionPool, user_id: UUID) -> list[dict]:
    query = """
        SELECT user_id, symbol, added_at
        FROM watchlist_entries
        WHERE user_id = %s
        ORDER BY added_at ASC
    """
    async with pool.connection() as conn:
        cur = await conn.execute(query, (user_id,))
        return [dict(r) for r in await cur.fetchall()]


async def delete_watchlist_entry(pool: AsyncConnectionPool, user_id: UUID, symbol: str) -> None:
    query = "DELETE FROM watchlist_entries WHERE user_id = %s AND symbol = %s"
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(query, (user_id, symbol))


async def list_distinct_watched_symbols(pool: AsyncConnectionPool) -> list[str]:
    query = "SELECT DISTINCT symbol FROM watchlist_entries ORDER BY symbol ASC"
    async with pool.connection() as conn:
        cur = await conn.execute(query)
        rows = await cur.fetchall()
        return [r["symbol"] for r in rows]


async def symbol_has_bars(pool: AsyncConnectionPool, symbol: str) -> bool:
    query = "SELECT 1 FROM daily_bars WHERE symbol = %s LIMIT 1"
    async with pool.connection() as conn:
        cur = await conn.execute(query, (symbol,))
        return (await cur.fetchone()) is not None


async def save_bars_and_mark_ok(pool: AsyncConnectionPool, symbol: str, bars: list[DailyBar]) -> None:
    upsert_bar_sql = """
        INSERT INTO daily_bars (
            symbol, trading_date, open_price, high_price, low_price, close_price, volume, ingested_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (symbol, trading_date) DO UPDATE SET
            open_price = EXCLUDED.open_price,
            high_price = EXCLUDED.high_price,
            low_price = EXCLUDED.low_price,
            close_price = EXCLUDED.close_price,
            volume = EXCLUDED.volume,
            ingested_at = NOW()
    """
    state_sql = """
        INSERT INTO symbol_ingestion_state (symbol, sync_status, last_attempt_at, last_success_at, last_error)
        VALUES (%s, 'OK', NOW(), NOW(), NULL)
        ON CONFLICT (symbol) DO UPDATE SET
            sync_status = 'OK',
            last_attempt_at = NOW(),
            last_success_at = NOW(),
            last_error = NULL
    """
    rows = [
        (
            b.symbol,
            b.trading_date,
            b.open_price,
            b.high_price,
            b.low_price,
            b.close_price,
            b.volume,
        )
        for b in bars
    ]
    async with pool.connection() as conn:
        async with conn.transaction():
            if rows:
                async with conn.cursor() as cur:
                    await cur.executemany(upsert_bar_sql, rows)
            await conn.execute(state_sql, (symbol,))


async def mark_sync_degraded(pool: AsyncConnectionPool, symbol: str, error_msg: str) -> None:
    query = """
        INSERT INTO symbol_ingestion_state (symbol, sync_status, last_attempt_at, last_success_at, last_error)
        VALUES (%s, 'DEGRADED', NOW(), NULL, %s)
        ON CONFLICT (symbol) DO UPDATE SET
            sync_status = 'DEGRADED',
            last_attempt_at = NOW(),
            last_error = EXCLUDED.last_error
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(query, (symbol, error_msg[:500]))


async def get_latest_bar(pool: AsyncConnectionPool, symbol: str) -> dict | None:
    query = """
        SELECT
            b.symbol, b.trading_date, b.open_price, b.high_price,
            b.low_price, b.close_price, b.volume,
            COALESCE(s.sync_status, 'OK') AS sync_status,
            s.last_success_at
        FROM daily_bars b
        LEFT JOIN symbol_ingestion_state s ON s.symbol = b.symbol
        WHERE b.symbol = %s
        ORDER BY b.trading_date DESC
        LIMIT 1
    """
    async with pool.connection() as conn:
        cur = await conn.execute(query, (symbol,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_recent_bars(pool: AsyncConnectionPool, symbol: str, limit: int) -> list[dict]:
    query = """
        SELECT trading_date, open_price, high_price, low_price, close_price, volume
        FROM daily_bars
        WHERE symbol = %s
        ORDER BY trading_date DESC
        LIMIT %s
    """
    async with pool.connection() as conn:
        cur = await conn.execute(query, (symbol, limit))
        return [dict(r) for r in await cur.fetchall()]


async def get_ingestion_state(pool: AsyncConnectionPool, symbol: str) -> dict | None:
    query = "SELECT symbol, sync_status, last_attempt_at, last_success_at, last_error FROM symbol_ingestion_state WHERE symbol = %s"
    async with pool.connection() as conn:
        cur = await conn.execute(query, (symbol,))
        row = await cur.fetchone()
        return dict(row) if row else None
