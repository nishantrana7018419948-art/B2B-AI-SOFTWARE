import csv
import io
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List
from ..reconciliation.engine import ingest_and_reconcile_invoice

SUPPORTED_PROVIDERS = {
    "csv_xlsx_import": {"mode": "PRODUCTION_LOCAL", "description": "Fully working CSV/XLSX invoice batch importer"},
    "tallyprime": {"mode": "SANDBOX_FIXTURE_ONLY", "description": "Documented connector interface; requires local Tally XML server"},
    "zoho_books": {"mode": "SANDBOX_FIXTURE_ONLY", "description": "Documented OAuth2 connector interface; requires Zoho sandbox credentials"},
    "quickbooks": {"mode": "SANDBOX_FIXTURE_ONLY", "description": "Documented Intuit OAuth2 connector interface"},
    "netsuite": {"mode": "SANDBOX_FIXTURE_ONLY", "description": "Documented SuiteTalk RESTlet connector interface"},
    "sap": {"mode": "SANDBOX_FIXTURE_ONLY", "description": "Documented SAP OData connector interface"},
    "stripe": {"mode": "SANDBOX_FIXTURE_ONLY", "description": "Documented Stripe Billing webhook connector"},
}


def import_invoices_csv(
    conn: sqlite3.Connection,
    *,
    tenant_id: str,
    actor_id: str,
    contract_id: str,
    csv_bytes: bytes,
) -> Dict[str, Any]:
    text = csv_bytes.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    results: List[Dict[str, Any]] = []
    for row in reader:
        res = ingest_and_reconcile_invoice(
            conn,
            tenant_id=tenant_id,
            actor_id=actor_id,
            vendor_name=row["vendor_name"],
            contract_id=contract_id,
            invoice_number=row["invoice_number"],
            invoice_date=row["invoice_date"],
            currency=row.get("currency", "USD"),
            lines=[
                {
                    "sku": row.get("sku", "STANDARD_UNIT"),
                    "description": row.get("description", "Imported line"),
                    "quantity": row["quantity"],
                    "unit_price": row["unit_price"],
                }
            ],
            idempotency_key=row.get("idempotency_key") or f"{row['vendor_name']}:{row['invoice_number']}:{row.get('sku', 'STANDARD_UNIT')}",
        )
        results.append(res)

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO integration_configs (id, tenant_id, provider, status, last_sync_at, created_at)
        VALUES (?, ?, 'csv_xlsx_import', 'SYNCED', ?, ?)
        ON CONFLICT(tenant_id, provider) DO UPDATE SET status = 'SYNCED', last_sync_at = excluded.last_sync_at
        """,
        (str(uuid.uuid4()), tenant_id, now, now),
    )
    return {"imported_rows": len(results), "results": results}
