import logging
import uuid
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from libs.common import log_json

from . import clients, repository
from .config import SERVICE_NAME

logger = logging.getLogger(SERVICE_NAME)


class UserNotFoundError(Exception):
    pass


async def register_user(pool: AsyncConnectionPool, email: str) -> dict:
    user_id = uuid.uuid4()
    account = await repository.insert_account(pool, user_id, email)
    log_json(logger, logging.INFO, "utente registrato", user_id=str(user_id))
    return account


async def get_user(pool: AsyncConnectionPool, user_id: UUID) -> dict:
    account = await repository.get_account(pool, user_id)
    if account is None:
        raise UserNotFoundError("utente non trovato")
    return account


async def remove_user(pool: AsyncConnectionPool, user_id: UUID) -> None:
    account = await repository.get_account(pool, user_id)
    if account is None:
        raise UserNotFoundError("utente non trovato")

    # Connessione DB gia rilasciata prima della chiamata remota a portfolio
    await clients.close_user_portfolio(user_id)

    deleted = await repository.delete_account(pool, user_id)
    if not deleted:
        raise UserNotFoundError("utente non trovato")
    log_json(logger, logging.INFO, "utente eliminato", user_id=str(user_id))
