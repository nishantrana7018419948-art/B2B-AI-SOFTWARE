import sqlite3
from contextlib import contextmanager
from typing import Iterator
from .config import settings

LOCAL_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    base_currency TEXT NOT NULL DEFAULT 'USD',
    retention_days INTEGER NOT NULL DEFAULT 2555,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('ADMIN', 'FINANCE', 'PROCUREMENT', 'LEGAL', 'AUDITOR', 'VIEWER')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, email)
);

CREATE TABLE IF NOT EXISTS vendors (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    canonical_name TEXT NOT NULL,
    normalized_key TEXT NOT NULL,
    tax_id TEXT,
    risk_score TEXT NOT NULL DEFAULT '0.00',
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, normalized_key)
);

CREATE TABLE IF NOT EXISTS vendor_aliases (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_id TEXT NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    alias_name TEXT NOT NULL,
    alias_key TEXT NOT NULL,
    UNIQUE (tenant_id, alias_key)
);

CREATE TABLE IF NOT EXISTS contracts (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    parent_contract_id TEXT REFERENCES contracts(id),
    vendor_id TEXT NOT NULL REFERENCES vendors(id),
    title TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('BUY_SIDE', 'SELL_SIDE', 'SAAS')),
    current_version INTEGER NOT NULL DEFAULT 1,
    effective_date TEXT NOT NULL,
    expiration_date TEXT,
    notice_days INTEGER NOT NULL DEFAULT 90,
    auto_renew INTEGER NOT NULL DEFAULT 1,
    currency TEXT NOT NULL DEFAULT 'USD',
    status TEXT NOT NULL CHECK (status IN ('INGESTING', 'NEEDS_REVIEW', 'ACTIVE', 'EXPIRED', 'TERMINATED')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contract_versions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    source_filename TEXT NOT NULL,
    file_type TEXT NOT NULL,
    sha256_hash TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    precedence_rank INTEGER NOT NULL DEFAULT 1,
    amendment_summary TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, contract_id, version_number)
);

CREATE TABLE IF NOT EXISTS contract_clauses (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL DEFAULT 1,
    clause_type TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    extracted_json TEXT NOT NULL,
    page_number INTEGER,
    bbox_json TEXT,
    confidence_score TEXT NOT NULL,
    review_status TEXT NOT NULL CHECK (review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    verified_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS compiled_rules (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
    contract_version INTEGER NOT NULL DEFAULT 1,
    clause_id TEXT REFERENCES contract_clauses(id),
    rule_version INTEGER NOT NULL DEFAULT 1,
    rule_type TEXT NOT NULL,
    rule_payload TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    approved_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_id TEXT NOT NULL REFERENCES vendors(id),
    po_number TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    authorized_amount TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, po_number)
);

CREATE TABLE IF NOT EXISTS invoices (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_id TEXT NOT NULL REFERENCES vendors(id),
    contract_id TEXT REFERENCES contracts(id),
    po_number TEXT,
    invoice_number TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    due_date TEXT,
    currency TEXT NOT NULL DEFAULT 'USD',
    subtotal_amount TEXT NOT NULL,
    tax_amount TEXT NOT NULL DEFAULT '0.00',
    discount_amount TEXT NOT NULL DEFAULT '0.00',
    total_amount TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING_RECONCILIATION',
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS invoice_lines (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    invoice_id TEXT NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    line_number INTEGER NOT NULL,
    sku_or_service TEXT NOT NULL,
    description TEXT NOT NULL,
    quantity TEXT NOT NULL,
    unit_price TEXT NOT NULL,
    line_amount TEXT NOT NULL,
    service_start_date TEXT,
    service_end_date TEXT
);

CREATE TABLE IF NOT EXISTS credit_notes (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    invoice_id TEXT REFERENCES invoices(id),
    vendor_id TEXT NOT NULL REFERENCES vendors(id),
    credit_note_number TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    amount TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, credit_note_number)
);

CREATE TABLE IF NOT EXISTS exchange_rates (
    id TEXT PRIMARY KEY,
    from_currency TEXT NOT NULL,
    to_currency TEXT NOT NULL,
    rate TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    UNIQUE (from_currency, to_currency, effective_date)
);

CREATE TABLE IF NOT EXISTS recovery_cases (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    contract_id TEXT NOT NULL REFERENCES contracts(id),
    invoice_id TEXT REFERENCES invoices(id),
    rule_id TEXT REFERENCES compiled_rules(id),
    discrepancy_type TEXT NOT NULL,
    currency TEXT NOT NULL,
    expected_amount TEXT NOT NULL,
    actual_amount TEXT NOT NULL,
    variance_amount TEXT NOT NULL,
    recovered_amount TEXT NOT NULL DEFAULT '0.00',
    status TEXT NOT NULL CHECK (status IN (
        'DETECTED', 'NEEDS_REVIEW', 'APPROVED', 'DISPUTED',
        'PARTIALLY_RECOVERED', 'RECOVERED', 'REJECTED', 'DISMISSED', 'CLOSED'
    )),
    evidence_packet TEXT NOT NULL,
    reason_note TEXT,
    assigned_to TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS saas_subscriptions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    vendor_name TEXT NOT NULL,
    product_name TEXT NOT NULL,
    purchased_seats INTEGER NOT NULL,
    active_seats INTEGER,
    annual_cost TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    renewal_date TEXT NOT NULL,
    notice_days INTEGER NOT NULL DEFAULT 60,
    usage_source TEXT NOT NULL DEFAULT 'UNKNOWN',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS integration_configs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'CONFIGURED',
    last_sync_at TEXT,
    last_cursor TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, provider)
);

CREATE TABLE IF NOT EXISTS audit_vault (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('SYSTEM_RULE', 'LLM_ROUTER', 'HUMAN')),
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
BEFORE UPDATE ON audit_vault
BEGIN
    SELECT RAISE(ABORT, 'audit_vault is append-only; UPDATE prohibited');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
BEFORE DELETE ON audit_vault
BEGIN
    SELECT RAISE(ABORT, 'audit_vault is append-only; DELETE prohibited');
END;
"""

def init_db(db_path: str | None = None) -> None:
    path = db_path or settings.db_path
    conn = sqlite3.connect(path)
    try:
        conn.executescript(LOCAL_SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()

@contextmanager
def get_conn(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or settings.db_path
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
