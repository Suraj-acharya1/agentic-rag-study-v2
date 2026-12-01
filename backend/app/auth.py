from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import bcrypt
import jwt
from fastapi import HTTPException, Request, status

SESSION_COOKIE_NAME = "studyrag_token"
DEFAULT_USER_ID = "default"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    email: str
    display_name: str
    created_at: str = ""


def normalize_email(email: str) -> str:
    clean = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean):
        raise ValueError("Please enter a valid email address.")
    return clean


def extract_display_name(email: str) -> str:
    """Convert email prefix into a friendly capitalized name (e.g. suraj@gmail.com -> Suraj)."""
    local_part = (email or "").split("@", 1)[0].strip()
    if not local_part:
        return "Student"
    parts = [p for p in re.split(r"[._\-+]+", local_part) if p]
    if not parts:
        return "Student"
    # Strip trailing digits when a single handle like suraj99@gmail.com is used
    cleaned_parts = []
    for part in parts:
        alpha = re.sub(r"\d+$", "", part)
        token = alpha if len(alpha) >= 2 else part
        cleaned_parts.append(token[:1].upper() + token[1:])
    return " ".join(cleaned_parts)


def hash_password(password: str) -> str:
    if len(password or "") < 6:
        raise ValueError("Password must be at least 6 characters long.")
    pw_bytes = password.encode("utf-8")[:72]
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(pw_bytes, salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        pw_bytes = password.encode("utf-8")[:72]
        return bcrypt.checkpw(pw_bytes, password_hash.encode("utf-8"))
    except Exception:
        return False


def resolve_jwt_secret(configured_secret: Optional[str], data_dir: Path) -> str:
    clean = (configured_secret or "").strip()
    if clean:
        return clean
    secret_file = data_dir / ".jwt_secret"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    data_dir.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


def create_access_token(
    user: AuthUser,
    secret: str,
    expires_delta: timedelta,
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": user.user_id,
        "email": user.email,
        "name": user.display_name,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(token: str, secret: str) -> dict[str, Any]:
    return jwt.decode(token, secret, algorithms=["HS256"])


def _extract_token_from_request(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        bearer = auth_header[7:].strip()
        if bearer:
            return bearer
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    return None


def get_current_user(request: Request) -> AuthUser:
    """
    FastAPI dependency enforcing strict per-user JWT authentication.
    Falls back to DEFAULT_USER_ID only when `settings.auth_required` is explicitly False.
    """
    token = _extract_token_from_request(request)
    settings = request.app.state.settings
    store = request.app.state.store

    if not token:
        if not getattr(settings, "auth_required", True):
            return AuthUser(
                user_id=DEFAULT_USER_ID,
                email="student@local",
                display_name="Student",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
        )

    try:
        payload = decode_access_token(token, request.app.state.jwt_secret)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication session.",
        ) from exc

    user_id = str(payload.get("sub") or "").strip()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        )

    user_row = store.get_user_by_id(user_id)
    if user_row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account not found. Please sign in again.",
        )

    return AuthUser(
        user_id=user_row.user_id,
        email=user_row.email,
        display_name=user_row.display_name,
        created_at=user_row.created_at,
    )
