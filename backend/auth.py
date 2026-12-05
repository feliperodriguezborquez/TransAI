"""
Lightweight HMAC-signed cookie session & allowlisted email access gate for TransAI Cloud.
Personal email allowlists are loaded strictly from environment variables (ALLOWED_EMAILS),
never hardcoded into source control.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional

from fastapi import Request

from backend.config import settings

SESSION_COOKIE_NAME = "transai_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600  # 30 days persistent login for convenience

# Fallback ephemeral secret per process if SESSION_SECRET is not set in env
_FALLBACK_SECRET = secrets.token_hex(32)


def _signing_key() -> bytes:
    raw = settings.session_secret.strip() or settings.app_password.strip() or _FALLBACK_SECRET
    return hashlib.sha256(raw.encode("utf-8")).digest()


def create_session_token(email: str) -> str:
    payload = {"email": email.strip().lower(), "exp": int(time.time()) + SESSION_TTL_SECONDS}
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    sig = hmac.new(_signing_key(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: Optional[str]) -> Optional[str]:
    """Verify HMAC signature and expiry. Returns authenticated email or None."""
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(_signing_key(), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        email = (payload.get("email") or "").strip().lower()
        # Re-check allowlist if allowlist is configured (allows instant revocation via env var!)
        if settings.allowed_emails_list and email not in settings.allowed_emails_list and email != "password_user":
            return None
        return email or None
    except Exception:
        return None


def get_authenticated_user(request: Request) -> Optional[str]:
    """Check signed session cookie (or legacy X-TransAI-Password header)."""
    if not settings.auth_enabled:
        return "local_open"

    cookie_tok = request.cookies.get(SESSION_COOKIE_NAME)
    user = verify_session_token(cookie_tok)
    if user:
        return user

    # Optional legacy header/query password support
    req_pw = settings.app_password.strip()
    if req_pw:
        provided = request.headers.get("X-TransAI-Password") or request.query_params.get("pw")
        if provided and hmac.compare_digest(provided, req_pw):
            return "password_user"

    return None
