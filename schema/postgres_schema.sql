-- MarginPact AI: Production PostgreSQL 16 Schema (pgvector + RLS + Append-Only Audit)
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE organizations (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name               TEXT NOT NULL,
    slug               TEXT NOT NULL UNIQUE,
    base_currency      CHAR(3) NOT NULL DEFAULT 'USD',
    retention_days     INT NOT NULL DEFAULT 2555,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE users (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    email              TEXT NOT NULL,
    full_name          TEXT NOT NULL,
    password_hash      TEXT NOT NULL,
    role               TEXT NOT NULL CHECK (role IN ('ADMIN', 'FINANCE', 'PROCUREMENT', 'LEGAL', 'AUDITOR', 'VIEWER')),
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, email)
);

CREATE TABLE vendors (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    canonical_name     TEXT NOT NULL,
    normalized_key     TEXT NOT NULL,
    tax_id             TEXT,
    risk_score         NUMERIC(5,2) NOT NULL DEFAULT 0.00,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, normalized_key)
);

CREATE TABLE vendor_aliases (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_id          UUID NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    alias_name         TEXT NOT NULL,
    alias_key          TEXT NOT NULL,
    UNIQUE (tenant_id, alias_key)
);

CREATE TABLE contracts (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    parent_contract_id UUID REFERENCES contracts(id),
    vendor_id          UUID NOT NULL REFERENCES vendors(id),
    title              TEXT NOT NULL,
    direction          TEXT NOT NULL CHECK (direction IN ('BUY_SIDE', 'SELL_SIDE', 'SAAS')),
    current_version    INT NOT NULL DEFAULT 1,
    effective_date     DATE NOT NULL,
    expiration_date    DATE,
    notice_days        INT NOT NULL DEFAULT 90,
    auto_renew         BOOLEAN NOT NULL DEFAULT TRUE,
    currency           CHAR(3) NOT NULL DEFAULT 'USD',
    status             TEXT NOT NULL CHECK (status IN ('INGESTING', 'NEEDS_REVIEW', 'ACTIVE', 'EXPIRED', 'TERMINATED')),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE contract_versions (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id        UUID NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
    version_number     INT NOT NULL,
    source_filename    TEXT NOT NULL,
    file_type          TEXT NOT NULL,
    sha256_hash        CHAR(64) NOT NULL,
    s3_encrypted_uri   TEXT NOT NULL,
    kms_key_id         TEXT NOT NULL,
    precedence_rank    INT NOT NULL DEFAULT 1,
    amendment_summary  TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, contract_id, version_number)
);

CREATE TABLE contract_clauses (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id        UUID NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
    version_number     INT NOT NULL DEFAULT 1,
    clause_type        TEXT NOT NULL,
    raw_text           TEXT NOT NULL,
    extracted_json     JSONB NOT NULL,
    page_number        INT,
    bbox_coordinates   JSONB,
    confidence_score   NUMERIC(4,3) NOT NULL,
    review_status      TEXT NOT NULL CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    verified_by        UUID REFERENCES users(id),
    embedding          VECTOR(1536),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE compiled_rules (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id        UUID NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
    contract_version   INT NOT NULL DEFAULT 1,
    clause_id          UUID REFERENCES contract_clauses(id),
    rule_version       INT NOT NULL DEFAULT 1,
    rule_type          TEXT NOT NULL,
    rule_payload       JSONB NOT NULL,
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    approved_by        UUID REFERENCES users(id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE purchase_orders (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_id          UUID NOT NULL REFERENCES vendors(id),
    po_number          TEXT NOT NULL,
    currency           CHAR(3) NOT NULL DEFAULT 'USD',
    authorized_amount  NUMERIC(18,2) NOT NULL,
    status             TEXT NOT NULL DEFAULT 'OPEN',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, po_number)
);

CREATE TABLE invoices (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_id          UUID NOT NULL REFERENCES vendors(id),
    contract_id        UUID REFERENCES contracts(id),
    po_number          TEXT,
    invoice_number     TEXT NOT NULL,
    invoice_date       DATE NOT NULL,
    due_date           DATE,
    currency           CHAR(3) NOT NULL DEFAULT 'USD',
    subtotal_amount    NUMERIC(18,2) NOT NULL,
    tax_amount         NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    discount_amount    NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    total_amount       NUMERIC(18,2) NOT NULL,
    idempotency_key    TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'PENDING_RECONCILIATION',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE invoice_lines (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    invoice_id         UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    line_number        INT NOT NULL,
    sku_or_service     TEXT NOT NULL,
    description        TEXT NOT NULL,
    quantity           NUMERIC(18,4) NOT NULL,
    unit_price         NUMERIC(18,4) NOT NULL,
    line_amount        NUMERIC(18,2) NOT NULL,
    service_start_date DATE,
    service_end_date   DATE
);

CREATE TABLE credit_notes (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    invoice_id         UUID REFERENCES invoices(id),
    vendor_id          UUID NOT NULL REFERENCES vendors(id),
    credit_note_number TEXT NOT NULL,
    currency           CHAR(3) NOT NULL DEFAULT 'USD',
    amount             NUMERIC(18,2) NOT NULL CHECK (amount >= 0),
    reason             TEXT NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, credit_note_number)
);

CREATE TABLE exchange_rates (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    from_currency      CHAR(3) NOT NULL,
    to_currency        CHAR(3) NOT NULL,
    rate               NUMERIC(18,8) NOT NULL CHECK (rate > 0),
    effective_date     DATE NOT NULL,
    UNIQUE (from_currency, to_currency, effective_date)
);

CREATE TABLE recovery_cases (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id        UUID NOT NULL REFERENCES contracts(id),
    invoice_id         UUID REFERENCES invoices(id),
    rule_id            UUID REFERENCES compiled_rules(id),
    discrepancy_type   TEXT NOT NULL,
    currency           CHAR(3) NOT NULL,
    expected_amount    NUMERIC(18,2) NOT NULL,
    actual_amount      NUMERIC(18,2) NOT NULL,
    variance_amount    NUMERIC(18,2) NOT NULL,
    recovered_amount   NUMERIC(18,2) NOT NULL DEFAULT 0.00,
    status             TEXT NOT NULL CHECK (status IN (
        'DETECTED', 'NEEDS_REVIEW', 'APPROVED', 'DISPUTED',
        'PARTIALLY_RECOVERED', 'RECOVERED', 'REJECTED', 'DISMISSED', 'CLOSED'
    )),
    evidence_packet    JSONB NOT NULL,
    reason_note        TEXT,
    assigned_to        UUID REFERENCES users(id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE saas_subscriptions (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_name        TEXT NOT NULL,
    product_name       TEXT NOT NULL,
    purchased_seats    INT NOT NULL CHECK (purchased_seats >= 0),
    active_seats       INT, -- NULL indicates unknown usage, never assumed inactive
    annual_cost        NUMERIC(18,2) NOT NULL,
    currency           CHAR(3) NOT NULL DEFAULT 'USD',
    renewal_date       DATE NOT NULL,
    notice_days        INT NOT NULL DEFAULT 60,
    usage_source       TEXT NOT NULL DEFAULT 'UNKNOWN',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE integration_configs (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider           TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'CONFIGURED',
    last_sync_at       TIMESTAMPTZ,
    last_cursor        TEXT,
    error_message      TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, provider)
);

CREATE TABLE audit_vault (
    id                 BIGSERIAL PRIMARY KEY,
    tenant_id          UUID NOT NULL,
    actor_id           TEXT NOT NULL,
    actor_type         TEXT NOT NULL CHECK (actor_type IN ('SYSTEM_RULE', 'LLM_ROUTER', 'HUMAN')),
    action             TEXT NOT NULL,
    entity_type        TEXT NOT NULL,
    entity_id          TEXT NOT NULL,
    payload_json       JSONB NOT NULL,
    prev_hash          CHAR(64) NOT NULL,
    entry_hash         CHAR(64) NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Enforce append-only semantics on audit_vault
CREATE OR REPLACE FUNCTION prevent_audit_mutation() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_vault is append-only; UPDATE and DELETE are prohibited';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_vault_immutable
BEFORE UPDATE OR DELETE ON audit_vault
FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();

-- Indexes for multi-tenant scale
CREATE INDEX idx_invoices_tenant_vendor ON invoices (tenant_id, vendor_id, invoice_date);
CREATE INDEX idx_recovery_tenant_status ON recovery_cases (tenant_id, status);
CREATE INDEX idx_contracts_tenant_exp ON contracts (tenant_id, expiration_date);
CREATE INDEX idx_audit_tenant_created ON audit_vault (tenant_id, created_at);

-- Row-Level Security
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE vendors ENABLE ROW LEVEL SECURITY;
ALTER TABLE contracts ENABLE ROW LEVEL SECURITY;
ALTER TABLE contract_clauses ENABLE ROW LEVEL SECURITY;
ALTER TABLE compiled_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE recovery_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE saas_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_vault ENABLE ROW LEVEL SECURITY;
