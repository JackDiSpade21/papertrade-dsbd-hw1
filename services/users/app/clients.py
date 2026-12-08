import asyncio
import logging
from uuid import UUID

import httpx

from libs.common import CORRELATION_HEADER, get_correlation_id, log_json

from .config import HTTP_TIMEOUT_SECONDS, PORTFOLIO_SERVICE_URL, SERVICE_NAME

logger = logging.getLogger(SERVICE_NAME)


class DownstreamUnavailableError(Exception):
    pass


async def close_user_portfolio(user_id: UUID) -> None:
    url = f"{PORTFOLIO_SERVICE_URL}/internal/portfolios/{user_id}/close"
    headers = {CORRELATION_HEADER: get_correlation_id()}

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        for attempt in range(2):
            try:
                resp = await client.post(url, headers=headers)
            except httpx.TransportError as exc:
                log_json(
                    logger,
                    logging.WARNING,
                    "errore rete verso portfolio close",
                    attempt=attempt + 1,
                    user_id=str(user_id),
                    error=str(exc),
                )
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
                raise DownstreamUnavailableError("servizio portfolio non raggiungibile") from exc

            if resp.status_code in (200, 204, 404):
                return

            if resp.status_code >= 500 and attempt == 0:
                await asyncio.sleep(0.2)
                continue

            raise DownstreamUnavailableError(
                f"errore imprevisto da portfolio ({resp.status_code})"
            )
