from __future__ import annotations

import hashlib
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import bcrypt
import jwt
from fastapi import HTTPException, Request, status

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "studyrag_token"
DEFAULT_USER_ID = "default"
USERS_QDRANT_COLLECTION = "studyrag_users"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    email: str
    display_name: str
    created_at: str = ""


class QdrantUserStore:
    """
    Lightweight remote persistence for registered user accounts inside Qdrant Cloud
    (`studyrag_users` collection with 1D vector [1.0]) so user accounts survive ephemeral
    Render `/tmp` restarts and container redeploys.
    """

    def __init__(self, client: Any, collection_name: str = USERS_QDRANT_COLLECTION) -> None:
        self.client = client
        self.collection_name = collection_name
        self._collection_ready = False

    def _ensure_collection(self) -> None:
        if self._collection_ready:
            return
        from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

        if not self.client.collection_exists(self.collection_name):
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=1, distance=Distance.COSINE),
            )
        for field_name in ("email", "user_id"):
            try:
                self.client.create_payload_index(
                    collection_name=self.collection_name,
                    field_name=field_name,
                    field_schema=PayloadSchemaType.KEYWORD,
                    wait=True,
                )
            except Exception as exc:
                logger.debug("studyrag_users index skipped for %s: %s", field_name, exc)
        self._collection_ready = True

    def upsert_user(
        self,
        *,
        user_id: str,
        email: str,
        display_name: str,
        password_hash: str,
        created_at: str,
    ) -> None:
        from qdrant_client.models import PointStruct

        clean_email = (email or "").strip().lower()
        self._ensure_collection()
        self.client.upsert(
            collection_name=self.collection_name,
            points=[
                PointStruct(
                    id=str(user_id),
                    vector=[1.0],
                    payload={
                        "user_id": str(user_id),
                        "email": clean_email,
                        "display_name": display_name,
                        "password_hash": password_hash,
                        "created_at": created_at,
                    },
                )
            ],
            wait=True,
        )

    @staticmethod
    def _payload_to_dict(payload: dict[str, Any]) -> Optional[dict[str, str]]:
        uid = str(payload.get("user_id") or "").strip()
        email = str(payload.get("email") or "").strip().lower()
        pw_hash = str(payload.get("password_hash") or "").strip()
        if not uid or not email or not pw_hash:
            return None
        return {
            "user_id": uid,
            "email": email,
            "display_name": str(payload.get("display_name") or extract_display_name(email)),
            "password_hash": pw_hash,
            "created_at": str(payload.get("created_at") or ""),
        }

    def get_user_by_email(self, email: str) -> Optional[dict[str, str]]:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        clean_email = (email or "").strip().lower()
        try:
            if not self.client.collection_exists(self.collection_name):
                return None
            self._ensure_collection()
            points, _ = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=Filter(
                    must=[FieldCondition(key="email", match=MatchValue(value=clean_email))]
                ),
                limit=1,
                with_payload=True,
                with_vectors=False,
            )
            if not points:
                return None
            return self._payload_to_dict(dict(points[0].payload or {}))
        except Exception as exc:
            logger.warning("Qdrant user lookup by email failed (%s)", exc)
            return None

    def get_user_by_id(self, user_id: str) -> Optional[dict[str, str]]:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        uid = (user_id or "").strip()
        if not uid:
            return None
        try:
            if not self.client.collection_exists(self.collection_name):
                return None
            self._ensure_collection()
            if hasattr(self.client, "retrieve"):
                pts = self.client.retrieve(
                    collection_name=self.collection_name,
                    ids=[uid],
                    with_payload=True,
                    with_vectors=False,
                )
                if pts:
                    return self._payload_to_dict(dict(pts[0].payload or {}))
            points, _ = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=Filter(
                    must=[FieldCondition(key="user_id", match=MatchValue(value=uid))]
                ),
                limit=1,
                with_payload=True,
                with_vectors=False,
            )
            if not points:
                return None
            return self._payload_to_dict(dict(points[0].payload or {}))
        except Exception as exc:
            logger.warning("Qdrant user lookup by id failed (%s)", exc)
            return None


def normalize_email(email: str) -> str:
    clean = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean):
        raise ValueError("Please enter a valid email address.")
    return clean


def extract_display_name(email: str) -> str:
    """Convert email prefix into a friendly capitalized name (e.g. suraj@gmail.com -> Suraj)."""
    local_part = (email or "").strip().split("@", 1)[0].strip()
    if not local_part:
        return "Student"
    parts = [p for p in re.split(r"[._\-+]+", local_part) if p]
    if not parts:
        return "Student"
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


def resolve_jwt_secret(
    configured_secret: Optional[str],
    data_dir: Path,
    fallback_seed: Optional[str] = None,
) -> str:
    """
    Resolve a stable JWT signing key. Never generates a random secret on restart so existing
    user sessions remain valid across ephemeral Render redeploys.
    """
    clean = (configured_secret or os.environ.get("JWT_SECRET") or "").strip()
    if clean:
        return clean

    secret_file = data_dir / ".jwt_secret"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    logger.warning(
        "JWT_SECRET env var is not set; deriving deterministic fallback signing key. "
        "Set JWT_SECRET in your environment for production deployments."
    )
    seed_material = (fallback_seed or os.environ.get("QDRANT_API_KEY") or os.environ.get("GEMINI_API_KEY") or str(data_dir)).strip()
    derived = hashlib.sha256(
        f"studyrag-v2-persistent-jwt|{seed_material}".encode("utf-8")
    ).hexdigest()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        secret_file.write_text(derived, encoding="utf-8")
    except Exception:
        pass
    return derived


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
    Automatically hydrates missing SQLite user records from Qdrant Cloud after ephemeral restarts.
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
        qdrant_user_store: Optional[QdrantUserStore] = getattr(
            request.app.state, "qdrant_user_store", None
        )
        if qdrant_user_store is not None:
            remote = qdrant_user_store.get_user_by_id(user_id)
            if remote is None and payload.get("email"):
                remote = qdrant_user_store.get_user_by_email(str(payload["email"]))
            if remote is not None:
                user_row = store.upsert_user(
                    user_id=remote["user_id"],
                    email=remote["email"],
                    display_name=remote["display_name"],
                    password_hash=remote["password_hash"],
                    created_at=remote["created_at"],
                )

    if user_row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No account found for this email — please click Create Account",
        )

    return AuthUser(
        user_id=user_row.user_id,
        email=user_row.email,
        display_name=user_row.display_name,
        created_at=user_row.created_at,
    )
