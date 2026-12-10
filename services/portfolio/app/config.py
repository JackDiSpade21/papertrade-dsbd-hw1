import os

SERVICE_NAME = os.getenv("SERVICE_NAME", "portfolio")
PORTFOLIO_HTTP_PORT = int(os.getenv("PORTFOLIO_HTTP_PORT", "9003"))
PORTFOLIO_GRPC_PORT = int(os.getenv("PORTFOLIO_GRPC_PORT", "50055"))
DATABASE_URL = os.getenv(
    "PORTFOLIO_DATABASE_URL",
    "postgresql://portfolio_svc:portfolio_secret_dev@db-portfolio:5432/portfolio_db",
)
USERS_SERVICE_URL = os.getenv("USERS_SERVICE_URL", "http://users:9001").rstrip("/")
INITIAL_CAPITAL = os.getenv("INITIAL_CAPITAL", "10000.0000")
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "2.0"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
