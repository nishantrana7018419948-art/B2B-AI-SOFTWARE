"""Initial MarginPact AI PostgreSQL schema

Revision ID: 0001
Revises:
Create Date: 2026-12-16
"""
from pathlib import Path
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql_path = Path(__file__).resolve().parents[3] / "schema" / "postgres_schema.sql"
    op.execute(sql_path.read_text(encoding="utf-8"))


def downgrade() -> None:
    for tbl in [
        "audit_vault", "integration_configs", "saas_subscriptions", "recovery_cases",
        "exchange_rates", "credit_notes", "invoice_lines", "invoices", "purchase_orders",
        "compiled_rules", "contract_clauses", "contract_versions", "contracts",
        "vendor_aliases", "vendors", "users", "organizations",
    ]:
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
