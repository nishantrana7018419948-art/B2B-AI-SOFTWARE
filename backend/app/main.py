import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
from fastapi import Depends, FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .config import settings
from .db import get_conn, init_db
from .auth.security import get_current_user, require_roles
from .tenants.service import create_organization_and_admin, authenticate_user
from .documents.parser import parse_uploaded_bytes
from .ai.adapter import LLMProviderAdapter
from .reconciliation.engine import ingest_and_reconcile_invoice, resolve_or_create_vendor
from .recovery.workflow import transition_recovery_case
from .evidence.generator import generate_evidence_csv, generate_evidence_pdf
from .analytics.saas_waste import analyze_saas_portfolio
from .analytics.digital_twin import simulate_financial_scenario
from .ai.copilot import answer_cfo_query
from .integrations.connectors import SUPPORTED_PROVIDERS, import_invoices_csv
from .rules.engine import to_decimal, quantize_money
from .audit.logger import record_audit_event, verify_audit_chain

app = FastAPI(title=settings.app_name, version=settings.app_version)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    init_db()


class RegisterOrgRequest(BaseModel):
    org_name: str = Field(min_length=2, max_length=120)
    base_currency: str = Field(default="USD", min_length=3, max_length=3)
    admin_email: str
    admin_name: str
    admin_password: str = Field(min_length=8)


class LoginRequest(BaseModel):
    email: str
    password: str
    tenant_id: Optional[str] = None


class ApproveClauseRequest(BaseModel):
    override_json: Optional[Dict[str, Any]] = None


class InvoiceLineIn(BaseModel):
    sku: str = "STANDARD_UNIT"
    description: str = ""
    quantity: str
    unit_price: str


class IngestInvoiceRequest(BaseModel):
    vendor_name: str
    contract_id: str
    invoice_number: str
    invoice_date: str
    currency: str = "USD"
    po_number: Optional[str] = None
    tax_amount: str = "0.00"
    discount_amount: str = "0.00"
    idempotency_key: Optional[str] = None
    lines: List[InvoiceLineIn]


class TransitionCaseRequest(BaseModel):
    new_status: str
    recovered_amount: Optional[str] = None
    reason_note: Optional[str] = None


class SaasSubscriptionIn(BaseModel):
    vendor_name: str
    product_name: str
    purchased_seats: int = Field(ge=0)
    active_seats: Optional[int] = Field(default=None, ge=0)
    annual_cost: str
    currency: str = "USD"
    renewal_date: str
    notice_days: int = Field(default=60, ge=0)
    usage_source: str = "UNKNOWN"


class DigitalTwinRequest(BaseModel):
    baseline_annual_spend: str
    currency: str = "USD"
    vendor_price_change_pct: str = "0"
    seat_reduction_pct: str = "0"
    volume_discount_pct: str = "0"
    fx_rate_multiplier: str = "1.0"


class CopilotQueryRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "ai_provider": settings.ai_provider}


@app.post("/api/v1/auth/register-org")
def register_org(req: RegisterOrgRequest) -> Dict[str, Any]:
    with get_conn() as conn:
        return create_organization_and_admin(
            conn,
            org_name=req.org_name,
            base_currency=req.base_currency,
            admin_email=req.admin_email,
            admin_name=req.admin_name,
            admin_password=req.admin_password,
        )


@app.post("/api/v1/auth/login")
def login(req: LoginRequest) -> Dict[str, Any]:
    with get_conn() as conn:
        return authenticate_user(conn, email=req.email, password=req.password, tenant_id=req.tenant_id)


@app.post("/api/v1/contracts/upload")
async def upload_contract(
    title: str = Form(...),
    vendor_name: str = Form(...),
    direction: str = Form("BUY_SIDE"),
    effective_date: str = Form(...),
    expiration_date: Optional[str] = Form(None),
    currency: str = Form("USD"),
    file: UploadFile = File(...),
    user: Dict[str, Any] = Depends(require_roles({"ADMIN", "FINANCE", "PROCUREMENT", "LEGAL"})),
) -> Dict[str, Any]:
    content = await file.read()
    try:
        parsed = parse_uploaded_bytes(file.filename or "contract.txt", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    adapter = LLMProviderAdapter()
    candidates = adapter.extract_clauses(parsed)

    now = datetime.now(timezone.utc).isoformat()
    contract_id = str(uuid.uuid4())
    version_id = str(uuid.uuid4())
    tenant_id = user["tenant_id"]

    with get_conn() as conn:
        vendor_id = resolve_or_create_vendor(conn, tenant_id, vendor_name)
        conn.execute(
            """
            INSERT INTO contracts (
                id, tenant_id, vendor_id, title, direction, current_version,
                effective_date, expiration_date, currency, status, created_at
            ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 'NEEDS_REVIEW', ?)
            """,
            (contract_id, tenant_id, vendor_id, title, direction, effective_date, expiration_date, currency.upper(), now),
        )
        conn.execute(
            """
            INSERT INTO contract_versions (
                id, tenant_id, contract_id, version_number, source_filename,
                file_type, sha256_hash, raw_text, created_at
            ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)
            """,
            (version_id, tenant_id, contract_id, parsed.filename, parsed.file_type, parsed.sha256_hash, parsed.full_text, now),
        )

        extracted_clauses = []
        for c in candidates:
            clause_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO contract_clauses (
                    id, tenant_id, contract_id, version_number, clause_type, raw_text,
                    extracted_json, page_number, bbox_json, confidence_score, review_status, created_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clause_id, tenant_id, contract_id, c.clause_type, c.raw_text,
                    json.dumps(c.extracted_json), c.page_number, json.dumps(c.bbox_json),
                    c.confidence_score, c.review_status, now,
                ),
            )
            extracted_clauses.append({
                "clause_id": clause_id,
                "clause_type": c.clause_type,
                "raw_text": c.raw_text,
                "extracted_json": c.extracted_json,
                "page_number": c.page_number,
                "confidence_score": c.confidence_score,
                "review_status": c.review_status,
                "provider_mode": c.provider_mode,
            })

        record_audit_event(
            conn,
            tenant_id=tenant_id,
            actor_id=user["sub"],
            actor_type="HUMAN",
            action="CONTRACT_UPLOADED",
            entity_type="contract",
            entity_id=contract_id,
            payload={"filename": parsed.filename, "sha256": parsed.sha256_hash, "clauses_extracted": len(extracted_clauses)},
        )

    return {
        "contract_id": contract_id,
        "sha256_hash": parsed.sha256_hash,
        "missing_text_warning": parsed.missing_text_warning,
        "extracted_clauses": extracted_clauses,
    }


@app.post("/api/v1/clauses/{clause_id}/approve")
def approve_clause_and_compile_rule(
    clause_id: str,
    req: ApproveClauseRequest,
    user: Dict[str, Any] = Depends(require_roles({"ADMIN", "FINANCE", "LEGAL", "PROCUREMENT"})),
) -> Dict[str, Any]:
    tenant_id = user["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        clause = conn.execute(
            "SELECT * FROM contract_clauses WHERE id = ? AND tenant_id = ?",
            (clause_id, tenant_id),
        ).fetchone()
        if not clause:
            raise HTTPException(status_code=404, detail="Clause not found")

        payload = req.override_json or json.loads(clause["extracted_json"])
        payload["evidence_references"] = [f"clause:{clause_id}", f"page:{clause['page_number']}"]

        conn.execute(
            "UPDATE contract_clauses SET review_status = 'APPROVED', verified_by = ?, extracted_json = ? WHERE id = ?",
            (user["sub"], json.dumps(payload), clause_id),
        )
        conn.execute(
            "UPDATE contracts SET status = 'ACTIVE' WHERE id = ? AND tenant_id = ?",
            (clause["contract_id"], tenant_id),
        )

        rule_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO compiled_rules (
                id, tenant_id, contract_id, contract_version, clause_id,
                rule_version, rule_type, rule_payload, is_active, approved_by, created_at
            ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, 1, ?, ?)
            """,
            (rule_id, tenant_id, clause["contract_id"], clause["version_number"], clause_id, clause["clause_type"], json.dumps(payload), user["sub"], now),
        )
        record_audit_event(
            conn,
            tenant_id=tenant_id,
            actor_id=user["sub"],
            actor_type="HUMAN",
            action="RULE_APPROVED_AND_COMPILED",
            entity_type="compiled_rule",
            entity_id=rule_id,
            payload={"clause_id": clause_id, "rule_type": clause["clause_type"]},
        )
    return {"clause_id": clause_id, "rule_id": rule_id, "rule_type": clause["clause_type"], "status": "ACTIVE"}


@app.post("/api/v1/invoices/reconcile")
def reconcile_invoice(
    req: IngestInvoiceRequest,
    user: Dict[str, Any] = Depends(require_roles({"ADMIN", "FINANCE", "PROCUREMENT"})),
) -> Dict[str, Any]:
    with get_conn() as conn:
        try:
            return ingest_and_reconcile_invoice(
                conn,
                tenant_id=user["tenant_id"],
                actor_id=user["sub"],
                vendor_name=req.vendor_name,
                contract_id=req.contract_id,
                invoice_number=req.invoice_number,
                invoice_date=req.invoice_date,
                currency=req.currency,
                lines=[ln.model_dump() for ln in req.lines],
                po_number=req.po_number,
                tax_amount=req.tax_amount,
                discount_amount=req.discount_amount,
                idempotency_key=req.idempotency_key,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/integrations/csv-import")
async def csv_import(
    contract_id: str = Form(...),
    file: UploadFile = File(...),
    user: Dict[str, Any] = Depends(require_roles({"ADMIN", "FINANCE", "PROCUREMENT"})),
) -> Dict[str, Any]:
    content = await file.read()
    with get_conn() as conn:
        return import_invoices_csv(
            conn,
            tenant_id=user["tenant_id"],
            actor_id=user["sub"],
            contract_id=contract_id,
            csv_bytes=content,
        )


@app.get("/api/v1/integrations")
def list_integrations(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT provider, status, last_sync_at, error_message FROM integration_configs WHERE tenant_id = ?",
            (user["tenant_id"],),
        ).fetchall()
    return {"supported_providers": SUPPORTED_PROVIDERS, "configured": [dict(r) for r in rows]}


@app.get("/api/v1/recovery-cases")
def list_recovery_cases(user: Dict[str, Any] = Depends(get_current_user)) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM recovery_cases WHERE tenant_id = ? ORDER BY created_at DESC",
            (user["tenant_id"],),
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/v1/recovery-cases/{case_id}/transition")
def transition_case(
    case_id: str,
    req: TransitionCaseRequest,
    user: Dict[str, Any] = Depends(require_roles({"ADMIN", "FINANCE"})),
) -> Dict[str, str]:
    with get_conn() as conn:
        return transition_recovery_case(
            conn,
            tenant_id=user["tenant_id"],
            case_id=case_id,
            actor_id=user["sub"],
            new_status=req.new_status,
            recovered_amount=req.recovered_amount,
            reason_note=req.reason_note,
        )


@app.get("/api/v1/recovery-cases/{case_id}/evidence.pdf")
def download_evidence_pdf(case_id: str, user: Dict[str, Any] = Depends(get_current_user)) -> Response:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM recovery_cases WHERE id = ? AND tenant_id = ?",
            (case_id, user["tenant_id"]),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recovery case not found")
    pdf_bytes = generate_evidence_pdf(dict(row))
    return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename=evidence_{case_id}.pdf"})


@app.get("/api/v1/recovery-cases/{case_id}/evidence.csv")
def download_evidence_csv(case_id: str, user: Dict[str, Any] = Depends(get_current_user)) -> Response:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM recovery_cases WHERE id = ? AND tenant_id = ?",
            (case_id, user["tenant_id"]),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recovery case not found")
    csv_text = generate_evidence_csv(dict(row))
    return Response(content=csv_text, media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=evidence_{case_id}.csv"})


@app.get("/api/v1/dashboard/summary")
def dashboard_summary(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    tid = user["tenant_id"]
    with get_conn() as conn:
        inv_rows = conn.execute("SELECT total_amount FROM invoices WHERE tenant_id = ?", (tid,)).fetchall()
        monitored = sum((to_decimal(r["total_amount"]) for r in inv_rows), Decimal("0.00"))
        active_contracts = conn.execute(
            "SELECT COUNT(*) AS cnt FROM contracts WHERE tenant_id = ? AND status = 'ACTIVE'", (tid,)
        ).fetchone()["cnt"]
        cases = conn.execute("SELECT * FROM recovery_cases WHERE tenant_id = ?", (tid,)).fetchall()

        potential = Decimal("0.00")
        verified_approved = Decimal("0.00")
        disputed = Decimal("0.00")
        confirmed_recovered = Decimal("0.00")
        pending_approvals = 0

        for c in cases:
            var_d = to_decimal(c["variance_amount"])
            rec_d = to_decimal(c["recovered_amount"])
            st = c["status"]
            if st in {"DETECTED", "NEEDS_REVIEW"}:
                potential += var_d
                pending_approvals += 1
            elif st == "APPROVED":
                verified_approved += var_d
            elif st == "DISPUTED":
                disputed += var_d
            confirmed_recovered += rec_d

    return {
        "total_monitored_spend": str(quantize_money(monitored)),
        "potential_financial_leakage": str(quantize_money(potential)),
        "verified_approved_recovery": str(quantize_money(verified_approved)),
        "disputed_recovery": str(quantize_money(disputed)),
        "confirmed_recovered_money": str(quantize_money(confirmed_recovered)),
        "active_contracts": active_contracts,
        "pending_approvals": pending_approvals,
    }


@app.post("/api/v1/saas/subscriptions")
def add_saas_subscription(
    req: SaasSubscriptionIn,
    user: Dict[str, Any] = Depends(require_roles({"ADMIN", "FINANCE", "PROCUREMENT"})),
) -> Dict[str, str]:
    sub_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO saas_subscriptions (
                id, tenant_id, vendor_name, product_name, purchased_seats, active_seats,
                annual_cost, currency, renewal_date, notice_days, usage_source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sub_id, user["tenant_id"], req.vendor_name, req.product_name, req.purchased_seats,
                req.active_seats, req.annual_cost, req.currency.upper(), req.renewal_date,
                req.notice_days, req.usage_source, now,
            ),
        )
    return {"subscription_id": sub_id, "status": "CREATED"}


@app.get("/api/v1/saas/portfolio")
def get_saas_portfolio(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    with get_conn() as conn:
        return analyze_saas_portfolio(conn, user["tenant_id"])


@app.post("/api/v1/simulation/digital-twin")
def run_digital_twin(req: DigitalTwinRequest, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return simulate_financial_scenario(**req.model_dump())


@app.post("/api/v1/copilot/query")
def copilot_query(req: CopilotQueryRequest, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    with get_conn() as conn:
        return answer_cfo_query(conn, tenant_id=user["tenant_id"], question=req.question)


@app.get("/api/v1/audit/verify")
def verify_audit(user: Dict[str, Any] = Depends(require_roles({"ADMIN", "AUDITOR"}))) -> Dict[str, Any]:
    with get_conn() as conn:
        ok = verify_audit_chain(conn, user["tenant_id"])
        cnt = conn.execute("SELECT COUNT(*) AS cnt FROM audit_vault WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()["cnt"]
    return {"tenant_id": user["tenant_id"], "chain_valid": ok, "total_entries": cnt}
