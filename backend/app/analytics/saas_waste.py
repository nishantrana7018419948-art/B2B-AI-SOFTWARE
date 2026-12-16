import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List
from ..rules.engine import to_decimal, quantize_money


def analyze_saas_portfolio(conn: sqlite3.Connection, tenant_id: str, as_of: date | None = None) -> Dict[str, Any]:
    ref_date = as_of or date.today()
    rows = conn.execute(
        "SELECT * FROM saas_subscriptions WHERE tenant_id = ? ORDER BY renewal_date ASC",
        (tenant_id,),
    ).fetchall()

    items: List[Dict[str, Any]] = []
    product_counts: Dict[str, int] = {}
    for r in rows:
        key = r["product_name"].strip().lower()
        product_counts[key] = product_counts.get(key, 0) + 1

    total_annual = Decimal("0.00")
    estimated_waste = Decimal("0.00")
    upcoming_renewals_90d: List[Dict[str, Any]] = []

    for r in rows:
        purchased = int(r["purchased_seats"])
        active = r["active_seats"]
        annual_cost = quantize_money(to_decimal(r["annual_cost"], "annual_cost"))
        total_annual += annual_cost
        ren_date = date.fromisoformat(r["renewal_date"])
        notice_deadline = ren_date - timedelta(days=int(r["notice_days"]))
        days_to_renewal = (ren_date - ref_date).days

        if active is None:
            utilization_status = "UNKNOWN"
            idle_seats = None
            waste_est = Decimal("0.00")
            explanation = "Usage telemetry missing (treated as UNKNOWN, not classified as inactive)."
        else:
            active_i = int(active)
            idle_seats = max(0, purchased - active_i)
            if purchased > 0 and idle_seats > 0:
                waste_est = quantize_money(annual_cost * (Decimal(idle_seats) / Decimal(purchased)))
                estimated_waste += waste_est
                utilization_status = "UNDERUTILIZED"
                explanation = f"{idle_seats} of {purchased} seats inactive ({r['usage_source']})."
            else:
                waste_est = Decimal("0.00")
                utilization_status = "HEALTHY"
                explanation = f"All {purchased} seats active."

        is_duplicate = product_counts.get(r["product_name"].strip().lower(), 0) > 1
        item = {
            "id": r["id"],
            "vendor_name": r["vendor_name"],
            "product_name": r["product_name"],
            "purchased_seats": purchased,
            "active_seats": active,
            "utilization_status": utilization_status,
            "estimated_annual_waste": str(waste_est),
            "annual_cost": str(annual_cost),
            "currency": r["currency"],
            "renewal_date": r["renewal_date"],
            "notice_deadline": notice_deadline.isoformat(),
            "days_to_renewal": days_to_renewal,
            "is_duplicate_product": is_duplicate,
            "explanation": explanation,
        }
        items.append(item)
        if 0 <= days_to_renewal <= 90:
            upcoming_renewals_90d.append(item)

    return {
        "as_of_date": ref_date.isoformat(),
        "total_subscriptions": len(items),
        "total_annual_spend": str(quantize_money(total_annual)),
        "estimated_annual_waste": str(quantize_money(estimated_waste)),
        "upcoming_renewals_90d": upcoming_renewals_90d,
        "subscriptions": items,
    }
