-- MarginPact PostgreSQL 16 Schema (Row-Level Security + pgvector)
-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- 1. Canonical Contract Hierarchy (MSA -> Order Form -> SOW -> Addendum)
CREATE TABLE contracts (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL,
    parent_contract_id UUID REFERENCES contracts(id),
    counterparty_id    UUID NOT NULL,
    direction          TEXT CHECK (direction IN ('BUY_SIDE', 'SELL_SIDE', 'SAAS')),
    effective_date     DATE NOT NULL,
    expiration_date    DATE,
    notice_days        INT DEFAULT 90,
    auto_renew         BOOLEAN DEFAULT TRUE,
    currency           CHAR(3) DEFAULT 'USD',
    s3_encrypted_uri   TEXT NOT NULL,
    kms_key_id         TEXT NOT NULL,
    sha256_hash        CHAR(64) NOT NULL,
    status             TEXT CHECK (status IN ('INGESTING', 'NEEDS_REVIEW', 'ACTIVE', 'EXPIRED')),
    created_at         TIMESTAMPTZ DEFAULT NOW()
);

-- 2. Extracted Clauses with PDF Bounding-Box Citations & Vector Embeddings
CREATE TABLE contract_clauses (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL,
    contract_id       UUID REFERENCES contracts(id) ON DELETE CASCADE,
    clause_type       TEXT NOT NULL, -- 'UNIT_RATE', 'CPI_CAP', 'REBATE_TIER', 'SLA_CREDIT'
    raw_text          TEXT NOT NULL,
    extracted_json    JSONB NOT NULL,
    bbox_coordinates  JSONB NOT NULL, -- {"page": 4, "x": 0.12, "y": 0.44, "w": 0.76, "h": 0.08}
    confidence_score  NUMERIC(4,3) NOT NULL,
    verified_by_user  UUID,
    embedding         VECTOR(1536),
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

-- 3. Deterministic Compiled Rules (85% of checks run at $0 LLM cost)
CREATE TABLE compiled_rules (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL,
    contract_id       UUID REFERENCES contracts(id),
    clause_id         UUID REFERENCES contract_clauses(id),
    rule_version      INT NOT NULL DEFAULT 1,
    rule_type         TEXT NOT NULL, -- 'PRICE_CAP', 'TIER_DISCOUNT', 'SEAT_ENTITLEMENT'
    deterministic_ast JSONB NOT NULL,
    is_active         BOOLEAN DEFAULT TRUE,
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

-- 4. Detected Variances & Human-in-the-Loop Workbench Queue
CREATE TABLE variances (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL,
    contract_id       UUID REFERENCES contracts(id),
    rule_id           UUID REFERENCES compiled_rules(id),
    variance_type     TEXT NOT NULL, -- 'AP_OVERCHARGE', 'UNBILLED_SCOPE', 'IDLE_SEAT', 'RENEWAL_RISK'
    dollars_at_risk   NUMERIC(14,2) NOT NULL,
    telemetry_ref_id  TEXT NOT NULL, -- Points to ClickHouse event_id
    evidence_packet   JSONB NOT NULL,
    resolution_status TEXT CHECK (resolution_status IN ('OPEN', 'APPROVED', 'DISMISSED', 'RECOVERED')),
    approved_by       UUID,
    erp_writeback_id  TEXT,
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

-- 5. Immutable Governance & Audit Vault (Append-Only)
CREATE TABLE audit_vault (
    id                BIGSERIAL PRIMARY KEY,
    tenant_id         UUID NOT NULL,
    actor_type        TEXT CHECK (actor_type IN ('SYSTEM_RULE', 'LLM_ROUTER', 'HUMAN')),
    model_version     TEXT,
    prompt_hash       CHAR(64),
    action_taken      TEXT NOT NULL,
    payload_snapshot  JSONB NOT NULL,
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

-- Enable Row-Level Security across all tenant tables
ALTER TABLE contracts ENABLE ROW LEVEL SECURITY;
ALTER TABLE contract_clauses ENABLE ROW LEVEL SECURITY;
ALTER TABLE compiled_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE variances ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_vault ENABLE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_contracts ON contracts USING (tenant_id = current_setting('app.current_tenant')::uuid);
CREATE POLICY tenant_isolation_clauses ON contract_clauses USING (tenant_id = current_setting('app.current_tenant')::uuid);
CREATE POLICY tenant_isolation_rules ON compiled_rules USING (tenant_id = current_setting('app.current_tenant')::uuid);
CREATE POLICY tenant_isolation_variances ON variances USING (tenant_id = current_setting('app.current_tenant')::uuid);
CREATE POLICY tenant_isolation_audit ON audit_vault USING (tenant_id = current_setting('app.current_tenant')::uuid);
