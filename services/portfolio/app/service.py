import logging
from datetime import date
from decimal import Decimal
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from libs.common import log_json, to_decimal, to_money_str

from . import clients, repository
from .config import INITIAL_CAPITAL, SERVICE_NAME

logger = logging.getLogger(SERVICE_NAME)


class UserNotFoundError(Exception):
    pass


class PortfolioNotFoundError(Exception):
    pass


def _format_portfolio(pf: dict) -> dict:
    return {
        "user_id": pf["user_id"],
        "status": pf["status"],
        "initial_capital": to_money_str(pf["initial_capital"]),
        "cash_balance": to_money_str(pf["cash_balance"]),
        "positions": pf.get("positions", []),
        "created_at": pf["created_at"],
        "closed_at": pf["closed_at"],
    }


async def open_portfolio(pool: AsyncConnectionPool, user_id: UUID) -> dict:
    if not await clients.user_exists(user_id):
        raise UserNotFoundError("utente non trovato")

    initial = to_decimal(INITIAL_CAPITAL)
    pf = await repository.create_portfolio(pool, user_id, initial)
    pf["positions"] = []
    log_json(logger, logging.INFO, "portafoglio aperto", user_id=str(user_id))
    return _format_portfolio(pf)


async def fetch_portfolio(pool: AsyncConnectionPool, user_id: UUID) -> dict:
    pf = await repository.get_portfolio(pool, user_id)
    if pf is None:
        raise PortfolioNotFoundError("portafoglio non trovato")
    return _format_portfolio(pf)


async def close_user_portfolio(pool: AsyncConnectionPool, user_id: UUID) -> dict:
    had_portfolio = await repository.close_portfolio(pool, user_id)
    log_json(
        logger,
        logging.INFO,
        "chiusura portafoglio registrata",
        user_id=str(user_id),
        had_portfolio=had_portfolio,
    )
    return {"user_id": user_id, "status": "CLOSED", "had_portfolio": had_portfolio}


async def execute_trade(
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
    outcome, was_duplicate = await repository.execute_trade_tx(
        pool,
        order_id=order_id,
        user_id=user_id,
        symbol=symbol,
        side=side,
        quantity=quantity,
        unit_price=unit_price,
        price_date=price_date,
    )
    log_json(
        logger,
        logging.INFO,
        "esecuzione ordine su portfolio",
        order_id=str(order_id),
        user_id=str(user_id),
        symbol=symbol,
        side=side,
        status=outcome["status"],
        rejection_code=outcome["rejection_code"],
        was_duplicate=was_duplicate,
    )
    return outcome, was_duplicate
