import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict


def record_audit_event(
    conn: sqlite3.Connection,
    *,
    tenant_id: str,
    actor_id: str,
    actor_type: str,
    action: str,
    entity_type: str,
    entity_id: str,
    payload: Dict[str, Any],
) -> str:
    row = conn.execute(
        "SELECT entry_hash FROM audit_vault WHERE tenant_id = ? ORDER BY id DESC LIMIT 1",
        (tenant_id,),
    ).fetchone()
    prev_hash = row["entry_hash"] if row else ("0" * 64)
    created_at = datetime.now(timezone.utc).isoformat()
    payload_str = json.dumps(payload, sort_keys=True, default=str)
    digest_input = f"{tenant_id}|{actor_id}|{actor_type}|{action}|{entity_type}|{entity_id}|{payload_str}|{prev_hash}|{created_at}"
    entry_hash = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()

    conn.execute(
        """
        INSERT INTO audit_vault (
            tenant_id, actor_id, actor_type, action, entity_type, entity_id,
            payload_json, prev_hash, entry_hash, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (tenant_id, actor_id, actor_type, action, entity_type, entity_id, payload_str, prev_hash, entry_hash, created_at),
    )
    return entry_hash


def verify_audit_chain(conn: sqlite3.Connection, tenant_id: str) -> bool:
    rows = conn.execute(
        "SELECT * FROM audit_vault WHERE tenant_id = ? ORDER BY id ASC",
        (tenant_id,),
    ).fetchall()
    prev = "0" * 64
    for r in rows:
        if r["prev_hash"] != prev:
            return False
        digest_input = (
            f"{r['tenant_id']}|{r['actor_id']}|{r['actor_type']}|{r['action']}|"
            f"{r['entity_type']}|{r['entity_id']}|{r['payload_json']}|{r['prev_hash']}|{r['created_at']}"
        )
        expected = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()
        if r["entry_hash"] != expected:
            return False
        prev = r["entry_hash"]
    return True
