import os, platform, sys, tempfile, time, tracemalloc, uuid
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../backend")))

from app.db import init_db, get_conn
from app.tenants.service import create_organization_and_admin
from app.rules.engine import DeterministicRulesEngine

def main():
    tracemalloc.start()
    tmp = tempfile.NamedTemporaryFile(delete=False)
    tmp.close()
    init_db(tmp.name)

    engine = DeterministicRulesEngine()
    t_rule_start = time.perf_counter()
    for i in range(100_000):
        engine.evaluate(
            contract_id="c-bench",
            contract_version=1,
            rule_id="r-bench",
            rule_version=1,
            rule_type="UNIT_RATE_LIMIT",
            rule_payload={"max_unit_price": "500", "currency": "INR"},
            tx={"invoice_ref": f"INV-{i}", "quantity": "10", "unit_price": "650" if i % 10 == 0 else "500", "currency": "INR"},
        )
    rule_elapsed = time.perf_counter() - t_rule_start

    t_db_start = time.perf_counter()
    with get_conn(tmp.name) as conn:
        org = create_organization_and_admin(
            conn, org_name="BenchOrg", base_currency="INR",
            admin_email="b@bench.io", admin_name="Bench", admin_password="Password123!"
        )
        tid = org["organization_id"]
        conn.execute("INSERT INTO vendors (id, tenant_id, canonical_name, normalized_key, created_at) VALUES ('v-b', ?, 'Bench Vendor', 'benchvendor', '2026-01-01')", (tid,))
        contracts = [(f"c-{i}", tid, "v-b", f"Contract {i}", "BUY_SIDE", "2026-01-01", "2027-01-01", "INR", "ACTIVE", "2026-01-01") for i in range(1000)]
        conn.executemany("INSERT INTO contracts (id, tenant_id, vendor_id, title, direction, effective_date, expiration_date, currency, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", contracts)

        invoices = [(f"inv-{i}", tid, "v-b", f"c-{i % 1000}", f"INV-{i}", "2026-06-01", "INR", "5000.00", "5000.00", f"idem-{i}", "RECONCILED", "2026-06-01") for i in range(10_000)]
        conn.executemany("INSERT INTO invoices (id, tenant_id, vendor_id, contract_id, invoice_number, invoice_date, currency, subtotal_amount, total_amount, idempotency_key, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", invoices)

        lines = [(f"ln-{i}", tid, f"inv-{i % 10_000}", (i % 10) + 1, "SKU-1", "Item", "10", "500", "5000.00") for i in range(100_000)]
        conn.executemany("INSERT INTO invoice_lines (id, tenant_id, invoice_id, line_number, sku_or_service, description, quantity, unit_price, line_amount) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", lines)

    db_elapsed = time.perf_counter() - t_db_start

    t_q_start = time.perf_counter()
    with get_conn(tmp.name) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM invoice_lines WHERE tenant_id = ?", (tid,)).fetchone()[0]
    q_elapsed = time.perf_counter() - t_q_start

    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    os.unlink(tmp.name)

    print(f"Platform: {platform.platform()} | Python: {platform.python_version()} | CPUs: {os.cpu_count()}")
    print(f"100,000 Rule Evaluations: {rule_elapsed:.3f}s ({100_000 / rule_elapsed:,.0f} evals/sec)")
    print(f"1,000 Contracts + 10,000 Invoices + 100,000 Lines DB Insert: {db_elapsed:.3f}s")
    print(f"100,000-Line Tenant Count Query: {q_elapsed*1000:.2f}ms (count={cnt})")
    print(f"Peak Python Memory: {peak_mem / (1024*1024):.2f} MB")

if __name__ == "__main__":
    main()
