from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import DATABASE_URL

pool = AsyncConnectionPool(
    conninfo=DATABASE_URL,
    min_size=1,
    max_size=10,
    timeout=5.0,
    open=False,
    kwargs={"row_factory": dict_row},
)


async def open_pool() -> None:
    await pool.open()


async def close_pool() -> None:
    await pool.close()
