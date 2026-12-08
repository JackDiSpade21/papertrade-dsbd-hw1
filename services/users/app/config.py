import os

SERVICE_NAME = os.getenv("SERVICE_NAME", "users")
USERS_PORT = int(os.getenv("USERS_PORT", "9001"))
DATABASE_URL = os.getenv(
    "USERS_DATABASE_URL",
    "postgresql://users_svc:users_secret_dev@db-users:5432/users_db",
)
PORTFOLIO_SERVICE_URL = os.getenv("PORTFOLIO_SERVICE_URL", "http://portfolio:9003").rstrip("/")
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "2.0"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
