import hashlib
import json
import logging
import uuid
from decimal import Decimal
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from libs.common import log_json, to_decimal, to_money_str

from . import clients, repository
from .config import SERVICE_NAME
from .schemas import OrderCreateRequest

logger = logging.getLogger(SERVICE_NAME)


class IdempotencyConflictError(Exception):
    pass


class OrderNotFoundError(Exception):
    pass


def _payload_hash(req: OrderCreateRequest) -> str:
    canonical = json.dumps(
        {
            "user_id": str(req.user_id),
            "symbol": req.symbol,
            "side": req.side,
            "quantity": req.quantity,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _format_order(row: dict) -> dict:
    return {
        "order_id": row["order_id"],
        "idempotency_key": row["idempotency_key"],
        "user_id": row["user_id"],
        "symbol": row["symbol"],
        "side": row["side"],
        "quantity": int(row["quantity"]),
        "unit_price": to_money_str(row["unit_price"]) if row["unit_price"] is not None else None,
        "total_amount": to_money_str(row["total_amount"]) if row["total_amount"] is not None else None,
        "price_date": row["price_date"],
        "price_is_stale": bool(row["price_is_stale"]),
        "status": row["status"],
        "rejection_code": row["rejection_code"],
        "resulting_cash": to_money_str(row["resulting_cash"]) if row["resulting_cash"] is not None else None,
        "resulting_shares": int(row["resulting_shares"]) if row["resulting_shares"] is not None else None,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def _execute_and_finalize(pool: AsyncConnectionPool, order_row: dict) -> dict:
    trade = await clients.execute_trade_in_portfolio(
        order_id=order_row["order_id"],
        user_id=order_row["user_id"],
        symbol=order_row["symbol"],
        side=order_row["side"],
        quantity=int(order_row["quantity"]),
        unit_price=to_decimal(order_row["unit_price"]),
        price_date=order_row["price_date"],
    )
    finalized = await repository.finalize_order(
        pool,
        order_id=order_row["order_id"],
        status=trade.status,
        rejection_code=trade.rejection_code,
        resulting_cash=trade.resulting_cash,
        resulting_shares=trade.resulting_shares,
    )
    log_json(
        logger,
        logging.INFO,
        "ordine finalizzato",
        order_id=str(finalized["order_id"]),
        status=finalized["status"],
        rejection_code=finalized["rejection_code"],
    )
    return _format_order(finalized)


async def _resolve_existing(pool: AsyncConnectionPool, existing: dict, req_hash: str) -> tuple[dict, bool]:
    if existing["payload_hash"] != req_hash:
        raise IdempotencyConflictError("Idempotency-Key gia usata con payload diverso")

    if existing["status"] in ("FILLED", "REJECTED"):
        return _format_order(existing), True

    # Stato INITIATED: riprende l'esecuzione verso portfolio usando lo stesso order_id
    log_json(
        logger,
        logging.INFO,
        "forward recovery su ordine INITIATED",
        order_id=str(existing["order_id"]),
    )
    finalized = await _execute_and_finalize(pool, existing)
    return finalized, False


async def submit_order(
    pool: AsyncConnectionPool,
    idempotency_key: UUID,
    req: OrderCreateRequest,
) -> tuple[dict, bool]:
    req_hash = _payload_hash(req)

    existing = await repository.get_by_idempotency_key(pool, idempotency_key)
    if existing is not None:
        return await _resolve_existing(pool, existing, req_hash)

    try:
        quote = await clients.get_latest_price(req.symbol)
    except clients.PriceNotAvailableError:
        try:
            rejected = await repository.insert_order(
                pool,
                order_id=uuid.uuid4(),
                idempotency_key=idempotency_key,
                payload_hash=req_hash,
                user_id=req.user_id,
                symbol=req.symbol,
                side=req.side,
                quantity=req.quantity,
                unit_price=None,
                total_amount=None,
                price_date=None,
                price_is_stale=False,
                status="REJECTED",
                rejection_code="NO_PRICE_AVAILABLE",
            )
            return _format_order(rejected), False
        except repository.IdempotencyDuplicateError:
            winner = await repository.get_by_idempotency_key(pool, idempotency_key)
            if winner is None:
                raise
            return await _resolve_existing(pool, winner, req_hash)

    total_amount = to_decimal(quote.close_price * Decimal(req.quantity))
    try:
        initiated = await repository.insert_order(
            pool,
            order_id=uuid.uuid4(),
            idempotency_key=idempotency_key,
            payload_hash=req_hash,
            user_id=req.user_id,
            symbol=req.symbol,
            side=req.side,
            quantity=req.quantity,
            unit_price=quote.close_price,
            total_amount=total_amount,
            price_date=quote.price_date,
            price_is_stale=quote.is_stale,
            status="INITIATED",
        )
    except repository.IdempotencyDuplicateError:
        winner = await repository.get_by_idempotency_key(pool, idempotency_key)
        if winner is None:
            raise
        return await _resolve_existing(pool, winner, req_hash)

    finalized = await _execute_and_finalize(pool, initiated)
    return finalized, False


async def fetch_order(pool: AsyncConnectionPool, order_id: UUID) -> dict:
    row = await repository.get_by_order_id(pool, order_id)
    if row is None:
        raise OrderNotFoundError("ordine non trovato")
    return _format_order(row)


async def fetch_user_orders(pool: AsyncConnectionPool, user_id: UUID) -> list[dict]:
    rows = await repository.list_by_user(pool, user_id)
    return [_format_order(r) for r in rows]
