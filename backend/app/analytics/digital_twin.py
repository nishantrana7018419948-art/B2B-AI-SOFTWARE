from decimal import Decimal
from typing import Any, Dict
from ..rules.engine import to_decimal, quantize_money


def simulate_financial_scenario(
    *,
    baseline_annual_spend: str,
    currency: str = "USD",
    vendor_price_change_pct: str = "0",
    seat_reduction_pct: str = "0",
    volume_discount_pct: str = "0",
    fx_rate_multiplier: str = "1.0",
) -> Dict[str, Any]:
    base = quantize_money(to_decimal(baseline_annual_spend, "baseline_annual_spend"))
    price_pct = to_decimal(vendor_price_change_pct, "vendor_price_change_pct") / Decimal("100")
    seat_pct = to_decimal(seat_reduction_pct, "seat_reduction_pct") / Decimal("100")
    disc_pct = to_decimal(volume_discount_pct, "volume_discount_pct") / Decimal("100")
    fx_mult = to_decimal(fx_rate_multiplier, "fx_rate_multiplier")

    if seat_pct < 0 or seat_pct > 1 or disc_pct < 0 or disc_pct > 1 or fx_mult <= 0:
        raise ValueError("Invalid simulation parameters")

    after_price = base * (Decimal("1") + price_pct)
    after_seats = after_price * (Decimal("1") - seat_pct)
    after_discount = after_seats * (Decimal("1") - disc_pct)
    projected = quantize_money(after_discount * fx_mult)
    net_delta = quantize_money(projected - base)

    return {
        "currency": currency.upper(),
        "baseline_annual_spend": str(base),
        "projected_annual_spend": str(projected),
        "net_annual_impact": str(net_delta),
        "is_hypothetical": True,
        "disclaimer": "Hypothetical Digital Twin simulation based on user-supplied assumptions; not guaranteed savings.",
        "assumptions": {
            "vendor_price_change_pct": vendor_price_change_pct,
            "seat_reduction_pct": seat_reduction_pct,
            "volume_discount_pct": volume_discount_pct,
            "fx_rate_multiplier": fx_rate_multiplier,
        },
        "calculation_steps": [
            f"1. Baseline Spend = {base} {currency}",
            f"2. After Vendor Price Change ({vendor_price_change_pct}%) = {quantize_money(after_price)}",
            f"3. After Seat Reduction ({seat_reduction_pct}%) = {quantize_money(after_seats)}",
            f"4. After Volume Discount ({volume_discount_pct}%) = {quantize_money(after_discount)}",
            f"5. After FX Multiplier ({fx_rate_multiplier}x) = {projected} {currency}",
            f"6. Net Annual Delta = {net_delta} {currency}",
        ],
    }
