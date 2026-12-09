from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Response, status

from libs.common import configure_logging
from libs.common.http_middleware import CorrelationMiddleware

from . import db, scheduler, service
from .clients import UsersServiceUnavailableError
from .config import LOG_LEVEL, SERVICE_NAME
from .repository import WatchlistDuplicateError
from .schemas import (
    AveragePriceResponse,
    DailyBarResponse,
    LatestPriceResponse,
    SyncResponse,
    WatchlistAddRequest,
    WatchlistItemResponse,
)

configure_logging(SERVICE_NAME, LOG_LEVEL)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db.open_pool()
    sched = scheduler.create_scheduler()
    sched.start()
    try:
        yield
    finally:
        sched.shutdown(wait=False)
        await db.close_pool()


app = FastAPI(title="PaperTrade Market Data Service", lifespan=lifespan)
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
    "/api/v1/watchlists/{user_id}",
    response_model=WatchlistItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_watchlist(user_id: UUID, payload: WatchlistAddRequest):
    try:
        return await service.add_watchlist_symbol(db.pool, user_id, payload.symbol)
    except service.InvalidSymbolError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except service.UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WatchlistDuplicateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except UsersServiceUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@app.get("/api/v1/watchlists/{user_id}", response_model=list[WatchlistItemResponse])
async def get_watchlist(user_id: UUID):
    return await service.list_watchlist(db.pool, user_id)


@app.delete("/api/v1/watchlists/{user_id}/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_watchlist(user_id: UUID, symbol: str):
    try:
        await service.remove_watchlist_symbol(db.pool, user_id, symbol)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except service.InvalidSymbolError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@app.get("/api/v1/prices/{symbol}/latest", response_model=LatestPriceResponse)
async def latest_price(symbol: str):
    try:
        return await service.get_latest_price(db.pool, symbol)
    except service.InvalidSymbolError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except service.PriceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.get("/api/v1/prices/{symbol}/average", response_model=AveragePriceResponse)
async def average_price(symbol: str, days: int = Query(default=5, ge=1, le=365)):
    try:
        return await service.get_average_close(db.pool, symbol, days)
    except service.InvalidSymbolError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except service.PriceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.get("/api/v1/prices/{symbol}/history", response_model=list[DailyBarResponse])
async def price_history(symbol: str, days: int = Query(default=30, ge=1, le=365)):
    try:
        return await service.get_history(db.pool, symbol, days)
    except service.InvalidSymbolError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except service.PriceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.post("/api/v1/market/sync", response_model=SyncResponse)
async def trigger_sync():
    return await service.sync_watched_symbols(db.pool)
