from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class PortfolioCreateRequest(BaseModel):
    user_id: UUID


class HoldingResponse(BaseModel):
    symbol: str
    shares: int


class PortfolioResponse(BaseModel):
    user_id: UUID
    status: str
    initial_capital: str
    cash_balance: str
    positions: list[HoldingResponse]
    created_at: datetime
    closed_at: datetime | None = None


class ClosePortfolioResponse(BaseModel):
    user_id: UUID
    status: str
    had_portfolio: bool
