from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, HTTPException, Response, status

from libs.common import configure_logging
from libs.common.http_middleware import CorrelationMiddleware

from . import db, service
from .clients import DownstreamUnavailableError
from .config import LOG_LEVEL, SERVICE_NAME
from .repository import EmailAlreadyExistsError
from .schemas import UserCreate, UserResponse

configure_logging(SERVICE_NAME, LOG_LEVEL)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db.open_pool()
    try:
        yield
    finally:
        await db.close_pool()


app = FastAPI(title="PaperTrade Users Service", lifespan=lifespan)
app.add_middleware(CorrelationMiddleware, service_name=SERVICE_NAME)


@app.get("/health")
async def health():
    try:
        async with db.pool.connection(timeout=2.0) as conn:
            await conn.execute("SELECT 1")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database non raggiungibile",
        ) from exc
    return {"status": "ok"}


@app.post("/api/v1/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(payload: UserCreate):
    try:
        return await service.register_user(db.pool, str(payload.email))
    except EmailAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@app.get("/api/v1/users/{user_id}", response_model=UserResponse)
async def read_user(user_id: UUID):
    try:
        return await service.get_user(db.pool, user_id)
    except service.UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.delete("/api/v1/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: UUID):
    try:
        await service.remove_user(db.pool, user_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except service.UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DownstreamUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
