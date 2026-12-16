import unittest
from decimal import Decimal
import sys, os
sys.path.insert(0, os.path.abspath("backend"))

from app.rules.engine import DeterministicRulesEngine, to_decimal, quantize_money


class TestDeterministicRulesEngine(unittest.TestCase):
    def setUp(self):
        self.engine = DeterministicRulesEngine()

    def test_golden_inr_overcharge_500_vs_650(self):
        res = self.engine.evaluate(
            contract_id="c-1",
            contract_version=1,
            rule_id="r-1",
            rule_version=1,
            rule_type="UNIT_RATE_LIMIT",
            rule_payload={"max_unit_price": "500", "currency": "INR"},
            tx={"invoice_ref": "INV-1001", "quantity": "10000", "unit_price": "650", "currency": "INR"},
        )
        self.assertTrue(res.is_discrepancy)
        self.assertEqual(res.expected_amount, Decimal("5000000.00"))
        self.assertEqual(res.actual_amount, Decimal("6500000.00"))
        self.assertEqual(res.difference, Decimal("1500000.00"))
        self.assertEqual(res.currency, "INR")

    def test_clean_control_case_no_discrepancy(self):
        res = self.engine.evaluate(
            contract_id="c-1", contract_version=1, rule_id="r-1", rule_version=1,
            rule_type="UNIT_RATE_LIMIT",
            rule_payload={"max_unit_price": "500", "currency": "INR"},
            tx={"invoice_ref": "INV-1002", "quantity": "10000", "unit_price": "500", "currency": "INR"},
        )
        self.assertFalse(res.is_discrepancy)
        self.assertEqual(res.difference, Decimal("0.00"))

    def test_prohibit_binary_float(self):
        with self.assertRaises(TypeError):
            to_decimal(19.99, "unit_price")

    def test_rounding_half_up_and_determinism(self):
        self.assertEqual(quantize_money(Decimal("10.005")), Decimal("10.01"))
        args = dict(
            contract_id="c-2", contract_version=2, rule_id="r-2", rule_version=1,
            rule_type="PRICE_ESCALATION_CAP",
            rule_payload={"prior_unit_price": "100.00", "max_escalation_pct": "3.5"},
            tx={"invoice_ref": "INV-2", "quantity": "10", "unit_price": "108.00", "currency": "USD"},
        )
        r1 = self.engine.evaluate(**args)
        r2 = self.engine.evaluate(**args)
        self.assertEqual(r1.to_dict(), r2.to_dict())
        self.assertEqual(r1.difference, Decimal("45.00"))

    def test_tiered_discount_volume_rebate_sla_and_renewal(self):
        tier_res = self.engine.evaluate(
            contract_id="c-3", contract_version=1, rule_id="r-3", rule_version=1,
            rule_type="TIERED_DISCOUNT",
            rule_payload={"tiers": [{"min_qty": 0, "max_qty": 999, "unit_price": "10"}, {"min_qty": 1000, "max_qty": None, "unit_price": "8"}]},
            tx={"invoice_ref": "INV-3", "quantity": "1000", "actual_amount": "10000.00", "currency": "USD"},
        )
        self.assertTrue(tier_res.is_discrepancy)
        self.assertEqual(tier_res.difference, Decimal("2000.00"))

        reb_res = self.engine.evaluate(
            contract_id="c-4", contract_version=1, rule_id="r-4", rule_version=1,
            rule_type="VOLUME_REBATE",
            rule_payload={"threshold_amount": "500000", "rebate_pct": "2"},
            tx={"invoice_ref": "INV-4", "cumulative_spend": "600000", "claimed_rebate": "0", "currency": "INR"},
        )
        self.assertEqual(reb_res.difference, Decimal("12000.00"))

        sla_res = self.engine.evaluate(
            contract_id="c-5", contract_version=1, rule_id="r-5", rule_version=1,
            rule_type="SLA_CREDIT",
            rule_payload={"min_uptime_pct": "99.9", "credit_pct": "10"},
            tx={"invoice_ref": "INV-5", "observed_uptime_pct": "99.1", "monthly_fee": "20000", "currency": "USD"},
        )
        self.assertEqual(sla_res.difference, Decimal("2000.00"))

        ren_res = self.engine.evaluate(
            contract_id="c-6", contract_version=1, rule_id="r-6", rule_version=1,
            rule_type="RENEWAL_NOTICE",
            rule_payload={"expiration_date": "2027-02-01", "notice_days": 60, "annual_value": "50000"},
            tx={"invoice_ref": "REN-1", "evaluation_date": "2026-12-16", "currency": "USD"},
        )
        self.assertTrue(ren_res.is_discrepancy)
        self.assertEqual(ren_res.difference, Decimal("50000.00"))
