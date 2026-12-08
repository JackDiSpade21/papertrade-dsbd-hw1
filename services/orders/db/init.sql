CREATE TABLE IF NOT EXISTS orders (
    order_id UUID PRIMARY KEY,
    idempotency_key UUID NOT NULL,
    payload_hash TEXT NOT NULL,
    user_id UUID NOT NULL,
    symbol TEXT NOT NULL CHECK (
        symbol = UPPER(TRIM(symbol)) AND LENGTH(symbol) BETWEEN 1 AND 16
    ),
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    quantity BIGINT NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(18, 4) NULL CHECK (unit_price IS NULL OR unit_price > 0),
    total_amount NUMERIC(18, 4) NULL CHECK (total_amount IS NULL OR total_amount >= 0),
    price_date DATE NULL,
    price_is_stale BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'INITIATED' CHECK (status IN ('INITIATED', 'FILLED', 'REJECTED')),
    rejection_code TEXT NULL,
    resulting_cash NUMERIC(18, 4) NULL CHECK (resulting_cash IS NULL OR resulting_cash >= 0),
    resulting_shares BIGINT NULL CHECK (resulting_shares IS NULL OR resulting_shares >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_orders_idempotency_key UNIQUE (idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_orders_user_id_created
    ON orders (user_id, created_at DESC);
