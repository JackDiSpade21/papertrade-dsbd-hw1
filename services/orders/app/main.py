from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from libs.common import configure_logging
from libs.common.http_middleware import CorrelationMiddleware

from . import clients, db, service
from .config import LOG_LEVEL, SERVICE_NAME
from .schemas import OrderCreateRequest, OrderResponse

configure_logging(SERVICE_NAME, LOG_LEVEL)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db.open_pool()
    await clients.init_grpc_client()
    try:
        yield
    finally:
        await clients.close_grpc_client()
        await db.close_pool()


app = FastAPI(title="PaperTrade Orders Service", lifespan=lifespan)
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


@app.post("/api/v1/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
async def create_order(
    payload: OrderCreateRequest,
    response: Response,
    idempotency_key: UUID = Header(..., alias="Idempotency-Key"),
):
    try:
        order_data, is_replay = await service.submit_order(db.pool, idempotency_key, payload)
    except service.IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except clients.DownstreamUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    headers = {"X-Idempotent-Replay": "true"} if is_replay else {}
    if order_data["rejection_code"] == "NO_PRICE_AVAILABLE":
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=jsonable_encoder(order_data),
            headers=headers,
        )
    if is_replay:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotent-Replay"] = "true"
    return order_data


@app.get("/api/v1/orders/{order_id}", response_model=OrderResponse)
async def read_order(order_id: UUID):
    try:
        return await service.fetch_order(db.pool, order_id)
    except service.OrderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@app.get("/api/v1/users/{user_id}/orders", response_model=list[OrderResponse])
async def list_user_orders(user_id: UUID):
    return await service.fetch_user_orders(db.pool, user_id)
