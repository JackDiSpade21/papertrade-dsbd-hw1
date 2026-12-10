import asyncio
import logging
from uuid import UUID

import httpx

from libs.common import CORRELATION_HEADER, get_correlation_id, log_json

from .config import HTTP_TIMEOUT_SECONDS, SERVICE_NAME, USERS_SERVICE_URL

logger = logging.getLogger(SERVICE_NAME)


class UsersServiceUnavailableError(Exception):
    pass


async def user_exists(user_id: UUID) -> bool:
    url = f"{USERS_SERVICE_URL}/api/v1/users/{user_id}"
    headers = {CORRELATION_HEADER: get_correlation_id()}

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        for attempt in range(2):
            try:
                resp = await client.get(url, headers=headers)
            except httpx.TransportError as exc:
                log_json(
                    logger,
                    logging.WARNING,
                    "errore rete verso users",
                    attempt=attempt + 1,
                    user_id=str(user_id),
                    error=str(exc),
                )
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
                raise UsersServiceUnavailableError("servizio users non raggiungibile") from exc

            if resp.status_code == 200:
                return True
            if resp.status_code == 404:
                return False
            if resp.status_code >= 500 and attempt == 0:
                await asyncio.sleep(0.2)
                continue
            raise UsersServiceUnavailableError(f"risposta inattesa da users ({resp.status_code})")
