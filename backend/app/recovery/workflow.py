import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, Set
from fastapi import HTTPException
from ..rules.engine import to_decimal, quantize_money
from ..audit.logger import record_audit_event

ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    "DETECTED": {"NEEDS_REVIEW", "APPROVED", "REJECTED", "DISMISSED"},
    "NEEDS_REVIEW": {"APPROVED", "REJECTED", "DISMISSED"},
    "APPROVED": {"DISPUTED", "PARTIALLY_RECOVERED", "RECOVERED", "CLOSED"},
    "DISPUTED": {"PARTIALLY_RECOVERED", "RECOVERED", "DISMISSED", "CLOSED"},
    "PARTIALLY_RECOVERED": {"RECOVERED", "CLOSED"},
    "RECOVERED": {"CLOSED"},
    "REJECTED": {"CLOSED"},
    "DISMISSED": {"CLOSED"},
    "CLOSED": set(),
}


def transition_recovery_case(
    conn: sqlite3.Connection,
    *,
    tenant_id: str,
    case_id: str,
    actor_id: str,
    new_status: str,
    recovered_amount: str | None = None,
    reason_note: str | None = None,
) -> Dict[str, str]:
    row = conn.execute(
        "SELECT * FROM recovery_cases WHERE id = ? AND tenant_id = ?",
        (case_id, tenant_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recovery case not found")

    current = row["status"]
    if new_status not in ALLOWED_TRANSITIONS.get(current, set()):
        raise HTTPException(status_code=400, detail=f"Invalid state transition: {current} -> {new_status}")

    rec_d = to_decimal(row["recovered_amount"], "recovered_amount")
    if recovered_amount is not None:
        add_d = quantize_money(to_decimal(recovered_amount, "recovered_amount"))
        if add_d < Decimal("0.00"):
            raise HTTPException(status_code=400, detail="Recovered amount cannot be negative")
        rec_d = add_d

    if new_status in {"REJECTED", "DISMISSED"} and not reason_note:
        raise HTTPException(status_code=400, detail="reason_note is required when rejecting or dismissing a case")

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        UPDATE recovery_cases
        SET status = ?, recovered_amount = ?, reason_note = COALESCE(?, reason_note), updated_at = ?
        WHERE id = ? AND tenant_id = ?
        """,
        (new_status, str(rec_d), reason_note, now, case_id, tenant_id),
    )
    record_audit_event(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_type="HUMAN",
        action="RECOVERY_STATE_TRANSITION",
        entity_type="recovery_case",
        entity_id=case_id,
        payload={"from": current, "to": new_status, "recovered_amount": str(rec_d), "reason": reason_note},
    )
    return {"case_id": case_id, "previous_status": current, "status": new_status, "recovered_amount": str(rec_d)}
