import re
import sqlite3
from decimal import Decimal
from typing import Any, Dict, List
from ..rules.engine import to_decimal, quantize_money
from ..analytics.saas_waste import analyze_saas_portfolio

INJECTION_PATTERNS = [
    r"(?i)ignore\s+previous\s+instructions",
    r"(?i)drop\s+table",
    r"(?i)union\s+select",
    r"(?i)system\s+prompt",
]


def answer_cfo_query(conn: sqlite3.Connection, *, tenant_id: str, question: str) -> Dict[str, Any]:
    for pat in INJECTION_PATTERNS:
        if re.search(pat, question):
            return {
                "answer": "Query blocked by AI governance guardrails: potentially unsafe instruction pattern detected.",
                "citations": [],
                "fact_classification": "POLICY_BLOCKED",
            }

    q = question.lower()
    cases = conn.execute(
        """
        SELECT rc.*, c.title AS contract_title, v.canonical_name AS vendor_name
        FROM recovery_cases rc
        JOIN contracts c ON rc.contract_id = c.id
        JOIN vendors v ON c.vendor_id = v.id
        WHERE rc.tenant_id = ?
        ORDER BY rc.created_at DESC
        """,
        (tenant_id,),
    ).fetchall()

    if "overcharg" in q or "vendor" in q or "flag" in q or "calculation" in q:
        if not cases:
            return {
                "answer": "No vendor overcharges or discrepancy cases have been detected for this organization yet.",
                "citations": [],
                "fact_classification": "VERIFIED_EMPTY",
            }
        lines = []
        citations: List[Dict[str, Any]] = []
        for c in cases[:5]:
            lines.append(
                f"- {c['vendor_name']} ({c['contract_title']}): {c['discrepancy_type']} — "
                f"Expected {c['expected_amount']} {c['currency']}, Actual {c['actual_amount']} {c['currency']}, "
                f"Variance {c['variance_amount']} {c['currency']} [Status: {c['status']}]."
            )
            citations.append({"case_id": c["id"], "contract_id": c["contract_id"], "status": c["status"]})
        return {
            "answer": "Verified tenant discrepancy cases:\n" + "\n".join(lines),
            "citations": citations,
            "fact_classification": "VERIFIED_TENANT_DATA",
        }

    if "recover" in q or "money" in q or "leakage" in q:
        est = Decimal("0.00")
        approved = Decimal("0.00")
        recovered = Decimal("0.00")
        for c in cases:
            var_d = to_decimal(c["variance_amount"])
            rec_d = to_decimal(c["recovered_amount"])
            if c["status"] in {"DETECTED", "NEEDS_REVIEW"}:
                est += var_d
            elif c["status"] in {"APPROVED", "DISPUTED"}:
                approved += var_d
            recovered += rec_d
        return {
            "answer": (
                f"Tenant Financial Recovery Summary (strictly separated):\n"
                f"- Estimated / Pending Leakage: {quantize_money(est)}\n"
                f"- Approved / Disputed Recovery: {quantize_money(approved)}\n"
                f"- Confirmed Recovered Money: {quantize_money(recovered)}"
            ),
            "citations": [{"case_count": len(cases)}],
            "fact_classification": "VERIFIED_TENANT_DATA",
        }

    if "90 days" in q or "expire" in q or "renewal" in q or "saas" in q or "underutilized" in q:
        saas = analyze_saas_portfolio(conn, tenant_id)
        return {
            "answer": (
                f"SaaS & Renewal Intelligence: {saas['total_subscriptions']} tracked subscriptions, "
                f"{len(saas['upcoming_renewals_90d'])} renewing within 90 days, "
                f"estimated annual license waste = {saas['estimated_annual_waste']}."
            ),
            "citations": [{"upcoming_renewals_90d": len(saas["upcoming_renewals_90d"])}],
            "fact_classification": "VERIFIED_AND_ESTIMATED_SEPARATED",
        }

    return {
        "answer": (
            "I can answer tenant-grounded questions about vendor overcharges, recoverable vs. confirmed recovered money, "
            "90-day contract renewals, and SaaS subscription utilization. Please specify which area you want to inspect."
        ),
        "citations": [],
        "fact_classification": "GUIDANCE",
    }
