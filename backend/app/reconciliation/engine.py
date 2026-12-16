import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List
from ..rules.engine import DeterministicRulesEngine, to_decimal, quantize_money
from ..audit.logger import record_audit_event


def normalize_vendor_name(name: str) -> str:
    cleaned = re.sub(r"\b(inc|llc|ltd|corp|co|pvt|limited|gmbh|llp)\b", "", name.lower())
    return re.sub(r"[^a-z0-9]+", "", cleaned)


def resolve_or_create_vendor(conn: sqlite3.Connection, tenant_id: str, vendor_name: str) -> str:
    norm = normalize_vendor_name(vendor_name)
    row = conn.execute(
        "SELECT id FROM vendors WHERE tenant_id = ? AND normalized_key = ?",
        (tenant_id, norm),
    ).fetchone()
    if row:
        return row["id"]
    alias_row = conn.execute(
        "SELECT vendor_id FROM vendor_aliases WHERE tenant_id = ? AND alias_key = ?",
        (tenant_id, norm),
    ).fetchone()
    if alias_row:
        return alias_row["vendor_id"]
    vendor_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO vendors (id, tenant_id, canonical_name, normalized_key, created_at) VALUES (?, ?, ?, ?, ?)",
        (vendor_id, tenant_id, vendor_name.strip(), norm, now),
    )
    return vendor_id


def ingest_and_reconcile_invoice(
    conn: sqlite3.Connection,
    *,
    tenant_id: str,
    actor_id: str,
    vendor_name: str,
    contract_id: str,
    invoice_number: str,
    invoice_date: str,
    currency: str,
    lines: List[Dict[str, Any]],
    po_number: str | None = None,
    tax_amount: str = "0.00",
    discount_amount: str = "0.00",
    idempotency_key: str | None = None,
) -> Dict[str, Any]:
    idem_key = idempotency_key or f"{vendor_name}:{invoice_number}:{invoice_date}"
    existing = conn.execute(
        "SELECT id, status FROM invoices WHERE tenant_id = ? AND idempotency_key = ?",
        (tenant_id, idem_key),
    ).fetchone()
    if existing:
        return {"invoice_id": existing["id"], "idempotent_replay": True, "status": existing["status"], "cases_created": []}

    contract = conn.execute(
        "SELECT * FROM contracts WHERE id = ? AND tenant_id = ?",
        (contract_id, tenant_id),
    ).fetchone()
    if not contract:
        raise ValueError("Contract not found for tenant")

    vendor_id = resolve_or_create_vendor(conn, tenant_id, vendor_name)
    now = datetime.now(timezone.utc).isoformat()
    invoice_id = str(uuid.uuid4())

    subtotal = Decimal("0.00")
    for ln in lines:
        qty = to_decimal(ln["quantity"], "quantity")
        unit_p = to_decimal(ln["unit_price"], "unit_price")
        line_amt = quantize_money(qty * unit_p)
        subtotal += line_amt

    tax_d = quantize_money(to_decimal(tax_amount, "tax_amount"))
    disc_d = quantize_money(to_decimal(discount_amount, "discount_amount"))
    total_d = quantize_money(subtotal + tax_d - disc_d)

    # Duplicate invoice number check (excluding idempotency replay)
    dup_inv = conn.execute(
        "SELECT id FROM invoices WHERE tenant_id = ? AND vendor_id = ? AND invoice_number = ?",
        (tenant_id, vendor_id, invoice_number),
    ).fetchone()

    conn.execute(
        """
        INSERT INTO invoices (
            id, tenant_id, vendor_id, contract_id, po_number, invoice_number,
            invoice_date, currency, subtotal_amount, tax_amount, discount_amount,
            total_amount, idempotency_key, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'RECONCILED', ?)
        """,
        (
            invoice_id, tenant_id, vendor_id, contract_id, po_number, invoice_number,
            invoice_date, currency.upper(), str(subtotal), str(tax_d), str(disc_d),
            str(total_d), idem_key, now,
        ),
    )

    rules = conn.execute(
        "SELECT * FROM compiled_rules WHERE tenant_id = ? AND contract_id = ? AND is_active = 1",
        (tenant_id, contract_id),
    ).fetchall()

    engine = DeterministicRulesEngine()
    cases_created: List[Dict[str, Any]] = []

    # Check out-of-contract-dates billing
    if invoice_date < contract["effective_date"] or (contract["expiration_date"] and invoice_date > contract["expiration_date"]):
        case_id = str(uuid.uuid4())
        pkt = {
            "contract_id": contract_id,
            "contract_title": contract["title"],
            "effective_date": contract["effective_date"],
            "expiration_date": contract["expiration_date"],
            "invoice_number": invoice_number,
            "invoice_date": invoice_date,
            "discrepancy": "Billing outside contractual effective dates",
        }
        conn.execute(
            """
            INSERT INTO recovery_cases (
                id, tenant_id, contract_id, invoice_id, rule_id, discrepancy_type,
                currency, expected_amount, actual_amount, variance_amount, status,
                evidence_packet, created_at, updated_at
            ) VALUES (?, ?, ?, ?, NULL, 'OUT_OF_TERM_BILLING', ?, '0.00', ?, ?, 'NEEDS_REVIEW', ?, ?, ?)
            """,
            (case_id, tenant_id, contract_id, invoice_id, currency.upper(), str(total_d), str(total_d), json.dumps(pkt), now, now),
        )
        cases_created.append({"case_id": case_id, "discrepancy_type": "OUT_OF_TERM_BILLING", "variance_amount": str(total_d)})

    # Duplicate invoice detection
    if dup_inv:
        case_id = str(uuid.uuid4())
        pkt = {
            "contract_id": contract_id,
            "invoice_number": invoice_number,
            "duplicate_of_invoice_id": dup_inv["id"],
            "actual_amount": str(total_d),
            "discrepancy": "Duplicate invoice number for same vendor",
        }
        conn.execute(
            """
            INSERT INTO recovery_cases (
                id, tenant_id, contract_id, invoice_id, rule_id, discrepancy_type,
                currency, expected_amount, actual_amount, variance_amount, status,
                evidence_packet, created_at, updated_at
            ) VALUES (?, ?, ?, ?, NULL, 'DUPLICATE_BILLING', ?, '0.00', ?, ?, 'DETECTED', ?, ?, ?)
            """,
            (case_id, tenant_id, contract_id, invoice_id, currency.upper(), str(total_d), str(total_d), json.dumps(pkt), now, now),
        )
        cases_created.append({"case_id": case_id, "discrepancy_type": "DUPLICATE_BILLING", "variance_amount": str(total_d)})

    for idx, ln in enumerate(lines, start=1):
        line_id = str(uuid.uuid4())
        qty = to_decimal(ln["quantity"], "quantity")
        unit_p = to_decimal(ln["unit_price"], "unit_price")
        line_amt = quantize_money(qty * unit_p)
        conn.execute(
            """
            INSERT INTO invoice_lines (
                id, tenant_id, invoice_id, line_number, sku_or_service,
                description, quantity, unit_price, line_amount
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (line_id, tenant_id, invoice_id, idx, ln.get("sku", "STANDARD_UNIT"), ln.get("description", ""), str(qty), str(unit_p), str(line_amt)),
        )

        for rule in rules:
            payload = json.loads(rule["rule_payload"])
            rtype = rule["rule_type"]
            if rtype in {"UNIT_RATE_LIMIT", "PRICE_ESCALATION_CAP", "TIERED_DISCOUNT", "FIXED_PRICE"}:
                tx_data = {
                    "invoice_ref": invoice_number,
                    "line_ref": f"{invoice_number}:line-{idx}",
                    "currency": currency.upper(),
                    "quantity": str(qty),
                    "unit_price": str(unit_p),
                    "actual_amount": str(line_amt),
                }
                res = engine.evaluate(
                    contract_id=contract_id,
                    contract_version=contract["current_version"],
                    rule_id=rule["id"],
                    rule_version=rule["rule_version"],
                    rule_type=rtype,
                    rule_payload=payload,
                    tx=tx_data,
                )
                if res.is_discrepancy:
                    case_id = str(uuid.uuid4())
                    clause_row = conn.execute(
                        "SELECT raw_text, page_number FROM contract_clauses WHERE id = ?",
                        (rule["clause_id"],),
                    ).fetchone() if rule["clause_id"] else None
                    ver_row = conn.execute(
                        "SELECT sha256_hash, source_filename FROM contract_versions WHERE contract_id = ? AND version_number = ?",
                        (contract_id, contract["current_version"]),
                    ).fetchone()
                    packet = {
                        "document_reference": ver_row["source_filename"] if ver_row else contract["title"],
                        "document_sha256": ver_row["sha256_hash"] if ver_row else "N/A",
                        "contract_clause": clause_row["raw_text"] if clause_row else "Compiled Rule",
                        "clause_page": clause_row["page_number"] if clause_row else 1,
                        "invoice_number": invoice_number,
                        "invoice_line": {"line_number": idx, "sku": ln.get("sku", "STANDARD_UNIT"), "quantity": str(qty), "unit_price": str(unit_p)},
                        "evaluation": res.to_dict(),
                    }
                    conn.execute(
                        """
                        INSERT INTO recovery_cases (
                            id, tenant_id, contract_id, invoice_id, rule_id, discrepancy_type,
                            currency, expected_amount, actual_amount, variance_amount, status,
                            evidence_packet, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'DETECTED', ?, ?, ?)
                        """,
                        (
                            case_id, tenant_id, contract_id, invoice_id, rule["id"], rtype,
                            res.currency, str(res.expected_amount), str(res.actual_amount),
                            str(res.difference), json.dumps(packet), now, now,
                        ),
                    )
                    cases_created.append({
                        "case_id": case_id,
                        "discrepancy_type": rtype,
                        "expected_amount": str(res.expected_amount),
                        "actual_amount": str(res.actual_amount),
                        "variance_amount": str(res.difference),
                        "currency": res.currency,
                    })

    record_audit_event(
        conn,
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_type="SYSTEM_RULE",
        action="INVOICE_RECONCILED",
        entity_type="invoice",
        entity_id=invoice_id,
        payload={"invoice_number": invoice_number, "cases_detected": len(cases_created)},
    )
    return {
        "invoice_id": invoice_id,
        "idempotent_replay": False,
        "status": "RECONCILED",
        "subtotal": str(subtotal),
        "total": str(total_d),
        "cases_created": cases_created,
    }
