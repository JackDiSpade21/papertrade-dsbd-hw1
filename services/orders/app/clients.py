import asyncio
import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

import grpc
import httpx

from libs.common import CORRELATION_HEADER, get_correlation_id, log_json, to_decimal, to_money_str
from libs.common.grpc_interceptors import outgoing_grpc_metadata

from .config import (
    GRPC_TIMEOUT_SECONDS,
    HTTP_TIMEOUT_SECONDS,
    MARKET_DATA_SERVICE_URL,
    PORTFOLIO_GRPC_ADDR,
    SERVICE_NAME,
)
from .proto import ledger_pb2, ledger_pb2_grpc

logger = logging.getLogger(SERVICE_NAME)

_grpc_channel: grpc.aio.Channel | None = None
_grpc_stub: ledger_pb2_grpc.LedgerServiceStub | None = None


class PriceNotAvailableError(Exception):
    pass


class DownstreamUnavailableError(Exception):
    pass


@dataclass(frozen=True)
class PriceQuote:
    symbol: str
    close_price: Decimal
    price_date: date
    is_stale: bool


@dataclass(frozen=True)
class TradeResult:
    status: str
    rejection_code: str
    was_duplicate: bool
    resulting_cash: Decimal
    resulting_shares: int


async def init_grpc_client() -> None:
    global _grpc_channel, _grpc_stub
    _grpc_channel = grpc.aio.insecure_channel(PORTFOLIO_GRPC_ADDR)
    _grpc_stub = ledger_pb2_grpc.LedgerServiceStub(_grpc_channel)


async def close_grpc_client() -> None:
    global _grpc_channel, _grpc_stub
    if _grpc_channel is not None:
        await _grpc_channel.close()
    _grpc_channel = None
    _grpc_stub = None


async def get_latest_price(symbol: str) -> PriceQuote:
    url = f"{MARKET_DATA_SERVICE_URL}/api/v1/prices/{symbol}/latest"
    headers = {CORRELATION_HEADER: get_correlation_id()}

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        for attempt in range(2):
            try:
                resp = await client.get(url, headers=headers)
            except httpx.TransportError as exc:
                log_json(
                    logger,
                    logging.WARNING,
                    "errore rete verso market-data",
                    attempt=attempt + 1,
                    symbol=symbol,
                    error=str(exc),
                )
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
                raise DownstreamUnavailableError("servizio market-data non raggiungibile") from exc

            if resp.status_code == 200:
                data = resp.json()
                return PriceQuote(
                    symbol=data["symbol"],
                    close_price=to_decimal(str(data["close_price"])),
                    price_date=date.fromisoformat(data["price_date"]),
                    is_stale=bool(data.get("is_stale", False)),
                )
            if resp.status_code == 404:
                raise PriceNotAvailableError(f"nessun prezzo disponibile per {symbol}")
            if resp.status_code >= 500 and attempt == 0:
                await asyncio.sleep(0.2)
                continue
            raise DownstreamUnavailableError(f"errore imprevisto da market-data ({resp.status_code})")


async def execute_trade_in_portfolio(
    *,
    order_id: UUID,
    user_id: UUID,
    symbol: str,
    side: str,
    quantity: int,
    unit_price: Decimal,
    price_date: date,
) -> TradeResult:
    if _grpc_stub is None:
        raise DownstreamUnavailableError("client gRPC non inizializzato")

    proto_side = ledger_pb2.TRADE_SIDE_BUY if side == "BUY" else ledger_pb2.TRADE_SIDE_SELL
    request = ledger_pb2.ExecuteTradeRequest(
        order_id=str(order_id),
        user_id=str(user_id),
        symbol=symbol,
        side=proto_side,
        quantity=quantity,
        unit_price=to_money_str(unit_price),
        price_date=price_date.isoformat(),
    )
    metadata = outgoing_grpc_metadata()
    retryable = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED}

    for attempt in range(2):
        try:
            resp = await _grpc_stub.ExecuteTrade(
                request,
                timeout=GRPC_TIMEOUT_SECONDS,
                metadata=metadata,
            )
            if resp.status == ledger_pb2.EXECUTION_STATUS_FILLED:
                status_str = "FILLED"
            elif resp.status == ledger_pb2.EXECUTION_STATUS_REJECTED:
                status_str = "REJECTED"
            else:
                raise DownstreamUnavailableError("stato gRPC non valido da portfolio")
            return TradeResult(
                status=status_str,
                rejection_code=resp.rejection_code or "",
                was_duplicate=bool(resp.was_duplicate),
                resulting_cash=to_decimal(resp.resulting_cash),
                resulting_shares=int(resp.resulting_shares),
            )
        except grpc.aio.AioRpcError as exc:
            log_json(
                logger,
                logging.WARNING,
                "errore gRPC verso portfolio",
                attempt=attempt + 1,
                order_id=str(order_id),
                code=exc.code().name,
                detail=exc.details(),
            )
            if exc.code() in retryable and attempt == 0:
                await asyncio.sleep(0.2)
                continue
            raise DownstreamUnavailableError(f"servizio portfolio non disponibile ({exc.code().name})") from exc

    raise DownstreamUnavailableError("servizio portfolio non disponibile")
