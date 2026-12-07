import logging
import time
from typing import Any

import grpc

from .correlation import (
    GRPC_CORRELATION_KEY,
    get_correlation_id,
    new_correlation_id,
    reset_correlation_id,
    set_correlation_id,
)
from .logging_setup import log_json


class CorrelationServerInterceptor(grpc.aio.ServerInterceptor):
    def __init__(self, service_name: str) -> None:
        self.logger = logging.getLogger(service_name)

    async def intercept_service(self, continuation, handler_call_details):
        metadata = dict(handler_call_details.invocation_metadata or ())
        corr_id = metadata.get(GRPC_CORRELATION_KEY) or new_correlation_id()
        handler = await continuation(handler_call_details)
        if handler is None or handler.unary_unary is None:
            return handler

        orig_unary_unary = handler.unary_unary

        async def wrapped(request: Any, context: grpc.aio.ServicerContext):
            token = set_correlation_id(corr_id)
            start = time.perf_counter()
            try:
                response = await orig_unary_unary(request, context)
                elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
                log_json(
                    self.logger,
                    logging.INFO,
                    "grpc_request",
                    method=handler_call_details.method,
                    duration_ms=elapsed_ms,
                )
                return response
            finally:
                reset_correlation_id(token)

        return grpc.unary_unary_rpc_method_handler(
            wrapped,
            request_deserializer=handler.request_deserializer,
            response_serializer=handler.response_serializer,
        )


def outgoing_grpc_metadata() -> list[tuple[str, str]]:
    corr_id = get_correlation_id()
    if not corr_id or corr_id == "-":
        corr_id = new_correlation_id()
    return [(GRPC_CORRELATION_KEY, corr_id)]
