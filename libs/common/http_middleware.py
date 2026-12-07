import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from .correlation import (
    CORRELATION_HEADER,
    new_correlation_id,
    reset_correlation_id,
    set_correlation_id,
)
from .logging_setup import log_json


class CorrelationMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, service_name: str) -> None:
        super().__init__(app)
        self.logger = logging.getLogger(service_name)

    async def dispatch(self, request: Request, call_next) -> Response:
        incoming = request.headers.get(CORRELATION_HEADER, "").strip()
        corr_id = incoming if incoming else new_correlation_id()
        token = set_correlation_id(corr_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers[CORRELATION_HEADER] = corr_id
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            if request.url.path != "/health":
                log_json(
                    self.logger,
                    logging.INFO,
                    "http_request",
                    method=request.method,
                    path=request.url.path,
                    status=response.status_code,
                    duration_ms=elapsed_ms,
                )
            return response
        finally:
            reset_correlation_id(token)
