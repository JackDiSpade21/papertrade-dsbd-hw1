import asyncio
import logging
import re
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from libs.common import log_json, to_decimal, to_money_str

from . import clients, providers, repository
from .config import BACKFILL_DAYS, SERVICE_NAME, STALE_MAX_MISSED_WEEKDAYS

logger = logging.getLogger(SERVICE_NAME)
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,16}$")


class InvalidSymbolError(Exception):
    pass


class UserNotFoundError(Exception):
    pass


class PriceNotFoundError(Exception):
    pass


def normalize_symbol(raw: str) -> str:
    sym = raw.strip().upper()
    if not SYMBOL_PATTERN.match(sym):
        raise InvalidSymbolError("simbolo non valido")
    return sym


def _missed_weekdays(price_date: date, reference_date: date) -> int:
    if price_date >= reference_date:
        return 0
    missed = 0
    cursor = price_date + timedelta(days=1)
    while cursor <= reference_date:
        if cursor.weekday() < 5:
            missed += 1
        cursor += timedelta(days=1)
    return missed


def _compute_stale(price_date: date, sync_status: str) -> bool:
    if sync_status != "OK":
        return True
    reference = providers.latest_closed_nyse_date()
    return _missed_weekdays(price_date, reference) > STALE_MAX_MISSED_WEEKDAYS


async def add_watchlist_symbol(pool: AsyncConnectionPool, user_id: UUID, raw_symbol: str) -> dict:
    symbol = normalize_symbol(raw_symbol)
    if not await clients.user_exists(user_id):
        raise UserNotFoundError("utente non trovato")

    entry = await repository.insert_watchlist_entry(pool, user_id, symbol)
    backfill_status = "ALREADY_PRESENT"

    if not await repository.symbol_has_bars(pool, symbol):
        provider = providers.get_provider()
        try:
            fetched = await providers.fetch_with_retry(provider, [symbol], BACKFILL_DAYS)
            bars = fetched.get(symbol, [])
            if bars:
                await repository.upsert_daily_bars(pool, bars)
                await repository.mark_sync_ok(pool, symbol)
                backfill_status = "SYNCED"
            else:
                await repository.mark_sync_degraded(pool, symbol, "nessun dato restituito dal provider")
                backfill_status = "DEGRADED"
        except providers.ProviderError as exc:
            await repository.mark_sync_degraded(pool, symbol, str(exc))
            backfill_status = "DEGRADED"

    entry["backfill_status"] = backfill_status
    return entry


async def list_watchlist(pool: AsyncConnectionPool, user_id: UUID) -> list[dict]:
    return await repository.list_watchlist_entries(pool, user_id)


async def remove_watchlist_symbol(pool: AsyncConnectionPool, user_id: UUID, raw_symbol: str) -> None:
    symbol = normalize_symbol(raw_symbol)
    await repository.delete_watchlist_entry(pool, user_id, symbol)


async def get_latest_price(pool: AsyncConnectionPool, raw_symbol: str) -> dict:
    symbol = normalize_symbol(raw_symbol)
    row = await repository.get_latest_bar(pool, symbol)
    if row is None:
        raise PriceNotFoundError(f"nessun prezzo memorizzato per {symbol}")

    sync_status = row["sync_status"]
    return {
        "symbol": row["symbol"],
        "price_date": row["trading_date"],
        "open_price": to_money_str(row["open_price"]),
        "high_price": to_money_str(row["high_price"]),
        "low_price": to_money_str(row["low_price"]),
        "close_price": to_money_str(row["close_price"]),
        "volume": int(row["volume"]),
        "sync_status": sync_status,
        "last_synced_at": row["last_success_at"],
        "is_stale": _compute_stale(row["trading_date"], sync_status),
    }


async def get_average_close(pool: AsyncConnectionPool, raw_symbol: str, days: int) -> dict:
    symbol = normalize_symbol(raw_symbol)
    bars = await repository.get_recent_bars(pool, symbol, days)
    if not bars:
        raise PriceNotFoundError(f"nessun prezzo memorizzato per {symbol}")

    total = sum((to_decimal(b["close_price"]) for b in bars), Decimal("0"))
    avg = to_decimal(total / Decimal(len(bars)))
    state = await repository.get_ingestion_state(pool, symbol)
    sync_status = state["sync_status"] if state else "OK"
    latest_date = bars[0]["trading_date"]
    oldest_date = bars[-1]["trading_date"]

    return {
        "symbol": symbol,
        "average_close": to_money_str(avg),
        "days_requested": days,
        "days_used": len(bars),
        "from_date": oldest_date,
        "to_date": latest_date,
        "sync_status": sync_status,
        "is_stale": _compute_stale(latest_date, sync_status),
    }


async def get_history(pool: AsyncConnectionPool, raw_symbol: str, days: int) -> list[dict]:
    symbol = normalize_symbol(raw_symbol)
    bars = await repository.get_recent_bars(pool, symbol, days)
    if not bars:
        raise PriceNotFoundError(f"nessun prezzo memorizzato per {symbol}")
    bars.reverse()
    return [
        {
            "trading_date": b["trading_date"],
            "open_price": to_money_str(b["open_price"]),
            "high_price": to_money_str(b["high_price"]),
            "low_price": to_money_str(b["low_price"]),
            "close_price": to_money_str(b["close_price"]),
            "volume": int(b["volume"]),
        }
        for b in bars
    ]


async def _sync_batch(
    pool: AsyncConnectionPool,
    provider,
    symbols: list[str],
    days: int,
    synced: list[str],
    degraded: list[str],
) -> None:
    if not symbols:
        return
    try:
        fetched = await providers.fetch_with_retry(provider, symbols, days=days)
    except providers.ProviderError as exc:
        for sym in symbols:
            await repository.mark_sync_degraded(pool, sym, str(exc))
            degraded.append(sym)
        log_json(logger, logging.ERROR, "sync prezzi fallito", provider=provider.name, error=str(exc))
        return

    for sym in symbols:
        bars = fetched.get(sym, [])
        if bars:
            await repository.upsert_daily_bars(pool, bars)
            await repository.mark_sync_ok(pool, sym)
            synced.append(sym)
        else:
            await repository.mark_sync_degraded(pool, sym, "simbolo assente nella risposta del provider")
            degraded.append(sym)


async def sync_watched_symbols(pool: AsyncConnectionPool) -> dict:
    provider = providers.get_provider()
        symbols = await repository.list_distinct_watched_symbols(pool)
        if not symbols:
            return {"provider": provider.name, "synced": [], "degraded": []}

        need_backfill: list[str] = []
        incremental: list[str] = []
        for sym in symbols:
            if await repository.symbol_has_bars(pool, sym):
                incremental.append(sym)
            else:
                need_backfill.append(sym)

        synced: list[str] = []
        degraded: list[str] = []
        await _sync_batch(pool, provider, need_backfill, BACKFILL_DAYS, synced, degraded)
        await _sync_batch(pool, provider, incremental, 5, synced, degraded)

        log_json(
            logger,
            logging.INFO,
            "sync giornaliero completato",
            provider=provider.name,
            synced_count=len(synced),
            degraded_count=len(degraded),
        )
        return {"provider": provider.name, "synced": synced, "degraded": degraded}
