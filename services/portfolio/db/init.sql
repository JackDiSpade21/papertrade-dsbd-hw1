CREATE TABLE IF NOT EXISTS portfolios (
    user_id UUID PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'CLOSED')),
    initial_capital NUMERIC(18, 4) NOT NULL DEFAULT 10000.0000 CHECK (initial_capital >= 0),
    cash_balance NUMERIC(18, 4) NOT NULL DEFAULT 10000.0000 CHECK (cash_balance >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at TIMESTAMPTZ NULL,
    CONSTRAINT chk_portfolios_closed_state CHECK (
        (status = 'ACTIVE' AND closed_at IS NULL)
        OR (status = 'CLOSED' AND closed_at IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS closed_accounts (
    user_id UUID PRIMARY KEY,
    closed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS holdings (
    user_id UUID NOT NULL REFERENCES portfolios(user_id) ON DELETE RESTRICT,
    symbol TEXT NOT NULL CHECK (
        symbol = UPPER(TRIM(symbol)) AND LENGTH(symbol) BETWEEN 1 AND 16
    ),
    shares BIGINT NOT NULL DEFAULT 0 CHECK (shares >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, symbol)
);

CREATE TABLE IF NOT EXISTS trade_executions (
    order_id UUID PRIMARY KEY,
    user_id UUID NOT NULL,
    symbol TEXT NOT NULL CHECK (
        symbol = UPPER(TRIM(symbol)) AND LENGTH(symbol) BETWEEN 1 AND 16
    ),
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    quantity BIGINT NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(18, 4) NOT NULL CHECK (unit_price > 0),
    total_amount NUMERIC(18, 4) NOT NULL CHECK (total_amount >= 0),
    price_date DATE NULL,
    status TEXT NOT NULL CHECK (status IN ('FILLED', 'REJECTED')),
    rejection_code TEXT NOT NULL DEFAULT '',
    resulting_cash NUMERIC(18, 4) NOT NULL DEFAULT 0.0000 CHECK (resulting_cash >= 0),
    resulting_shares BIGINT NOT NULL DEFAULT 0 CHECK (resulting_shares >= 0),
    executed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_trade_executions_user_id
    ON trade_executions (user_id, executed_at DESC);
