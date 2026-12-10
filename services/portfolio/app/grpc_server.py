import logging
from datetime import date
from decimal import Decimal
from uuid import UUID

import grpc
from psycopg import OperationalError
from psycopg_pool import PoolTimeout

from libs.common import to_decimal, to_money_str
from libs.common.grpc_interceptors import CorrelationServerInterceptor

from . import db, service
from .config import PORTFOLIO_GRPC_PORT, SERVICE_NAME
from .proto import ledger_pb2, ledger_pb2_grpc

logger = logging.getLogger(SERVICE_NAME)
MAX_NUMERIC_AMOUNT = Decimal("99999999999999.9999")


class LedgerServicer(ledger_pb2_grpc.LedgerServiceServicer):
    async def ExecuteTrade(self, request, context):
        try:
            order_id = UUID(request.order_id)
            user_id = UUID(request.user_id)
            symbol = request.symbol.strip().upper()
            if not symbol or len(symbol) > 16:
                raise ValueError("simbolo non valido")
            if request.quantity <= 0 or request.quantity > 1_000_000_000:
                raise ValueError("quantita fuori intervallo ammesso")
            unit_price = to_decimal(request.unit_price)
            if unit_price <= Decimal("0"):
                raise ValueError("prezzo unitario deve essere positivo")
            if unit_price * Decimal(request.quantity) > MAX_NUMERIC_AMOUNT:
                raise ValueError("importo totale oltre il limite consentito")
            price_date = date.fromisoformat(request.price_date) if request.price_date else None
        except (ValueError, TypeError) as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
            return ledger_pb2.ExecuteTradeResponse()

        if request.side == ledger_pb2.TRADE_SIDE_BUY:
            side = "BUY"
        elif request.side == ledger_pb2.TRADE_SIDE_SELL:
            side = "SELL"
        else:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "lato ordine non valido")
            return ledger_pb2.ExecuteTradeResponse()

        try:
            outcome, was_duplicate = await service.execute_trade(
                db.pool,
                order_id=order_id,
                user_id=user_id,
                symbol=symbol,
                side=side,
                quantity=int(request.quantity),
                unit_price=unit_price,
                price_date=price_date,
            )
        except (OperationalError, PoolTimeout) as exc:
            await context.abort(grpc.StatusCode.UNAVAILABLE, "database portfolio non raggiungibile")
            return ledger_pb2.ExecuteTradeResponse()

        grpc_status = (
            ledger_pb2.EXECUTION_STATUS_FILLED
            if outcome["status"] == "FILLED"
            else ledger_pb2.EXECUTION_STATUS_REJECTED
        )
        return ledger_pb2.ExecuteTradeResponse(
            status=grpc_status,
            rejection_code=outcome["rejection_code"],
            was_duplicate=was_duplicate,
            resulting_cash=to_money_str(outcome["resulting_cash"]),
            resulting_shares=int(outcome["resulting_shares"]),
        )


async def start_grpc_server() -> grpc.aio.Server:
    server = grpc.aio.server(interceptors=[CorrelationServerInterceptor(SERVICE_NAME)])
    ledger_pb2_grpc.add_LedgerServiceServicer_to_server(LedgerServicer(), server)
    server.add_insecure_port(f"0.0.0.0:{PORTFOLIO_GRPC_PORT}")
    await server.start()
    return server
