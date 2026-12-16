from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Any, Dict, List, Optional


MONEY_QUANT = Decimal("0.01")


def to_decimal(value: Any, field_name: str = "value") -> Decimal:
    if isinstance(value, float):
        raise TypeError(f"Binary float prohibited for financial field '{field_name}'. Pass str, int, or Decimal.")
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid decimal for '{field_name}': {value}") from exc
    if d.is_nan() or d.is_infinite():
        raise ValueError(f"Non-finite decimal prohibited for '{field_name}'")
    return d


def quantize_money(amount: Decimal) -> Decimal:
    return amount.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


@dataclass
class RuleEvaluationResult:
    contract_id: str
    contract_version: int
    rule_id: str
    rule_version: int
    rule_type: str
    invoice_ref: str
    currency: str
    expected_amount: Decimal
    actual_amount: Decimal
    difference: Decimal  # positive = overcharge / recoverable leakage
    is_discrepancy: bool
    calculation_steps: List[str]
    evidence_references: List[str]
    review_status: str = "DETECTED"
    assumptions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "contract_id": self.contract_id,
            "contract_version": self.contract_version,
            "rule_id": self.rule_id,
            "rule_version": self.rule_version,
            "rule_type": self.rule_type,
            "invoice_ref": self.invoice_ref,
            "currency": self.currency,
            "expected_amount": str(self.expected_amount),
            "actual_amount": str(self.actual_amount),
            "difference": str(self.difference),
            "is_discrepancy": self.is_discrepancy,
            "calculation_steps": self.calculation_steps,
            "evidence_references": self.evidence_references,
            "review_status": self.review_status,
            "assumptions": self.assumptions,
        }


class DeterministicRulesEngine:
    """
    Executes typed, versioned commercial rules using Decimal arithmetic.
    Identical inputs and rule versions always produce identical outputs.
    """

    SUPPORTED_RULES = {
        "FIXED_PRICE",
        "UNIT_RATE_LIMIT",
        "TIERED_DISCOUNT",
        "VOLUME_REBATE",
        "SUBSCRIPTION_ENTITLEMENT",
        "RENEWAL_NOTICE",
        "SLA_CREDIT",
        "PRICE_ESCALATION_CAP",
        "MINIMUM_COMMITMENT",
        "DUPLICATE_BILLING",
        "PAYMENT_TERM_DISCREPANCY",
    }

    def evaluate(
        self,
        *,
        contract_id: str,
        contract_version: int,
        rule_id: str,
        rule_version: int,
        rule_type: str,
        rule_payload: Dict[str, Any],
        tx: Dict[str, Any],
    ) -> RuleEvaluationResult:
        if rule_type not in self.SUPPORTED_RULES:
            raise ValueError(f"Unsupported rule_type: {rule_type}")

        currency = str(tx.get("currency") or rule_payload.get("currency") or "USD").upper()
        invoice_ref = str(tx.get("invoice_ref") or tx.get("invoice_number") or "N/A")
        evidence_refs = list(rule_payload.get("evidence_references", []))
        if tx.get("line_ref"):
            evidence_refs.append(str(tx["line_ref"]))

        if rule_type == "UNIT_RATE_LIMIT":
            max_rate = to_decimal(rule_payload["max_unit_price"], "max_unit_price")
            qty = to_decimal(tx["quantity"], "quantity")
            actual_rate = to_decimal(tx["unit_price"], "unit_price")
            if qty < 0 or max_rate < 0:
                raise ValueError("Quantity and contracted max_unit_price must be non-negative")
            expected = quantize_money(max_rate * qty)
            actual = quantize_money(actual_rate * qty)
            diff = quantize_money(actual - expected)
            steps = [
                f"Contracted unit rate limit = {max_rate} {currency}",
                f"Invoiced unit rate = {actual_rate} {currency}",
                f"Invoiced quantity = {qty}",
                f"Expected amount = {max_rate} * {qty} = {expected} {currency}",
                f"Actual amount = {actual_rate} * {qty} = {actual} {currency}",
                f"Variance (Actual - Expected) = {diff} {currency}",
            ]
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=expected,
                actual_amount=actual,
                difference=diff,
                is_discrepancy=diff > Decimal("0.00"),
                calculation_steps=steps,
                evidence_references=evidence_refs,
            )

        if rule_type == "FIXED_PRICE":
            contracted_fee = quantize_money(to_decimal(rule_payload["fixed_amount"], "fixed_amount"))
            actual_fee = quantize_money(to_decimal(tx["actual_amount"], "actual_amount"))
            diff = quantize_money(actual_fee - contracted_fee)
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=contracted_fee,
                actual_amount=actual_fee,
                difference=diff,
                is_discrepancy=diff > Decimal("0.00"),
                calculation_steps=[
                    f"Contracted fixed price = {contracted_fee} {currency}",
                    f"Invoiced amount = {actual_fee} {currency}",
                    f"Variance = {diff} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "TIERED_DISCOUNT":
            # tiers: [{"min_qty": 0, "max_qty": 999, "unit_price": "100"}, {"min_qty": 1000, "max_qty": null, "unit_price": "80"}]
            qty = to_decimal(tx["quantity"], "quantity")
            actual_amount = quantize_money(to_decimal(tx["actual_amount"], "actual_amount"))
            matched_tier: Optional[Dict[str, Any]] = None
            for tier in rule_payload.get("tiers", []):
                min_q = to_decimal(tier["min_qty"], "min_qty")
                max_q = to_decimal(tier["max_qty"], "max_qty") if tier.get("max_qty") is not None else None
                if qty >= min_q and (max_q is None or qty <= max_q):
                    matched_tier = tier
                    break
            if not matched_tier:
                raise ValueError(f"No pricing tier matched quantity {qty}")
            tier_rate = to_decimal(matched_tier["unit_price"], "tier_unit_price")
            expected = quantize_money(qty * tier_rate)
            diff = quantize_money(actual_amount - expected)
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=expected,
                actual_amount=actual_amount,
                difference=diff,
                is_discrepancy=diff > Decimal("0.00"),
                calculation_steps=[
                    f"Quantity {qty} matched tier [{matched_tier['min_qty']}, {matched_tier.get('max_qty', 'inf')}] at rate {tier_rate} {currency}",
                    f"Expected = {qty} * {tier_rate} = {expected} {currency}",
                    f"Actual = {actual_amount} {currency}",
                    f"Variance = {diff} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "VOLUME_REBATE":
            threshold = to_decimal(rule_payload["threshold_amount"], "threshold_amount")
            rebate_pct = to_decimal(rule_payload["rebate_pct"], "rebate_pct")
            cumulative_spend = quantize_money(to_decimal(tx["cumulative_spend"], "cumulative_spend"))
            claimed_rebate = quantize_money(to_decimal(tx.get("claimed_rebate", "0.00"), "claimed_rebate"))
            earned_rebate = (
                quantize_money(cumulative_spend * (rebate_pct / Decimal("100")))
                if cumulative_spend >= threshold
                else Decimal("0.00")
            )
            unclaimed = quantize_money(earned_rebate - claimed_rebate)
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=quantize_money(cumulative_spend - earned_rebate),
                actual_amount=quantize_money(cumulative_spend - claimed_rebate),
                difference=unclaimed,
                is_discrepancy=unclaimed > Decimal("0.00"),
                calculation_steps=[
                    f"Cumulative spend = {cumulative_spend} {currency} vs threshold {threshold} {currency}",
                    f"Earned rebate ({rebate_pct}%) = {earned_rebate} {currency}",
                    f"Already claimed rebate = {claimed_rebate} {currency}",
                    f"Unclaimed rebate recovery = {unclaimed} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "PRICE_ESCALATION_CAP":
            prior_rate = to_decimal(rule_payload["prior_unit_price"], "prior_unit_price")
            cap_pct = to_decimal(rule_payload["max_escalation_pct"], "max_escalation_pct")
            qty = to_decimal(tx.get("quantity", "1"), "quantity")
            actual_rate = to_decimal(tx["unit_price"], "unit_price")
            max_allowed_rate = prior_rate * (Decimal("1") + cap_pct / Decimal("100"))
            expected = quantize_money(max_allowed_rate * qty)
            actual = quantize_money(actual_rate * qty)
            diff = quantize_money(actual - expected)
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=expected,
                actual_amount=actual,
                difference=diff,
                is_discrepancy=diff > Decimal("0.00"),
                calculation_steps=[
                    f"Prior rate = {prior_rate} {currency}, CPI cap = {cap_pct}% -> max allowed rate = {max_allowed_rate} {currency}",
                    f"Expected = {expected} {currency}, Actual = {actual} {currency}, Overcharge = {diff} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "SLA_CREDIT":
            min_uptime = to_decimal(rule_payload["min_uptime_pct"], "min_uptime_pct")
            credit_pct = to_decimal(rule_payload["credit_pct"], "credit_pct")
            observed_uptime = to_decimal(tx["observed_uptime_pct"], "observed_uptime_pct")
            monthly_fee = quantize_money(to_decimal(tx["monthly_fee"], "monthly_fee"))
            credited = quantize_money(to_decimal(tx.get("credited_amount", "0.00"), "credited_amount"))
            owed_credit = quantize_money(monthly_fee * (credit_pct / Decimal("100"))) if observed_uptime < min_uptime else Decimal("0.00")
            unclaimed = quantize_money(owed_credit - credited)
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=quantize_money(monthly_fee - owed_credit),
                actual_amount=quantize_money(monthly_fee - credited),
                difference=unclaimed,
                is_discrepancy=unclaimed > Decimal("0.00"),
                calculation_steps=[
                    f"Observed uptime {observed_uptime}% vs SLA {min_uptime}%",
                    f"SLA credit owed ({credit_pct}% of {monthly_fee}) = {owed_credit} {currency}, Credited = {credited} {currency}",
                    f"Recoverable SLA credit = {unclaimed} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "SUBSCRIPTION_ENTITLEMENT":
            entitled_seats = int(rule_payload["entitled_seats"])
            seat_price = to_decimal(rule_payload["seat_unit_price"], "seat_unit_price")
            billed_seats = int(tx["billed_seats"])
            expected = quantize_money(Decimal(entitled_seats) * seat_price)
            actual = quantize_money(Decimal(billed_seats) * seat_price)
            diff = quantize_money(actual - expected)
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=expected,
                actual_amount=actual,
                difference=diff,
                is_discrepancy=diff > Decimal("0.00"),
                calculation_steps=[
                    f"Entitled seats = {entitled_seats}, Billed seats = {billed_seats}, Seat rate = {seat_price} {currency}",
                    f"Expected = {expected} {currency}, Actual = {actual} {currency}, Variance = {diff} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "MINIMUM_COMMITMENT":
            min_commit = quantize_money(to_decimal(rule_payload["minimum_commitment"], "minimum_commitment"))
            actual_spend = quantize_money(to_decimal(tx["actual_spend"], "actual_spend"))
            shortfall = quantize_money(min_commit - actual_spend)
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=min_commit,
                actual_amount=actual_spend,
                difference=shortfall if shortfall > Decimal("0.00") else Decimal("0.00"),
                is_discrepancy=shortfall > Decimal("0.00"),
                calculation_steps=[
                    f"Minimum commitment = {min_commit} {currency}, Actual spend = {actual_spend} {currency}",
                    f"Commitment shortfall = {shortfall if shortfall > Decimal('0.00') else Decimal('0.00')} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "RENEWAL_NOTICE":
            exp_date = date.fromisoformat(rule_payload["expiration_date"])
            notice_days = int(rule_payload["notice_days"])
            eval_date = date.fromisoformat(tx["evaluation_date"])
            days_left = (exp_date - eval_date).days
            at_risk = days_left <= notice_days
            annual_val = quantize_money(to_decimal(rule_payload.get("annual_value", "0.00"), "annual_value"))
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=Decimal("0.00"),
                actual_amount=annual_val if at_risk else Decimal("0.00"),
                difference=annual_val if at_risk else Decimal("0.00"),
                is_discrepancy=at_risk,
                calculation_steps=[
                    f"Expiration = {exp_date}, Evaluation = {eval_date}, Days remaining = {days_left}, Notice window = {notice_days} days",
                    f"Auto-renewal lock-in risk = {at_risk} (annual exposure {annual_val} {currency})",
                ],
                evidence_references=evidence_refs,
            )

        if rule_type == "DUPLICATE_BILLING":
            actual_amount = quantize_money(to_decimal(tx["actual_amount"], "actual_amount"))
            is_dup = bool(tx.get("is_duplicate", False))
            return RuleEvaluationResult(
                contract_id=contract_id,
                contract_version=contract_version,
                rule_id=rule_id,
                rule_version=rule_version,
                rule_type=rule_type,
                invoice_ref=invoice_ref,
                currency=currency,
                expected_amount=Decimal("0.00") if is_dup else actual_amount,
                actual_amount=actual_amount,
                difference=actual_amount if is_dup else Decimal("0.00"),
                is_discrepancy=is_dup,
                calculation_steps=[
                    f"Duplicate invoice/line fingerprint detected = {is_dup}",
                    f"Duplicate exposure = {actual_amount if is_dup else Decimal('0.00')} {currency}",
                ],
                evidence_references=evidence_refs,
            )

        # PAYMENT_TERM_DISCREPANCY
        contracted_days = int(rule_payload["net_days"])
        invoiced_days = int(tx["invoiced_net_days"])
        amount = quantize_money(to_decimal(tx["actual_amount"], "actual_amount"))
        shortened = invoiced_days < contracted_days
        return RuleEvaluationResult(
            contract_id=contract_id,
            contract_version=contract_version,
            rule_id=rule_id,
            rule_version=rule_version,
            rule_type=rule_type,
            invoice_ref=invoice_ref,
            currency=currency,
            expected_amount=Decimal(contracted_days),
            actual_amount=Decimal(invoiced_days),
            difference=amount if shortened else Decimal("0.00"),
            is_discrepancy=shortened,
            calculation_steps=[
                f"Contracted Net {contracted_days} vs Invoiced Net {invoiced_days} on {amount} {currency}",
            ],
            evidence_references=evidence_refs,
            assumptions=["Working capital impact flagged; dollar variance equals accelerated invoice principal."],
        )
