"""Local operator session, CSRF token validation, exact origin check, and idempotency receipts."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import Request, Response
from sqlalchemy import select

from app.config import Settings
from app.db import Database
from app.errors import AppError
from app.identity import sha256_digest
from app.models import RequestReceipt, utc_now_iso

SESSION_COOKIE_NAME = "agenttrust_session"
CSRF_HEADER_NAME = "x-csrf-token"
IDEMPOTENCY_HEADER_NAME = "idempotency-key"


@dataclass
class OperatorSession:
    session_id: str
    token_hash: str
    operator_id: str
    csrf_token: str
    expires_at: float


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class SessionManager:
    """In-memory local operator session store with short TTL and CSRF binding."""

    def __init__(self, settings: Settings, access_code: str) -> None:
        self.settings = settings
        self._access_code_hash = _hash_token(access_code)
        self._sessions: dict[str, OperatorSession] = {}

    def verify_and_create(self, provided_code: str, operator_label: str = "local-operator") -> tuple[str, OperatorSession]:
        provided_hash = _hash_token(provided_code.strip())
        if not hmac.compare_digest(provided_hash, self._access_code_hash):
            raise AppError(
                code="UNAUTHORIZED",
                message="Invalid operator access code.",
                status_code=401,
            )
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_token(raw_token)
        session = OperatorSession(
            session_id=str(uuid.uuid4()),
            token_hash=token_hash,
            operator_id=operator_label[:64] or "local-operator",
            csrf_token=secrets.token_urlsafe(24),
            expires_at=time.monotonic() + self.settings.session_ttl_seconds,
        )
        self._sessions[token_hash] = session
        return raw_token, session

    def get_by_token(self, raw_token: str | None) -> OperatorSession | None:
        if not raw_token:
            return None
        token_hash = _hash_token(raw_token)
        sess = self._sessions.get(token_hash)
        if sess is None:
            return None
        if time.monotonic() >= sess.expires_at:
            self._sessions.pop(token_hash, None)
            return None
        return sess

    def revoke(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        self._sessions.pop(_hash_token(raw_token), None)

    def revoke_all(self) -> None:
        self._sessions.clear()

    def set_cookie(self, response: Response, raw_token: str) -> None:
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=raw_token,
            httponly=True,
            samesite="strict",
            secure=False,  # Local loopback HTTP demo only; TLS+secure required for remote access.
            path="/",
            max_age=self.settings.session_ttl_seconds,
        )

    def clear_cookie(self, response: Response) -> None:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/", samesite="strict")


def check_origin(origin: str | None, allowed_origins: list[str], *, require_present: bool = False) -> None:
    if origin is None:
        if require_present:
            raise AppError("ORIGIN_REJECTED", "Origin header is required.", status_code=403)
        return
    normalized = origin.strip().rstrip("/")
    if normalized not in allowed_origins:
        raise AppError("ORIGIN_REJECTED", f"Origin '{normalized}' is not permitted.", status_code=403)


def require_operator(request: Request, *, check_csrf: bool = False) -> OperatorSession:
    settings: Settings = request.app.state.settings
    mgr: SessionManager = request.app.state.session_manager

    origin = request.headers.get("origin")
    check_origin(origin, settings.allowed_origins_list, require_present=False)

    raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    session = mgr.get_by_token(raw_token)
    if session is None:
        raise AppError(
            code="UNAUTHORIZED",
            message="Operator session required or expired. Sign in with the local startup code.",
            status_code=401,
        )
    if check_csrf:
        csrf = request.headers.get(CSRF_HEADER_NAME, "")
        if not csrf or not hmac.compare_digest(csrf, session.csrf_token):
            raise AppError(
                code="CSRF_INVALID",
                message="Missing or invalid CSRF token header.",
                status_code=403,
            )
    return session


def check_idempotency_receipt(
    db: Database,
    *,
    operator_id: str,
    command: str,
    idempotency_key: str | None,
    body_obj: Any,
) -> tuple[str | None, dict[str, Any] | None]:
    """Check if an operator command with this idempotency key was already executed."""
    if not idempotency_key:
        return None, None
    key = idempotency_key.strip()[:128]
    if not key:
        return None, None
    body_digest = sha256_digest(body_obj)
    with db.read_session() as session:
        existing = session.execute(
            select(RequestReceipt).where(
                RequestReceipt.operator_id == operator_id,
                RequestReceipt.command == command,
                RequestReceipt.idempotency_key == key,
            )
        ).scalar_one_or_none()
        if existing is None:
            return body_digest, None
        if existing.body_digest != body_digest:
            raise AppError(
                code="IDEMPOTENCY_CONFLICT",
                message="Idempotency-Key was already used with a different request payload.",
                status_code=409,
            )
        return body_digest, {
            "status_code": existing.status_code,
            "response": json.loads(existing.response_json),
        }


def save_idempotency_receipt(
    session,
    *,
    operator_id: str,
    command: str,
    idempotency_key: str | None,
    body_digest: str | None,
    status_code: int,
    response_obj: dict[str, Any],
    linked_resource: str | None = None,
) -> None:
    if not idempotency_key or not body_digest:
        return
    key = idempotency_key.strip()[:128]
    if not key:
        return
    existing = session.execute(
        select(RequestReceipt).where(
            RequestReceipt.operator_id == operator_id,
            RequestReceipt.command == command,
            RequestReceipt.idempotency_key == key,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return
    session.add(
        RequestReceipt(
            id=str(uuid.uuid4()),
            operator_id=operator_id,
            command=command,
            idempotency_key=key,
            body_digest=body_digest,
            status_code=status_code,
            response_json=json.dumps(response_obj, separators=(",", ":"), sort_keys=True),
            linked_resource=linked_resource,
            created_at=utc_now_iso(),
        )
    )
