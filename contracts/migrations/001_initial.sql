-- Argus Initial Schema Migration (Postgres + pgvector)
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rules (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    version TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    languages TEXT[] NOT NULL,
    frameworks TEXT[] NOT NULL DEFAULT ARRAY['generic'],
    area TEXT NOT NULL,
    severity TEXT NOT NULL,
    rule_text TEXT NOT NULL,
    bad_example TEXT NOT NULL,
    good_example TEXT NOT NULL,
    source_url TEXT NOT NULL,
    tags TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    cwe_id TEXT,
    deleted BOOLEAN NOT NULL DEFAULT FALSE,
    embedding vector(128)
);

CREATE TABLE IF NOT EXISTS lessons (
    id TEXT PRIMARY KEY,
    repo TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    areas TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    paths TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    needs_human_review BOOLEAN NOT NULL DEFAULT FALSE,
    flagged_poison BOOLEAN NOT NULL DEFAULT FALSE,
    source_event_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    embedding vector(128)
);

CREATE TABLE IF NOT EXISTS claims (
    claim_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    paths TEXT[] NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    released BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS findings (
    id SERIAL PRIMARY KEY,
    repo TEXT NOT NULL,
    change_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    findings_json JSONB NOT NULL,
    rules_checked TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    state_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (thread_id, checkpoint_id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    idx BIGINT PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    ts TIMESTAMPTZ NOT NULL,
    agent_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    event_type TEXT NOT NULL,
    change_id TEXT,
    payload JSONB NOT NULL,
    prev_hash CHAR(64) NOT NULL,
    record_hash CHAR(64) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_repo_change ON audit_log (repo, change_id, idx);
CREATE INDEX IF NOT EXISTS idx_claims_repo_active ON claims (repo, released, expires_at);
CREATE INDEX IF NOT EXISTS idx_rules_area ON rules (area, deleted);
