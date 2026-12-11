import os

SERVICE_NAME = os.getenv("SERVICE_NAME", "orders")
ORDERS_PORT = int(os.getenv("ORDERS_PORT", "9004"))
DATABASE_URL = os.getenv(
    "ORDERS_DATABASE_URL",
    "postgresql://orders_svc:orders_secret_dev@db-orders:5432/orders_db",
)
MARKET_DATA_SERVICE_URL = os.getenv("MARKET_DATA_SERVICE_URL", "http://market-data:9002").rstrip("/")
PORTFOLIO_GRPC_ADDR = os.getenv("PORTFOLIO_GRPC_ADDR", "portfolio:50055")
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "2.0"))
GRPC_TIMEOUT_SECONDS = float(os.getenv("GRPC_TIMEOUT_SECONDS", "2.0"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
