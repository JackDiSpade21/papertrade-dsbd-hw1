from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg_pool import AsyncConnectionPool


class EmailAlreadyExistsError(Exception):
    pass


async def insert_account(pool: AsyncConnectionPool, user_id: UUID, email: str) -> dict:
    normalized = email.strip().lower()
    query = """
        INSERT INTO accounts (user_id, email)
        VALUES (%s, %s)
        RETURNING user_id, email, created_at
    """
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                cur = await conn.execute(query, (user_id, normalized))
                row = await cur.fetchone()
                return dict(row)
    except UniqueViolation as exc:
        raise EmailAlreadyExistsError("email gia registrata") from exc


async def get_account(pool: AsyncConnectionPool, user_id: UUID) -> dict | None:
    query = "SELECT user_id, email, created_at FROM accounts WHERE user_id = %s"
    async with pool.connection() as conn:
        cur = await conn.execute(query, (user_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def delete_account(pool: AsyncConnectionPool, user_id: UUID) -> bool:
    query = "DELETE FROM accounts WHERE user_id = %s RETURNING user_id"
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(query, (user_id,))
            row = await cur.fetchone()
            return row is not None
