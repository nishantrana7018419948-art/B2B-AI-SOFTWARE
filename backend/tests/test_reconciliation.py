import os, tempfile, unittest
import sys
sys.path.insert(0, os.path.abspath("backend"))

from app.db import init_db, get_conn
from app.tenants.service import create_organization_and_admin
from app.reconciliation.engine import ingest_and_reconcile_invoice, normalize_vendor_name


class TestReconciliation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        init_db(self.tmp.name)

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_vendor_normalization(self):
        self.assertEqual(normalize_vendor_name("Acme Logistics Pvt. Ltd."), normalize_vendor_name("ACME LOGISTICS"))

    def test_idempotency_and_duplicate_detection(self):
        with get_conn(self.tmp.name) as conn:
            org = create_organization_and_admin(
                conn, org_name="TestCo", base_currency="INR",
                admin_email="a@test.co", admin_name="Admin", admin_password="StrongPassword123!"
            )
            tid, uid = org["organization_id"], org["user_id"]
            conn.execute("INSERT INTO vendors (id, tenant_id, canonical_name, normalized_key, created_at) VALUES ('v1', ?, 'Bharat Steel', 'bharatsteel', '2026-01-01')", (tid,))
            conn.execute("INSERT INTO contracts (id, tenant_id, vendor_id, title, direction, effective_date, expiration_date, currency, status, created_at) VALUES ('c1', ?, 'v1', 'Steel MSA', 'BUY_SIDE', '2026-01-01', '2026-12-31', 'INR', 'ACTIVE', '2026-01-01')", (tid,))

            first = ingest_and_reconcile_invoice(
                conn, tenant_id=tid, actor_id=uid, vendor_name="Bharat Steel",
                contract_id="c1", invoice_number="INV-99", invoice_date="2026-06-01",
                currency="INR", lines=[{"sku": "STL", "quantity": "10", "unit_price": "500"}],
                idempotency_key="k1"
            )
            self.assertFalse(first["idempotent_replay"])

            replay = ingest_and_reconcile_invoice(
                conn, tenant_id=tid, actor_id=uid, vendor_name="Bharat Steel",
                contract_id="c1", invoice_number="INV-99", invoice_date="2026-06-01",
                currency="INR", lines=[{"sku": "STL", "quantity": "10", "unit_price": "500"}],
                idempotency_key="k1"
            )
            self.assertTrue(replay["idempotent_replay"])

            # Different idempotency key, same invoice_number -> duplicate billing detected
            dup = ingest_and_reconcile_invoice(
                conn, tenant_id=tid, actor_id=uid, vendor_name="Bharat Steel",
                contract_id="c1", invoice_number="INV-99", invoice_date="2026-06-02",
                currency="INR", lines=[{"sku": "STL", "quantity": "10", "unit_price": "500"}],
                idempotency_key="k2"
            )
            self.assertEqual(dup["cases_created"][0]["discrepancy_type"], "DUPLICATE_BILLING")
