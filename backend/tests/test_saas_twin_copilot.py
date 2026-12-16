import os, tempfile, unittest
import sys
sys.path.insert(0, os.path.abspath("backend"))

from app.db import init_db, get_conn
from app.tenants.service import create_organization_and_admin
from app.analytics.saas_waste import analyze_saas_portfolio
from app.analytics.digital_twin import simulate_financial_scenario


class TestSaasAndDigitalTwin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        init_db(self.tmp.name)

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_missing_usage_treated_as_unknown_not_inactive(self):
        with get_conn(self.tmp.name) as conn:
            org = create_organization_and_admin(
                conn, org_name="SaaSCo", base_currency="USD",
                admin_email="cfo@saas.co", admin_name="CFO", admin_password="Password123!"
            )
            tid = org["organization_id"]
            conn.execute(
                """
                INSERT INTO saas_subscriptions (
                    id, tenant_id, vendor_name, product_name, purchased_seats, active_seats,
                    annual_cost, currency, renewal_date, notice_days, usage_source, created_at
                ) VALUES ('s1', ?, 'Figma', 'Figma Org', 50, NULL, '30000.00', 'USD', '2027-01-30', 30, 'UNKNOWN', '2026-12-16')
                """,
                (tid,),
            )
            res = analyze_saas_portfolio(conn, tid)
            sub = res["subscriptions"][0]
            self.assertEqual(sub["utilization_status"], "UNKNOWN")
            self.assertEqual(sub["estimated_annual_waste"], "0.00")

    def test_digital_twin_simulation(self):
        sim = simulate_financial_scenario(
            baseline_annual_spend="100000.00",
            currency="USD",
            vendor_price_change_pct="10",
            seat_reduction_pct="20",
            volume_discount_pct="5",
            fx_rate_multiplier="1.0",
        )
        self.assertTrue(sim["is_hypothetical"])
        self.assertEqual(sim["projected_annual_spend"], "83600.00")
        self.assertEqual(sim["net_annual_impact"], "-16400.00")
