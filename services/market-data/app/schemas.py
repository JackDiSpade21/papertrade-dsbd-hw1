from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field


class WatchlistAddRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)


class WatchlistItemResponse(BaseModel):
    user_id: UUID
    symbol: str
    added_at: datetime
    backfill_status: str | None = None


class LatestPriceResponse(BaseModel):
    symbol: str
    price_date: date
    open_price: str
    high_price: str
    low_price: str
    close_price: str
    volume: int
    sync_status: str
    last_synced_at: datetime | None
    is_stale: bool


class AveragePriceResponse(BaseModel):
    symbol: str
    average_close: str
    days_requested: int
    days_used: int
    from_date: date
    to_date: date
    sync_status: str
    is_stale: bool


class DailyBarResponse(BaseModel):
    trading_date: date
    open_price: str
    high_price: str
    low_price: str
    close_price: str
    volume: int


class SyncResponse(BaseModel):
    provider: str
    synced: list[str]
    degraded: list[str]
