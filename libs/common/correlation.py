import uuid
from contextvars import ContextVar, Token

CORRELATION_HEADER = "X-Correlation-Id"
GRPC_CORRELATION_KEY = "x-correlation-id"

_correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


def new_correlation_id() -> str:
    return str(uuid.uuid4())


def get_correlation_id() -> str:
    return _correlation_id.get()


def set_correlation_id(value: str) -> Token[str]:
    return _correlation_id.set(value)


def reset_correlation_id(token: Token[str]) -> None:
    _correlation_id.reset(token)
