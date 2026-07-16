CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_type TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    url TEXT,
    author TEXT,
    published_at TIMESTAMPTZ,
    fetched_at TIMESTAMPTZ NOT NULL,
    stock_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
    boards JSONB NOT NULL DEFAULT '[]'::jsonb,
    query TEXT NOT NULL DEFAULT '',
    hash TEXT NOT NULL,
    credibility_score DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    relevance_score DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    credential_used BOOLEAN NOT NULL DEFAULT FALSE,
    raw_meta JSONB
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_evidence_url ON evidence (url) WHERE url IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_evidence_hash ON evidence (hash);
CREATE INDEX IF NOT EXISTS ix_evidence_stock_codes ON evidence USING GIN (stock_codes);

CREATE TABLE IF NOT EXISTS premarket_runs (
    id BIGSERIAL PRIMARY KEY,
    stock_code TEXT NOT NULL,
    trading_date DATE NOT NULL,
    status TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    window_end TIMESTAMPTZ NOT NULL,
    warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    brief_markdown TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS source_credentials (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    encrypted_cookie TEXT NOT NULL,
    user_agent TEXT,
    expires_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    last_checked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
