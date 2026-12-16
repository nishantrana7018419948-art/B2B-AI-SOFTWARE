import os, tempfile, unittest
import sys
sys.path.insert(0, os.path.abspath("backend"))

from fastapi.testclient import TestClient
from app.config import settings
from app.db import init_db
from app import main as app_main


class TestEndToEndDemoWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        os.environ["MARGINPACT_DB_PATH"] = self.tmp.name
        object.__setattr__(settings, "db_path", self.tmp.name)
        init_db(self.tmp.name)
        self.client = TestClient(app_main.app)

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_full_11_step_inr_overcharge_demo_and_cross_tenant_isolation(self):
        # 1. Create Organization A
        r1 = self.client.post("/api/v1/auth/register-org", json={
            "org_name": "Apex Manufacturing India",
            "base_currency": "INR",
            "admin_email": "cfo@apex.in",
            "admin_name": "Rohan Sharma",
            "admin_password": "StrongPassword123!",
        })
        self.assertEqual(r1.status_code, 200)
        headers_a = {"Authorization": f"Bearer {r1.json()['access_token']}"}

        # 2. Upload sample vendor contract (500 INR unit price)
        contract_txt = b"Master Supply Agreement\nSKU: STEEL-ROD-10MM\nAgreed unit price of 500 INR per unit.\nPayment Terms: Net 45 days."
        r2 = self.client.post(
            "/api/v1/contracts/upload",
            headers=headers_a,
            data={"title": "Steel Supply MSA", "vendor_name": "Bharat Alloys", "direction": "BUY_SIDE", "effective_date": "2026-01-01", "expiration_date": "2027-01-01", "currency": "INR"},
            files={"file": ("steel_msa.txt", contract_txt, "text/plain")},
        )
        self.assertEqual(r2.status_code, 200)
        contract_id = r2.json()["contract_id"]
        clauses = r2.json()["extracted_clauses"]
        unit_clause = next(c for c in clauses if c["clause_type"] == "UNIT_RATE_LIMIT")

        # 3 & 4. Review and approve extracted rule
        r3 = self.client.post(f"/api/v1/clauses/{unit_clause['clause_id']}/approve", headers=headers_a, json={})
        self.assertEqual(r3.status_code, 200)

        # 5 & 6. Import invoice charging 650 INR for 10,000 units -> 1,500,000 INR overcharge
        r4 = self.client.post("/api/v1/invoices/reconcile", headers=headers_a, json={
            "vendor_name": "Bharat Alloys",
            "contract_id": contract_id,
            "invoice_number": "INV-2026-889",
            "invoice_date": "2026-12-01",
            "currency": "INR",
            "lines": [{"sku": "STEEL-ROD-10MM", "description": "Steel Rods", "quantity": "10000", "unit_price": "650"}],
        })
        self.assertEqual(r4.status_code, 200)
        cases = r4.json()["cases_created"]
        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0]["variance_amount"], "1500000.00")
        case_id = cases[0]["case_id"]

        # 7. Generate PDF & CSV evidence packets
        pdf_res = self.client.get(f"/api/v1/recovery-cases/{case_id}/evidence.pdf", headers=headers_a)
        self.assertEqual(pdf_res.status_code, 200)
        self.assertTrue(pdf_res.content.startswith(b"%PDF"))

        csv_res = self.client.get(f"/api/v1/recovery-cases/{case_id}/evidence.csv", headers=headers_a)
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("1500000.00", csv_res.text)

        # Cross-tenant isolation check: Org B cannot access Org A's recovery case
        r_b = self.client.post("/api/v1/auth/register-org", json={
            "org_name": "Rival Corp", "base_currency": "USD",
            "admin_email": "cfo@rival.com", "admin_name": "Rival", "admin_password": "StrongPassword123!"
        })
        headers_b = {"Authorization": f"Bearer {r_b.json()['access_token']}"}
        self.assertEqual(self.client.get(f"/api/v1/recovery-cases/{case_id}/evidence.pdf", headers=headers_b).status_code, 404)

        # 8 & 9. Approve recovery case and record confirmed recovery
        self.assertEqual(self.client.post(f"/api/v1/recovery-cases/{case_id}/transition", headers=headers_a, json={"new_status": "APPROVED"}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/v1/recovery-cases/{case_id}/transition", headers=headers_a, json={"new_status": "DISPUTED"}).status_code, 200)
        self.assertEqual(self.client.post(f"/api/v1/recovery-cases/{case_id}/transition", headers=headers_a, json={"new_status": "RECOVERED", "recovered_amount": "1500000.00"}).status_code, 200)

        # 10. Executive dashboard updated
        dash = self.client.get("/api/v1/dashboard/summary", headers=headers_a).json()
        self.assertEqual(dash["confirmed_recovered_money"], "1500000.00")
        self.assertEqual(dash["potential_financial_leakage"], "0.00")

        # 11. Audit chain verified
        audit = self.client.get("/api/v1/audit/verify", headers=headers_a).json()
        self.assertTrue(audit["chain_valid"])
