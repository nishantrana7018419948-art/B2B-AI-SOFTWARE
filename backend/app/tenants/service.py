import re
import uuid
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict
from fastapi import HTTPException
from ..auth.security import hash_password, verify_password, create_access_token
from ..audit.logger import record_audit_event


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or f"org-{uuid.uuid4().hex[:8]}"


def create_organization_and_admin(
    conn: sqlite3.Connection,
    *,
    org_name: str,
    base_currency: str,
    admin_email: str,
    admin_name: str,
    admin_password: str,
) -> Dict[str, Any]:
    org_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    slug = f"{_slugify(org_name)}-{uuid.uuid4().hex[:4]}"

    conn.execute(
        "INSERT INTO organizations (id, name, slug, base_currency, created_at) VALUES (?, ?, ?, ?, ?)",
        (org_id, org_name, slug, base_currency.upper(), now),
    )
    conn.execute(
        """
        INSERT INTO users (id, tenant_id, email, full_name, password_hash, role, created_at)
        VALUES (?, ?, ?, ?, ?, 'ADMIN', ?)
        """,
        (user_id, org_id, admin_email.lower(), admin_name, hash_password(admin_password), now),
    )
    record_audit_event(
        conn,
        tenant_id=org_id,
        actor_id=user_id,
        actor_type="HUMAN",
        action="ORGANIZATION_CREATED",
        entity_type="organization",
        entity_id=org_id,
        payload={"org_name": org_name, "base_currency": base_currency.upper(), "admin_email": admin_email.lower()},
    )
    token = create_access_token({"sub": user_id, "tenant_id": org_id, "role": "ADMIN", "email": admin_email.lower()})
    return {
        "organization_id": org_id,
        "slug": slug,
        "user_id": user_id,
        "role": "ADMIN",
        "access_token": token,
    }


def authenticate_user(conn: sqlite3.Connection, *, email: str, password: str, tenant_id: str | None = None) -> Dict[str, Any]:
    if tenant_id:
        row = conn.execute(
            "SELECT * FROM users WHERE tenant_id = ? AND email = ? AND is_active = 1",
            (tenant_id, email.lower()),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ? AND is_active = 1 LIMIT 1",
            (email.lower(),),
        ).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_access_token(
        {"sub": row["id"], "tenant_id": row["tenant_id"], "role": row["role"], "email": row["email"]}
    )
    return {
        "user_id": row["id"],
        "tenant_id": row["tenant_id"],
        "role": row["role"],
        "access_token": token,
    }
