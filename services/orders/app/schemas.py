import re
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

SYMBOL_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,16}$")


class OrderCreateRequest(BaseModel):
    user_id: UUID
    symbol: str = Field(..., min_length=1, max_length=16)
    side: Literal["BUY", "SELL"]
    quantity: int = Field(..., gt=0, le=1_000_000_000)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        sym = value.strip().upper()
        if not SYMBOL_PATTERN.match(sym):
            raise ValueError("simbolo non valido")
        return sym


class OrderResponse(BaseModel):
    order_id: UUID
    idempotency_key: UUID
    user_id: UUID
    symbol: str
    side: str
    quantity: int
    unit_price: str | None = None
    total_amount: str | None = None
    price_date: date | None = None
    price_is_stale: bool
    status: str
    rejection_code: str | None = None
    resulting_cash: str | None = None
    resulting_shares: int | None = None
    created_at: datetime
    updated_at: datetime
