"""Signed message protocol v1 gateway: RFC 8785, Ed25519, freshness, replay protection, and routing."""

from __future__ import annotations

import base64
import json
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record_event
from app.config import load_contracts
from app.db import Database
from app.errors import AppError
from app.identity import (
    KeyStore,
    canonical_json_str,
    parse_strict_json,
    reject_floats,
    sha256_digest,
    sign_bytes,
    signing_bytes_for_envelope,
    verify_signature,
)
from app.models import (
    Agent,
    Contribution,
    Message,
    SystemState,
    Task,
    TaskParticipant,
    utc_now_iso,
)
from app.registry import agent_has_operation

MAX_ENVELOPE_BYTES = 131072
REQUIRED_ENVELOPE_KEYS = {
    "version",
    "kind",
    "sender_id",
    "recipient_id",
    "task_id",
    "payload",
    "timestamp",
    "nonce",
    "signature",
}
ALLOWED_KINDS = {"analysis", "verified", "review"}


def _default_clock() -> datetime:
    return datetime.now(timezone.utc)


def _format_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_utc(ts_str: str) -> datetime:
    if not isinstance(ts_str, str) or not ts_str.strip():
        raise AppError("MALFORMED_ENVELOPE", "Timestamp must be a non-empty ISO-8601 UTC string.", status_code=400)
    raw = ts_str.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise AppError("MALFORMED_ENVELOPE", f"Invalid timestamp format: {ts_str}", status_code=400) from exc
    if dt.tzinfo is None:
        raise AppError("MALFORMED_ENVELOPE", "Timestamp must include explicit UTC timezone.", status_code=400)
    return dt.astimezone(timezone.utc)


def build_signed_envelope(
    keystore: KeyStore,
    *,
    signing_agent_id: str,
    claimed_sender_id: str | None = None,
    recipient_id: str,
    task_id: str,
    kind: str,
    payload: dict[str, Any],
    timestamp: datetime | None = None,
    nonce: str | None = None,
) -> dict[str, Any]:
    """Sign an envelope using the specified runtime agent's local Ed25519 key.

    Note: claimed_sender_id defaults to signing_agent_id. Lab impersonation tests
    may set claimed_sender_id != signing_agent_id while still signing only with
    the attacker's own private key.
    """
    priv_key = keystore.load_private_key(signing_agent_id)
    if priv_key is None:
        raise AppError("AGENT_UNAVAILABLE", f"Signing key missing for agent '{signing_agent_id}'.", status_code=503)

    if kind not in ALLOWED_KINDS:
        raise AppError("MALFORMED_ENVELOPE", f"Unsupported message kind '{kind}'.", status_code=400)

    reject_floats(payload)
    body: dict[str, Any] = {
        "version": int(load_contracts()["protocol_version"]),
        "kind": kind,
        "sender_id": claimed_sender_id or signing_agent_id,
        "recipient_id": recipient_id,
        "task_id": task_id,
        "payload": payload,
        "timestamp": _format_ts(timestamp or _default_clock()),
        "nonce": nonce or secrets.token_hex(16),  # 128-bit random nonce
    }
    sig_b64 = sign_bytes(priv_key, signing_bytes_for_envelope(body))
    body["signature"] = sig_b64
    return body


@dataclass
class EnvelopeVerification:
    accepted: bool
    reason_code: str
    status_code: int
    message: str
    envelope: dict[str, Any] | None = None
    digest: str | None = None
    identity_ok: bool = False
    freshness_ok: bool = False
    replay_ok: bool = False
    authorization_ok: bool = False
    sender: Agent | None = None
    recipient: Agent | None = None
    task: Task | None = None
    message_id: str | None = None
    audit_seq: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_status_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "reason_code": self.reason_code,
            "message": self.message,
            "message_id": self.message_id,
            "digest": self.digest,
            "checks": {
                "identity": self.identity_ok,
                "freshness": self.freshness_ok,
                "replay": self.replay_ok,
                "authorization": self.authorization_ok,
            },
            "audit_seq": self.audit_seq,
        }


def validate_envelope_shape(raw_bytes: bytes | None = None, envelope_dict: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate byte size, strict JSON (no duplicate keys, no floats), and exact schema."""
    if raw_bytes is not None:
        if len(raw_bytes) > MAX_ENVELOPE_BYTES:
            raise AppError("PAYLOAD_TOO_LARGE", "Signed envelope exceeds maximum size.", status_code=413)
        parsed = parse_strict_json(raw_bytes)
    elif envelope_dict is not None:
        reject_floats(envelope_dict)
        parsed = envelope_dict
    else:
        raise AppError("MALFORMED_ENVELOPE", "Envelope payload is required.", status_code=400)

    if not isinstance(parsed, dict):
        raise AppError("MALFORMED_ENVELOPE", "Envelope must be a JSON object.", status_code=400)

    keys = set(parsed.keys())
    if keys != REQUIRED_ENVELOPE_KEYS:
        missing = sorted(REQUIRED_ENVELOPE_KEYS - keys)
        extra = sorted(keys - REQUIRED_ENVELOPE_KEYS)
        detail = []
        if missing:
            detail.append(f"missing={missing}")
        if extra:
            detail.append(f"unexpected={extra}")
        raise AppError("MALFORMED_ENVELOPE", f"Invalid envelope fields ({'; '.join(detail)}).", status_code=400)

    if not isinstance(parsed["version"], int) or isinstance(parsed["version"], bool) or parsed["version"] != 1:
        raise AppError("MALFORMED_ENVELOPE", "Envelope version must equal integer 1.", status_code=400)
    if parsed["kind"] not in ALLOWED_KINDS:
        raise AppError("MALFORMED_ENVELOPE", f"Unsupported message kind '{parsed['kind']}'.", status_code=400)
    for field_name in ("sender_id", "recipient_id", "task_id", "timestamp", "nonce", "signature"):
        val = parsed[field_name]
        if not isinstance(val, str) or not val.strip() or len(val) > 512:
            raise AppError("MALFORMED_ENVELOPE", f"Field '{field_name}' must be a bounded non-empty string.", status_code=400)
    if not isinstance(parsed["payload"], dict):
        raise AppError("MALFORMED_ENVELOPE", "Envelope 'payload' must be a JSON object.", status_code=400)

    # Validate base64 signature structure (length 64 bytes for Ed25519).
    try:
        sig_raw = base64.b64decode(parsed["signature"].encode("ascii"), validate=True)
        if len(sig_raw) != 64:
            raise ValueError("Ed25519 signature must be 64 bytes.")
    except Exception as exc:
        raise AppError("MALFORMED_ENVELOPE", f"Malformed base64 Ed25519 signature: {exc}", status_code=400) from exc

    return parsed


def verify_envelope_core(
    session: Session,
    *,
    scope_id: str,
    envelope: dict[str, Any],
    clock_fn: Callable[[], datetime] = _default_clock,
    check_replay: bool = True,
) -> EnvelopeVerification:
    """Verify identity, signature, freshness, and nonce uniqueness (without advancing state)."""
    digest = sha256_digest({k: v for k, v in envelope.items() if k != "signature"})
    sender_id = envelope["sender_id"]

    # 1. Resolve claimed sender in scope.
    sender = session.get(Agent, sender_id)
    if sender is None:
        return EnvelopeVerification(
            accepted=False,
            reason_code="UNKNOWN_SENDER",
            status_code=403,
            message=f"Sender '{sender_id}' is not registered.",
            envelope=envelope,
            digest=digest,
        )
    if sender.scope_id != scope_id:
        return EnvelopeVerification(
            accepted=False,
            reason_code="WRONG_SCOPE",
            status_code=403,
            message="Claimed sender belongs to a different scope.",
            envelope=envelope,
            digest=digest,
        )

    # 2. Verify cryptographic signature against the claimed sender's registered public key.
    sig_input = signing_bytes_for_envelope(envelope)
    if not verify_signature(sender.public_key, sig_input, envelope["signature"]):
        return EnvelopeVerification(
            accepted=False,
            reason_code="INVALID_SIGNATURE",
            status_code=403,
            message="Ed25519 signature verification failed against sender's registered public key.",
            envelope=envelope,
            digest=digest,
            sender=sender,
        )

    # 3. Freshness bounds (exact 120s age and 30s future permitted; 121s / 31s refused).
    freshness = load_contracts()["freshness"]
    max_age = int(freshness["max_age_seconds"])
    max_future = int(freshness["max_future_seconds"])
    try:
        signed_dt = _parse_iso_utc(envelope["timestamp"])
    except AppError as exc:
        return EnvelopeVerification(
            accepted=False,
            reason_code=exc.code,
            status_code=exc.status_code,
            message=exc.message,
            envelope=envelope,
            digest=digest,
            identity_ok=True,
            sender=sender,
        )

    now_dt = clock_fn().astimezone(timezone.utc)
    delta_seconds = (now_dt - signed_dt).total_seconds()
    if delta_seconds > max_age:
        return EnvelopeVerification(
            accepted=False,
            reason_code="MESSAGE_EXPIRED",
            status_code=403,
            message=f"Message age ({int(delta_seconds)}s) exceeds {max_age}s freshness limit.",
            envelope=envelope,
            digest=digest,
            identity_ok=True,
            sender=sender,
        )
    if delta_seconds < -max_future:
        return EnvelopeVerification(
            accepted=False,
            reason_code="MESSAGE_FROM_FUTURE",
            status_code=403,
            message=f"Message timestamp is {int(-delta_seconds)}s in the future (limit {max_future}s).",
            envelope=envelope,
            digest=digest,
            identity_ok=True,
            sender=sender,
        )

    # 4. Nonce uniqueness checked before stage/authorization errors so replays are always labeled DUPLICATE_NONCE.
    if check_replay:
        existing = session.execute(
            select(Message.id).where(
                Message.sender_id == sender.id,
                Message.nonce == envelope["nonce"],
            )
        ).scalar_one_or_none()
        if existing is not None:
            return EnvelopeVerification(
                accepted=False,
                reason_code="DUPLICATE_NONCE",
                status_code=409,
                message="Envelope nonce was already accepted for this sender (replay rejected).",
                envelope=envelope,
                digest=digest,
                identity_ok=True,
                freshness_ok=True,
                replay_ok=False,
                sender=sender,
            )

    # 5. Active identity check.
    if sender.verification_state != "verified":
        return EnvelopeVerification(
            accepted=False,
            reason_code="UNVERIFIED_IDENTITY",
            status_code=403,
            message="Sender identity is not verified.",
            envelope=envelope,
            digest=digest,
            identity_ok=True,
            freshness_ok=True,
            replay_ok=True,
            sender=sender,
        )
    if sender.status != "active":
        return EnvelopeVerification(
            accepted=False,
            reason_code="AGENT_DISABLED" if sender.status == "disabled" else "AGENT_UNAVAILABLE",
            status_code=403,
            message=f"Sender status is '{sender.status}'; cannot send messages.",
            envelope=envelope,
            digest=digest,
            identity_ok=True,
            freshness_ok=True,
            replay_ok=True,
            sender=sender,
        )

    return EnvelopeVerification(
        accepted=True,
        reason_code="CORE_OK",
        status_code=200,
        message="Identity, freshness, and nonce checks passed.",
        envelope=envelope,
        digest=digest,
        identity_ok=True,
        freshness_ok=True,
        replay_ok=True,
        sender=sender,
    )


def _record_rejection(
    db: Database,
    *,
    scope_id: str,
    reason_code: str,
    summary: str,
    envelope: dict[str, Any] | None,
    run_id: str | None = None,
    actor_id: str = "gateway",
    details: dict[str, Any] | None = None,
    severity: str = "warning",
) -> int:
    task_id = None
    if envelope and isinstance(envelope.get("task_id"), str):
        with db.read_session() as s:
            t = s.get(Task, envelope["task_id"])
            if t is not None and t.scope_id == scope_id:
                task_id = t.id
    with db.write_tx() as session:
        ev = record_event(
            session,
            scope_id=scope_id,
            task_id=task_id,
            run_id=run_id,
            actor_kind="system",
            actor_id=actor_id,
            event_type="message.rejected",
            severity=severity,
            reason_code=reason_code,
            summary=summary,
            correlation_id=task_id,
            details=details or {},
        )
        return ev.seq


def accept_handoff_message(
    db: Database,
    *,
    scope_id: str,
    raw_bytes: bytes | None = None,
    envelope_dict: dict[str, Any] | None = None,
    clock_fn: Callable[[], datetime] = _default_clock,
    expected_task_revision: int | None = None,
    expected_epoch: int | None = None,
    expected_sender_version: int | None = None,
    run_id: str | None = None,
    provenance_actor_id: str | None = None,
    correlation_id: str | None = None,
    enforce_stage: bool = True,
) -> EnvelopeVerification:
    """Validate and atomically accept a signed 'analysis' or 'verified' handoff message.

    On rejection, logs a separate committed 'message.rejected' audit record with no
    accepted message row, no nonce consumed on a victim, and no workflow advancement.
    """
    try:
        envelope = validate_envelope_shape(raw_bytes=raw_bytes, envelope_dict=envelope_dict)
    except AppError as exc:
        seq = _record_rejection(
            db,
            scope_id=scope_id,
            reason_code=exc.code,
            summary=f"Rejected malformed envelope: {exc.message}",
            envelope=None,
            run_id=run_id,
            details={"code": exc.code},
            severity="security" if exc.code in {"DUPLICATE_JSON_KEY", "FLOAT_FORBIDDEN"} else "warning",
        )
        return EnvelopeVerification(
            accepted=False,
            reason_code=exc.code,
            status_code=exc.status_code,
            message=exc.message,
            audit_seq=seq,
        )

    if envelope["kind"] not in {"analysis", "verified"}:
        seq = _record_rejection(
            db,
            scope_id=scope_id,
            reason_code="STAGE_MISMATCH",
            summary=f"Use /api/v1/reviews for message kind '{envelope['kind']}'.",
            envelope=envelope,
            run_id=run_id,
        )
        return EnvelopeVerification(
            accepted=False,
            reason_code="STAGE_MISMATCH",
            status_code=400,
            message="Review messages must be submitted via the reviews endpoint.",
            envelope=envelope,
            audit_seq=seq,
        )

    try:
        with db.write_tx() as session:
            # 1. Global gate check.
            sys_state = session.get(SystemState, 1)
            if sys_state and sys_state.stopped:
                raise AppError("SYSTEM_STOPPED", "Global emergency stop is active.", status_code=409)
            if expected_epoch is not None and sys_state and sys_state.epoch != expected_epoch:
                raise AppError("STALE_EPOCH", "Global epoch changed since dispatch.", status_code=409)

            # 2. Core crypto, freshness, replay, and active-sender checks.
            core = verify_envelope_core(session, scope_id=scope_id, envelope=envelope, clock_fn=clock_fn, check_replay=True)
            if not core.accepted:
                # Commit rejection event in separate branch after raising.
                rej_sev = "security" if core.reason_code in {"INVALID_SIGNATURE", "UNKNOWN_SENDER", "DUPLICATE_NONCE", "WRONG_SCOPE"} else "warning"
                raise _GateReject(core, severity=rej_sev)

            sender = core.sender
            assert sender is not None
            if expected_sender_version is not None and sender.version != expected_sender_version:
                core.accepted = False
                core.reason_code = "STALE_REVISION"
                core.status_code = 409
                core.message = "Sender agent version changed since dispatch."
                raise _GateReject(core, severity="warning")

            # 3. Task scope, recipient, assignment, role, permission, stage, and digest checks.
            task = session.get(Task, envelope["task_id"])
            if task is None:
                core.accepted = False
                core.reason_code = "WRONG_TASK"
                core.status_code = 404
                core.message = f"Task '{envelope['task_id']}' does not exist."
                raise _GateReject(core, severity="warning")
            if task.scope_id != scope_id:
                core.accepted = False
                core.reason_code = "WRONG_SCOPE"
                core.status_code = 403
                core.message = "Task belongs to a different scope."
                raise _GateReject(core, severity="security")
            if expected_task_revision is not None and task.revision != expected_task_revision:
                core.accepted = False
                core.reason_code = "STALE_REVISION"
                core.status_code = 409
                core.message = "Task revision changed since dispatch."
                raise _GateReject(core, severity="warning")
            if task.state in {"cancelled", "completed", "paused", "blocked", "needs_correction"}:
                core.accepted = False
                core.reason_code = "STAGE_MISMATCH"
                core.status_code = 409
                core.message = f"Task is in state '{task.state}' and cannot accept handoff messages."
                raise _GateReject(core, severity="warning")

            recipient = session.get(Agent, envelope["recipient_id"])
            if recipient is None or recipient.scope_id != scope_id:
                core.accepted = False
                core.reason_code = "WRONG_RECIPIENT"
                core.status_code = 403
                core.message = "Recipient agent is missing or belongs to another scope."
                raise _GateReject(core, severity="security")
            if recipient.status != "active":
                core.accepted = False
                core.reason_code = "AGENT_DISABLED" if recipient.status == "disabled" else "AGENT_UNAVAILABLE"
                core.status_code = 409
                core.message = f"Recipient status is '{recipient.status}'."
                raise _GateReject(core, severity="warning")

            if envelope["kind"] == "analysis":
                expected_sender_role, expected_recip_role, required_op, allowed_stages = (
                    "analyst",
                    "verifier",
                    "submit_analysis",
                    {"analyzing"},
                )
            else:
                expected_sender_role, expected_recip_role, required_op, allowed_stages = (
                    "verifier",
                    "reporter",
                    "submit_verified",
                    {"verifying"},
                )

            if enforce_stage and task.state not in allowed_stages:
                core.accepted = False
                core.reason_code = "STAGE_MISMATCH"
                core.status_code = 409
                core.message = f"Kind '{envelope['kind']}' not permitted during task state '{task.state}'."
                raise _GateReject(core, severity="warning")

            sender_part = session.execute(
                select(TaskParticipant).where(
                    TaskParticipant.task_id == task.id,
                    TaskParticipant.agent_id == sender.id,
                    TaskParticipant.role == expected_sender_role,
                )
            ).scalar_one_or_none()
            if sender_part is None:
                core.accepted = False
                core.reason_code = "PERMISSION_DENIED"
                core.status_code = 403
                core.message = f"Sender is not assigned as '{expected_sender_role}' for this task."
                raise _GateReject(core, severity="security")

            recip_part = session.execute(
                select(TaskParticipant).where(
                    TaskParticipant.task_id == task.id,
                    TaskParticipant.agent_id == recipient.id,
                    TaskParticipant.role == expected_recip_role,
                )
            ).scalar_one_or_none()
            if recip_part is None:
                core.accepted = False
                core.reason_code = "WRONG_RECIPIENT"
                core.status_code = 403
                core.message = f"Recipient is not assigned as '{expected_recip_role}' for this task."
                raise _GateReject(core, severity="security")

            if not agent_has_operation(session, sender.id, required_op):
                core.accepted = False
                core.reason_code = "PERMISSION_DENIED"
                core.status_code = 403
                core.message = f"Sender lacks required operation '{required_op}'."
                raise _GateReject(core, severity="security")

            payload = envelope["payload"]
            if "input_digest" in payload and payload["input_digest"] != task.input_digest:
                core.accepted = False
                core.reason_code = "DIGEST_MISMATCH"
                core.status_code = 409
                core.message = "Envelope input_digest does not match frozen task input_digest."
                raise _GateReject(core, severity="security")

            if "contribution_id" in payload:
                contrib = session.get(Contribution, payload["contribution_id"])
                if contrib is None or contrib.task_id != task.id or contrib.scope_id != scope_id:
                    core.accepted = False
                    core.reason_code = "DIGEST_MISMATCH"
                    core.status_code = 409
                    core.message = "Referenced contribution does not belong to this task."
                    raise _GateReject(core, severity="security")
                if contrib.actor_id != sender.id:
                    core.accepted = False
                    core.reason_code = "PERMISSION_DENIED"
                    core.status_code = 403
                    core.message = "Sender does not own the referenced contribution."
                    raise _GateReject(core, severity="security")
                if "artifact_digest" in payload and payload["artifact_digest"] != contrib.artifact_digest:
                    core.accepted = False
                    core.reason_code = "DIGEST_MISMATCH"
                    core.status_code = 409
                    core.message = "Envelope artifact_digest does not match stored contribution digest."
                    raise _GateReject(core, severity="security")

            core.authorization_ok = True
            core.recipient = recipient
            core.task = task

            msg_id = str(uuid.uuid4())
            canon_body = canonical_json_str({k: v for k, v in envelope.items() if k != "signature"})
            ver_dict = {
                "identity": True,
                "freshness": True,
                "replay": True,
                "authorization": True,
                "reason_code": "ACCEPTED",
            }
            msg = Message(
                id=msg_id,
                scope_id=scope_id,
                task_id=task.id,
                sender_id=sender.id,
                recipient_id=recipient.id,
                kind=envelope["kind"],
                canonical_payload=canon_body,
                payload_json=canonical_json_str(payload),
                signature=envelope["signature"],
                nonce=envelope["nonce"],
                signed_at=envelope["timestamp"],
                digest=core.digest or "",
                verification_json=json.dumps(ver_dict, separators=(",", ":"), sort_keys=True),
                accepted_at=utc_now_iso(),
            )
            session.add(msg)
            session.flush()

            ev = record_event(
                session,
                scope_id=scope_id,
                task_id=task.id,
                run_id=run_id,
                actor_kind="agent",
                actor_id=sender.id,
                event_type="message.accepted",
                severity="info",
                reason_code="ACCEPTED",
                summary=f"Accepted signed '{envelope['kind']}' handoff from {sender.name} to {recipient.name}.",
                evidence_ref=msg_id,
                correlation_id=correlation_id or task.id,
                details={
                    "message_id": msg_id,
                    "kind": envelope["kind"],
                    "sender_id": sender.id,
                    "recipient_id": recipient.id,
                    "digest": core.digest,
                    "checks": ver_dict,
                },
            )
            core.message_id = msg_id
            core.audit_seq = ev.seq
            core.reason_code = "ACCEPTED"
            core.status_code = 201
            core.message = "Signed envelope accepted."
            return core
    except _GateReject as rej:
        res = rej.result
        details = {
            "claimed_sender_id": envelope.get("sender_id"),
            "recipient_id": envelope.get("recipient_id"),
            "kind": envelope.get("kind"),
            "digest": res.digest,
            "nonce_prefix": envelope.get("nonce", "")[:12],
            "checks": {
                "identity": res.identity_ok,
                "freshness": res.freshness_ok,
                "replay": res.replay_ok,
                "authorization": res.authorization_ok,
            },
        }
        if provenance_actor_id:
            details["provenance_actor_id"] = provenance_actor_id
        seq = _record_rejection(
            db,
            scope_id=scope_id,
            reason_code=res.reason_code,
            summary=f"Rejected '{envelope.get('kind')}' message claiming '{envelope.get('sender_id')}': {res.reason_code} — {res.message}",
            envelope=envelope,
            run_id=run_id,
            details=details,
            severity=rej.severity,
        )
        res.audit_seq = seq
        return res
    except IntegrityError:
        seq = _record_rejection(
            db,
            scope_id=scope_id,
            reason_code="DUPLICATE_NONCE",
            summary=f"Concurrent replay blocked by unique nonce constraint for sender '{envelope.get('sender_id')}'.",
            envelope=envelope,
            run_id=run_id,
            details={"claimed_sender_id": envelope.get("sender_id"), "reason": "unique_constraint"},
            severity="security",
        )
        return EnvelopeVerification(
            accepted=False,
            reason_code="DUPLICATE_NONCE",
            status_code=409,
            message="Envelope nonce was already accepted for this sender (replay blocked).",
            envelope=envelope,
            identity_ok=True,
            freshness_ok=True,
            replay_ok=False,
            audit_seq=seq,
        )
    except AppError as exc:
        seq = _record_rejection(
            db,
            scope_id=scope_id,
            reason_code=exc.code,
            summary=f"Rejected message due to gate state: {exc.code} — {exc.message}",
            envelope=envelope,
            run_id=run_id,
            details={"claimed_sender_id": envelope.get("sender_id")},
            severity="warning",
        )
        return EnvelopeVerification(
            accepted=False,
            reason_code=exc.code,
            status_code=exc.status_code,
            message=exc.message,
            envelope=envelope,
            audit_seq=seq,
        )


class _GateReject(Exception):
    def __init__(self, result: EnvelopeVerification, severity: str = "warning") -> None:
        self.result = result
        self.severity = severity


def serialize_message(msg: Message) -> dict[str, Any]:
    return {
        "id": msg.id,
        "task_id": msg.task_id,
        "sender_id": msg.sender_id,
        "recipient_id": msg.recipient_id,
        "kind": msg.kind,
        "payload": json.loads(msg.payload_json),
        "signature": msg.signature,
        "nonce": msg.nonce,
        "signed_at": msg.signed_at,
        "digest": msg.digest,
        "verification": json.loads(msg.verification_json),
        "accepted_at": msg.accepted_at,
    }
