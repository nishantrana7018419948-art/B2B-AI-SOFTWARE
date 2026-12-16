import os, sys, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../backend")))

from fastapi.testclient import TestClient
from app.config import settings
from app.db import init_db
from app import main as app_main

def main():
    tmp = tempfile.NamedTemporaryFile(delete=False)
    tmp.close()
    object.__setattr__(settings, "db_path", tmp.name)
    init_db(tmp.name)
    client = TestClient(app_main.app)

    # 1. Create Organization
    org = client.post("/api/v1/auth/register-org", json={
        "org_name": "Apex Manufacturing India",
        "base_currency": "INR",
        "admin_email": "cfo@apex.in",
        "admin_name": "Rohan Sharma",
        "admin_password": "StrongPassword123!",
    }).json()
    headers = {"Authorization": f"Bearer {org['access_token']}"}
    print("[1] Organization created:", org["organization_id"])

    # 2-3. Upload contract & extract terms
    with open(os.path.join(os.path.dirname(__file__), "sample_data/vendor_contract.txt"), "rb") as f:
        up = client.post(
            "/api/v1/contracts/upload",
            headers=headers,
            data={"title": "Steel Supply MSA", "vendor_name": "Bharat Alloys Pvt. Ltd.", "direction": "BUY_SIDE", "effective_date": "2026-01-01", "expiration_date": "2027-01-01", "currency": "INR"},
            files={"file": ("vendor_contract.txt", f.read(), "text/plain")},
        ).json()
    contract_id = up["contract_id"]
    unit_clause = next(c for c in up["extracted_clauses"] if c["clause_type"] == "UNIT_RATE_LIMIT")
    print("[2-3] Contract uploaded & clause extracted:", unit_clause["extracted_json"])

    # 4. Approve rule
    client.post(f"/api/v1/clauses/{unit_clause['clause_id']}/approve", headers=headers, json={})
    print("[4] Deterministic rule approved and compiled.")

    # 5-6. Import CSV invoices & detect discrepancies
    with open(os.path.join(os.path.dirname(__file__), "sample_data/vendor_invoices.csv"), "rb") as f:
        imp = client.post(
            "/api/v1/integrations/csv-import",
            headers=headers,
            data={"contract_id": contract_id},
            files={"file": ("vendor_invoices.csv", f.read(), "text/csv")},
        ).json()
    cases = [c for r in imp["results"] for c in r["cases_created"]]
    print(f"[5-6] Imported {imp['imported_rows']} invoices; detected {len(cases)} discrepancy:", cases[0])

    # 7. Generate PDF & CSV Evidence Packets
    case_id = cases[0]["case_id"]
    pdf_bytes = client.get(f"/api/v1/recovery-cases/{case_id}/evidence.pdf", headers=headers).content
    csv_text = client.get(f"/api/v1/recovery-cases/{case_id}/evidence.csv", headers=headers).text
    print(f"[7] Evidence PDF ({len(pdf_bytes)} bytes) and CSV ({len(csv_text.splitlines())} lines) generated.")

    # 8-9. Approve & record confirmed recovery
    client.post(f"/api/v1/recovery-cases/{case_id}/transition", headers=headers, json={"new_status": "APPROVED"})
    client.post(f"/api/v1/recovery-cases/{case_id}/transition", headers=headers, json={"new_status": "DISPUTED"})
    client.post(f"/api/v1/recovery-cases/{case_id}/transition", headers=headers, json={"new_status": "RECOVERED", "recovered_amount": "1500000.00"})
    print("[8-9] Recovery case approved, disputed, and confirmed recovered: 1,500,000.00 INR")

    # 10-11. Dashboard & Audit
    dash = client.get("/api/v1/dashboard/summary", headers=headers).json()
    audit = client.get("/api/v1/audit/verify", headers=headers).json()
    print("[10] Dashboard Summary:", dash)
    print("[11] Audit Chain Valid:", audit)
    os.unlink(tmp.name)

if __name__ == "__main__":
    main()
