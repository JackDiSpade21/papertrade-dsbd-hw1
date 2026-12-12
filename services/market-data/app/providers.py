import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx

from libs.common import log_json, to_decimal

from .config import MARKET_SOURCE, PROVIDER_TIMEOUT_SECONDS, SERVICE_NAME

logger = logging.getLogger(SERVICE_NAME)
NY_TZ = ZoneInfo("America/New_York")


class ProviderError(Exception):
    pass


@dataclass(frozen=True)
class DailyBar:
    symbol: str
    trading_date: date
    open_price: Decimal
    high_price: Decimal
    low_price: Decimal
    close_price: Decimal
    volume: int


def latest_closed_nyse_date() -> date:
    now_ny = datetime.now(NY_TZ)
    candidate = now_ny.date()
    if now_ny.hour < 16:
        candidate -= timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate -= timedelta(days=1)
    return candidate


def _float_to_money(val: float) -> Decimal:
    return to_decimal(f"{float(val):.4f}")


def _validate_bar(bar: DailyBar) -> bool:
    return (
        bar.close_price > Decimal("0")
        and bar.open_price >= Decimal("0")
        and bar.high_price >= Decimal("0")
        and bar.low_price >= Decimal("0")
        and bar.volume >= 0
    )


class SimulatorProvider:
    name = "simulator"

    def _bar_for_day(self, sym: str, day: date, base: Decimal) -> DailyBar:
        day_hash = int.from_bytes(
            hashlib.sha256(f"{sym}:{day.isoformat()}".encode("utf-8")).digest()[:4],
            "big",
        )
        prev_hash = int.from_bytes(
            hashlib.sha256(f"{sym}:{(day - timedelta(days=1)).isoformat()}".encode("utf-8")).digest()[:4],
            "big",
        )
        open_offset = Decimal((prev_hash % 2001) - 1000) / Decimal(10000)
        close_offset = Decimal((day_hash % 2001) - 1000) / Decimal(10000)
        open_p = to_decimal(max(Decimal("1.0000"), base * (Decimal("1") + open_offset)))
        close_p = to_decimal(max(Decimal("1.0000"), base * (Decimal("1") + close_offset)))
        high_p = to_decimal(max(open_p, close_p) + Decimal("0.7500"))
        low_p = to_decimal(max(Decimal("0.5000"), min(open_p, close_p) - Decimal("0.7500")))
        volume = 1_000_000 + (day_hash % 5_000_000)
        return DailyBar(
            symbol=sym,
            trading_date=day,
            open_price=open_p,
            high_price=high_p,
            low_price=low_p,
            close_price=close_p,
            volume=volume,
        )

    async def fetch_bars(self, symbols: list[str], days: int) -> dict[str, list[DailyBar]]:
        end_day = latest_closed_nyse_date()
        trading_days: list[date] = []
        cursor = end_day
        while len(trading_days) < max(days, 1):
            if cursor.weekday() < 5:
                trading_days.append(cursor)
            cursor -= timedelta(days=1)
        trading_days.reverse()

        result: dict[str, list[DailyBar]] = {}
        for sym in symbols:
            seed = int.from_bytes(hashlib.sha256(sym.encode("utf-8")).digest()[:4], "big")
            base = Decimal(50 + (seed % 250))
            result[sym] = [self._bar_for_day(sym, day, base) for day in trading_days]
        return result


class YFinanceProvider:
    name = "yfinance"

    def _download_sync(self, symbols: list[str], days: int) -> dict[str, list[DailyBar]]:
        import pandas as pd
        import yfinance as yf

        cutoff = latest_closed_nyse_date()
        period_days = max(int(days * 1.7) + 10, 50)
        start_date = (cutoff - timedelta(days=period_days)).isoformat()
        end_date = (cutoff + timedelta(days=1)).isoformat()

        df = yf.download(
            tickers=symbols,
            start=start_date,
            end=end_date,
            interval="1d",
            auto_adjust=False,
            group_by="ticker",
            progress=False,
            threads=False,
        )
        if df is None or df.empty:
            raise ProviderError("yfinance ha restituito un dataset vuoto")

        result: dict[str, list[DailyBar]] = {}
        is_multi = isinstance(df.columns, pd.MultiIndex)
        for sym in symbols:
            if is_multi:
                if sym in df.columns.get_level_values(0):
                    sub = df[sym]
                elif sym in df.columns.get_level_values(1):
                    sub = df.xs(sym, axis=1, level=1)
                else:
                    continue
            elif len(symbols) == 1:
                sub = df
            else:
                continue

            bars_by_date: dict[date, DailyBar] = {}
            for idx, row in sub.iterrows():
                bar_date = idx.date() if hasattr(idx, "date") else date.fromisoformat(str(idx)[:10])
                if bar_date > cutoff:
                    continue
                close_raw = row.get("Close")
                if pd.isna(close_raw) or float(close_raw) <= 0:
                    continue
                open_raw = row.get("Open", close_raw)
                high_raw = row.get("High", close_raw)
                low_raw = row.get("Low", close_raw)
                vol_raw = row.get("Volume", 0)
                bar = DailyBar(
                    symbol=sym,
                    trading_date=bar_date,
                    open_price=_float_to_money(close_raw if pd.isna(open_raw) else open_raw),
                    high_price=_float_to_money(close_raw if pd.isna(high_raw) else high_raw),
                    low_price=_float_to_money(close_raw if pd.isna(low_raw) else low_raw),
                    close_price=_float_to_money(close_raw),
                    volume=0 if pd.isna(vol_raw) else max(0, int(vol_raw)),
                )
                if _validate_bar(bar):
                    bars_by_date[bar_date] = bar
            if bars_by_date:
                ordered = [bars_by_date[d] for d in sorted(bars_by_date)]
                result[sym] = ordered[-days:]
        return result

    async def _fetch_chart_http(self, symbols: list[str], days: int) -> dict[str, list[DailyBar]]:
        cutoff = latest_closed_nyse_date()
        period_range = "5d" if days <= 5 else ("3mo" if days <= 60 else "1y")
        headers = {"User-Agent": "Mozilla/5.0"}
        result: dict[str, list[DailyBar]] = {}

        async with httpx.AsyncClient(timeout=PROVIDER_TIMEOUT_SECONDS, headers=headers) as client:
            for sym in symbols:
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
                try:
                    resp = await client.get(url, params={"range": period_range, "interval": "1d"})
                    resp.raise_for_status()
                    payload = resp.json()
                    chart_res = (payload.get("chart") or {}).get("result") or []
                    if not chart_res:
                        continue
                    node = chart_res[0]
                    timestamps = node.get("timestamp") or []
                    quote = ((node.get("indicators") or {}).get("quote") or [{}])[0]
                    opens = quote.get("open") or []
                    highs = quote.get("high") or []
                    lows = quote.get("low") or []
                    closes = quote.get("close") or []
                    volumes = quote.get("volume") or []
                except Exception as exc:
                    log_json(
                        logger,
                        logging.WARNING,
                        "fallback yahoo chart fallito",
                        symbol=sym,
                        error=str(exc),
                    )
                    continue

                bars_by_date: dict[date, DailyBar] = {}
                for idx, ts in enumerate(timestamps):
                    close_raw = closes[idx] if idx < len(closes) else None
                    if close_raw is None or float(close_raw) <= 0:
                        continue
                    bar_date = datetime.fromtimestamp(int(ts), tz=NY_TZ).date()
                    if bar_date > cutoff:
                        continue
                    open_raw = opens[idx] if idx < len(opens) and opens[idx] is not None else close_raw
                    high_raw = highs[idx] if idx < len(highs) and highs[idx] is not None else close_raw
                    low_raw = lows[idx] if idx < len(lows) and lows[idx] is not None else close_raw
                    vol_raw = volumes[idx] if idx < len(volumes) and volumes[idx] is not None else 0
                    bar = DailyBar(
                        symbol=sym,
                        trading_date=bar_date,
                        open_price=_float_to_money(open_raw),
                        high_price=_float_to_money(high_raw),
                        low_price=_float_to_money(low_raw),
                        close_price=_float_to_money(close_raw),
                        volume=max(0, int(vol_raw)),
                    )
                    if _validate_bar(bar):
                        bars_by_date[bar_date] = bar
                if bars_by_date:
                    ordered = [bars_by_date[d] for d in sorted(bars_by_date)]
                    result[sym] = ordered[-days:]
        return result

    async def fetch_bars(self, symbols: list[str], days: int) -> dict[str, list[DailyBar]]:
        try:
            data = await asyncio.wait_for(
                asyncio.to_thread(self._download_sync, symbols, days),
                timeout=PROVIDER_TIMEOUT_SECONDS,
            )
            if data:
                return data
        except Exception as exc:
            log_json(
                logger,
                logging.WARNING,
                "yfinance.download fallito, uso fallback yahoo chart http",
                error=str(exc),
            )

        fallback_data = await self._fetch_chart_http(symbols, days)
        if not fallback_data:
            raise ProviderError("nessun dato ottenuto da Yahoo Finance")
        return fallback_data


def get_provider():
    if MARKET_SOURCE == "simulator":
        return SimulatorProvider()
    return YFinanceProvider()


async def fetch_with_retry(provider, symbols: list[str], days: int) -> dict[str, list[DailyBar]]:
    if not symbols:
        return {}
    for attempt in range(2):
        try:
            return await provider.fetch_bars(symbols, days)
        except ProviderError as exc:
            log_json(
                logger,
                logging.WARNING,
                "errore provider prezzi",
                provider=provider.name,
                attempt=attempt + 1,
                symbols=symbols,
                error=str(exc),
            )
            if attempt == 0:
                await asyncio.sleep(0.5)
                continue
            raise
    return {}
