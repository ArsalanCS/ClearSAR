"""
Auth module (FR 3.2.8): admin login and admin-only routes.

Tokens are HMAC-SHA256 signed (stdlib only): base64url(payload).base64url(signature),
sent as `Authorization: Bearer <token>`.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from .config import get_settings
from .db import session_scope
from .models import User, UserRole
from .security import verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

_key_lock = threading.Lock()
_key: Optional[bytes] = None


def _secret() -> bytes:
    global _key
    with _key_lock:
        if _key is None:
            st = get_settings()
            if st.secret_key:
                _key = st.secret_key.encode()
            else:  # generate once and keep it so tokens survive restarts
                f = Path(st.storage_dir) / ".secret_key"
                f.parent.mkdir(parents=True, exist_ok=True)
                if not f.exists():
                    f.write_text(secrets.token_hex(32))
                    f.chmod(0o600)
                _key = f.read_text().strip().encode()
        return _key


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user_id: int, role: str) -> tuple[str, int]:
    exp = int(time.time()) + get_settings().token_ttl_hours * 3600
    body = _b64(json.dumps({"sub": user_id, "role": role, "exp": exp}).encode())
    sig = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}", exp


def read_token(token: str) -> Optional[dict]:
    try:
        body, sig = token.split(".")
        good = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return None
        data = json.loads(_unb64(body))
        return data if data.get("exp", 0) > time.time() else None
    except Exception:  # noqa: BLE001
        return None


class UserOut(BaseModel):
    id: int
    email: str
    full_name: Optional[str] = None
    role: str


def _out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, full_name=u.full_name, role=u.role.value)


def current_user(authorization: Optional[str] = Header(None)) -> Optional[UserOut]:
    """The signed-in user, or None for anonymous requests."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    data = read_token(authorization.split(" ", 1)[1].strip())
    if not data:
        return None
    with session_scope() as s:
        u = s.get(User, data["sub"])
        return _out(u) if u and u.is_active else None


def require_user(user: Optional[UserOut] = Depends(current_user)) -> UserOut:
    if not user:
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_admin(user: UserOut = Depends(require_user)) -> UserOut:
    if user.role != UserRole.admin.value:
        raise HTTPException(403, "Admin access required")
    return user


class LoginIn(BaseModel):
    email: str
    password: str


class LoginOut(BaseModel):
    token: str
    expires_at: int
    user: UserOut


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn):
    with session_scope() as s:
        u = s.query(User).filter_by(email=body.email.strip().lower()).first()
        if not u or not u.is_active or not verify_password(body.password, u.password_hash):
            raise HTTPException(401, "Incorrect email or password")
        u.last_login_at = datetime.now(timezone.utc)
        token, exp = make_token(u.id, u.role.value)
        return LoginOut(token=token, expires_at=exp, user=_out(u))


@router.get("/me", response_model=UserOut)
def me(user: UserOut = Depends(require_user)):
    return user
