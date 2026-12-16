import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, Iterable
from fastapi import Depends, HTTPException, Header
from ..config import settings


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return f"pbkdf2_sha256$200000${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        alg, iters_s, salt_b64, dk_b64 = stored_hash.split("$")
        if alg != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected_dk = base64.b64decode(dk_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iters_s))
        return hmac.compare_digest(dk, expected_dk)
    except Exception:
        return False


def create_access_token(payload: Dict[str, Any], ttl_seconds: int | None = None) -> str:
    ttl = ttl_seconds or settings.token_ttl_seconds
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    body_data = dict(payload)
    body_data["exp"] = int(time.time()) + ttl
    body = base64.urlsafe_b64encode(json.dumps(body_data).encode()).rstrip(b"=").decode()
    signing_input = f"{header}.{body}".encode()
    sig = hmac.new(settings.secret_key.encode(), signing_input, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode()
    return f"{header}.{body}.{sig_b64}"


def decode_access_token(token: str) -> Dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid token structure")
        header, body, sig_b64 = parts
        signing_input = f"{header}.{body}".encode()
        expected_sig = hmac.new(settings.secret_key.encode(), signing_input, hashlib.sha256).digest()
        padded_sig = sig_b64 + "=" * (-len(sig_b64) % 4)
        actual_sig = base64.urlsafe_b64decode(padded_sig)
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise ValueError("Invalid token signature")
        padded_body = body + "=" * (-len(body) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded_body).decode())
        if int(data.get("exp", 0)) < int(time.time()):
            raise ValueError("Token expired")
        return data
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Authentication failed: {exc}")


def get_current_user(authorization: str | None = Header(default=None)) -> Dict[str, Any]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
    token = authorization.split(" ", 1)[1].strip()
    return decode_access_token(token)


def require_roles(allowed_roles: Iterable[str]):
    allowed = set(allowed_roles)

    def _dependency(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if user.get("role") not in allowed:
            raise HTTPException(status_code=403, detail=f"Role '{user.get('role')}' lacks permission")
        return user

    return _dependency
