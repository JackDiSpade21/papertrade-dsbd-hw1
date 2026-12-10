from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, HTTPException, status

from libs.common import configure_logging
from libs.common.http_middleware import CorrelationMiddleware

from . import db, grpc_server, service
from .clients import UsersServiceUnavailableError
from .config import LOG_LEVEL, SERVICE_NAME
from .repository import AccountClosedError, PortfolioAlreadyExistsError
from .schemas import ClosePortfolioResponse, PortfolioCreateRequest, PortfolioResponse

configure_logging(SERVICE_NAME, LOG_LEVEL)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db.open_pool()
    server = await grpc_server.start_grpc_server()
    try:
        yield
    finally:
        await server.stop(grace=3)
        await db.close_pool()


app = FastAPI(title="PaperTrade Portfolio Service", lifespan=lifespan)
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


@app.post(
    "/api/v1/portfolios",
    response_model=PortfolioResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_portfolio(payload: PortfolioCreateRequest):
    try:
        return await service.open_portfolio(db.pool, payload.user_id)
    except service.UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (PortfolioAlreadyExistsError, AccountClosedError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except UsersServiceUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@app.get("/api/v1/portfolios/{user_id}", response_model=PortfolioResponse)
async def read_portfolio(user_id: UUID):
    try:
        return await service.fetch_portfolio(db.pool, user_id)
    except service.PortfolioNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.post("/internal/portfolios/{user_id}/close", response_model=ClosePortfolioResponse)
async def close_portfolio(user_id: UUID):
    return await service.close_user_portfolio(db.pool, user_id)
