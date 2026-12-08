CREATE TABLE IF NOT EXISTS watchlist_entries (
    user_id UUID NOT NULL,
    symbol TEXT NOT NULL CHECK (
        symbol = UPPER(TRIM(symbol)) AND LENGTH(symbol) BETWEEN 1 AND 16
    ),
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, symbol)
);

CREATE INDEX IF NOT EXISTS idx_watchlist_entries_symbol
    ON watchlist_entries (symbol);

CREATE TABLE IF NOT EXISTS daily_bars (
    symbol TEXT NOT NULL CHECK (
        symbol = UPPER(TRIM(symbol)) AND LENGTH(symbol) BETWEEN 1 AND 16
    ),
    trading_date DATE NOT NULL,
    open_price NUMERIC(18, 4) NOT NULL CHECK (open_price >= 0),
    high_price NUMERIC(18, 4) NOT NULL CHECK (high_price >= 0),
    low_price NUMERIC(18, 4) NOT NULL CHECK (low_price >= 0),
    close_price NUMERIC(18, 4) NOT NULL CHECK (close_price > 0),
    volume BIGINT NOT NULL DEFAULT 0 CHECK (volume >= 0),
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (symbol, trading_date)
);

CREATE INDEX IF NOT EXISTS idx_daily_bars_symbol_date_desc
    ON daily_bars (symbol, trading_date DESC);

CREATE TABLE IF NOT EXISTS symbol_ingestion_state (
    symbol TEXT PRIMARY KEY CHECK (
        symbol = UPPER(TRIM(symbol)) AND LENGTH(symbol) BETWEEN 1 AND 16
    ),
    sync_status TEXT NOT NULL DEFAULT 'OK' CHECK (sync_status IN ('OK', 'DEGRADED')),
    last_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_success_at TIMESTAMPTZ NULL,
    last_error TEXT NULL
);
