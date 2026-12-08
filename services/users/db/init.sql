CREATE TABLE IF NOT EXISTS accounts (
    user_id UUID PRIMARY KEY,
    email TEXT NOT NULL CHECK (LENGTH(TRIM(email)) > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_accounts_email_lower
    ON accounts (LOWER(email));
