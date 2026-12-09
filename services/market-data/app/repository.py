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
    query = "SELECT user_id, symbol, added_at FROM watchlist_entries WHERE user_id = %s ORDER BY added_at ASC"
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
        return [r["symbol"] for r in await cur.fetchall()]


async def symbol_has_bars(pool: AsyncConnectionPool, symbol: str) -> bool:
    query = "SELECT 1 FROM daily_bars WHERE symbol = %s LIMIT 1"
    async with pool.connection() as conn:
        cur = await conn.execute(query, (symbol,))
        return (await cur.fetchone()) is not None


async def upsert_daily_bars(pool: AsyncConnectionPool, bars: list[DailyBar]) -> None:
    if not bars:
        return
    sql = """
        INSERT INTO daily_bars (symbol, trading_date, open_price, high_price, low_price, close_price, volume, ingested_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (symbol, trading_date) DO UPDATE SET
            open_price = EXCLUDED.open_price, high_price = EXCLUDED.high_price,
            low_price = EXCLUDED.low_price, close_price = EXCLUDED.close_price,
            volume = EXCLUDED.volume, ingested_at = NOW()
    """
    rows = [(b.symbol, b.trading_date, b.open_price, b.high_price, b.low_price, b.close_price, b.volume) for b in bars]
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.executemany(sql, rows)


async def mark_sync_ok(pool: AsyncConnectionPool, symbol: str) -> None:
    sql = """
        INSERT INTO symbol_ingestion_state (symbol, sync_status, last_attempt_at, last_success_at, last_error)
        VALUES (%s, 'OK', NOW(), NOW(), NULL)
        ON CONFLICT (symbol) DO UPDATE SET sync_status = 'OK', last_attempt_at = NOW(), last_success_at = NOW(), last_error = NULL
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(sql, (symbol,))


async def mark_sync_degraded(pool: AsyncConnectionPool, symbol: str, error_msg: str) -> None:
    sql = """
        INSERT INTO symbol_ingestion_state (symbol, sync_status, last_attempt_at, last_success_at, last_error)
        VALUES (%s, 'DEGRADED', NOW(), NULL, %s)
        ON CONFLICT (symbol) DO UPDATE SET sync_status = 'DEGRADED', last_attempt_at = NOW(), last_error = EXCLUDED.last_error
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(sql, (symbol, error_msg[:500]))


async def get_latest_bar(pool: AsyncConnectionPool, symbol: str) -> dict | None:
    sql = """
        SELECT b.symbol, b.trading_date, b.open_price, b.high_price, b.low_price, b.close_price, b.volume,
               COALESCE(s.sync_status, 'OK') AS sync_status, s.last_success_at
        FROM daily_bars b LEFT JOIN symbol_ingestion_state s ON s.symbol = b.symbol
        WHERE b.symbol = %s ORDER BY b.trading_date DESC LIMIT 1
    """
    async with pool.connection() as conn:
        cur = await conn.execute(sql, (symbol,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_recent_bars(pool: AsyncConnectionPool, symbol: str, limit: int) -> list[dict]:
    sql = "SELECT trading_date, open_price, high_price, low_price, close_price, volume FROM daily_bars WHERE symbol = %s ORDER BY trading_date DESC LIMIT %s"
    async with pool.connection() as conn:
        cur = await conn.execute(sql, (symbol, limit))
        return [dict(r) for r in await cur.fetchall()]


async def get_ingestion_state(pool: AsyncConnectionPool, symbol: str) -> dict | None:
    sql = "SELECT symbol, sync_status, last_attempt_at, last_success_at, last_error FROM symbol_ingestion_state WHERE symbol = %s"
    async with pool.connection() as conn:
        cur = await conn.execute(sql, (symbol,))
        row = await cur.fetchone()
        return dict(row) if row else None
