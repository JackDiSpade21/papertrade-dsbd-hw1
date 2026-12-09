import os

SERVICE_NAME = os.getenv("SERVICE_NAME", "market-data")
MARKET_DATA_PORT = int(os.getenv("MARKET_DATA_PORT", "9002"))
DATABASE_URL = os.getenv(
    "MARKET_DATABASE_URL",
    "postgresql://market_svc:market_secret_dev@db-market:5432/market_db",
)
USERS_SERVICE_URL = os.getenv("USERS_SERVICE_URL", "http://users:9001").rstrip("/")
MARKET_SOURCE = os.getenv("MARKET_SOURCE", "yfinance").strip().lower()
BACKFILL_DAYS = int(os.getenv("BACKFILL_DAYS", "30"))
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "2.0"))
PROVIDER_TIMEOUT_SECONDS = float(os.getenv("PROVIDER_TIMEOUT_SECONDS", "10.0"))
STALE_MAX_MISSED_WEEKDAYS = int(os.getenv("STALE_MAX_MISSED_WEEKDAYS", "1"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
