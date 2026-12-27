"""Ordered, redacted audit logging and durable cursor queries."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import redact_obj, redact_text
from app.models import AuditEvent, utc_now_iso


def record_event(
    session: Session,
    *,
    scope_id: str,
    actor_kind: str,
    actor_id: str,
    event_type: str,
    severity: str = "info",
    reason_code: str = "OK",
    summary: str,
    task_id: str | None = None,
    run_id: str | None = None,
    evidence_ref: str | None = None,
    correlation_id: str | None = None,
    details: dict[str, Any] | None = None,
    secrets_to_mask: list[str] | None = None,
    created_at: str | None = None,
) -> AuditEvent:
    """Append a redacted audit event inside the caller's active transaction."""
    if severity not in {"info", "warning", "security"}:
        severity = "info"
    safe_summary = redact_text(summary, secrets_to_mask)[:1000]
    safe_details_json = None
    if details is not None:
        safe_details = redact_obj(details, secrets_to_mask)
        safe_details_json = json.dumps(safe_details, separators=(",", ":"), sort_keys=True)

    event = AuditEvent(
        scope_id=scope_id,
        task_id=task_id,
        run_id=run_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        type=event_type,
        severity=severity,
        reason_code=reason_code,
        summary=safe_summary,
        evidence_ref=evidence_ref,
        correlation_id=correlation_id,
        details_json=safe_details_json,
        created_at=created_at or utc_now_iso(),
    )
    session.add(event)
    session.flush()
    return event


def serialize_event(event: AuditEvent) -> dict[str, Any]:
    details = json.loads(event.details_json) if event.details_json else None
    return {
        "seq": event.seq,
        "at": event.created_at,
        "scope_id": event.scope_id,
        "task_id": event.task_id,
        "run_id": event.run_id,
        "actor_kind": event.actor_kind,
        "actor_id": event.actor_id,
        "type": event.type,
        "severity": event.severity,
        "reason_code": event.reason_code,
        "summary": event.summary,
        "evidence_ref": event.evidence_ref,
        "correlation_id": event.correlation_id,
        "details": details,
    }


def get_high_watermark(session: Session, scope_id: str | None = None) -> int:
    stmt = select(func.max(AuditEvent.seq))
    if scope_id:
        stmt = stmt.where(AuditEvent.scope_id == scope_id)
    val = session.execute(stmt).scalar()
    return int(val or 0)


def query_audit(
    session: Session,
    *,
    scope_id: str | None = "normal",
    after: int = 0,
    through: int | None = None,
    task_id: str | None = None,
    agent_id: str | None = None,
    run_id: str | None = None,
    event_type: str | None = None,
    severity: str | None = None,
    q: str | None = None,
    limit: int = 25,
    order: str = "asc",
) -> dict[str, Any]:
    """Query ordered audit events with stable cursor pagination."""
    capped_limit = max(1, min(limit, 100))
    stmt = select(AuditEvent)
    if scope_id is not None:
        stmt = stmt.where(AuditEvent.scope_id == scope_id)
    if after > 0:
        stmt = stmt.where(AuditEvent.seq > after)
    if through is not None:
        stmt = stmt.where(AuditEvent.seq <= through)
    if task_id:
        stmt = stmt.where(AuditEvent.task_id == task_id)
    if run_id:
        stmt = stmt.where(AuditEvent.run_id == run_id)
    if event_type:
        stmt = stmt.where(AuditEvent.type == event_type)
    if severity:
        stmt = stmt.where(AuditEvent.severity == severity)
    if agent_id:
        stmt = stmt.where(
            or_(
                AuditEvent.actor_id == agent_id,
                AuditEvent.evidence_ref == agent_id,
                AuditEvent.details_json.contains(f'"{agent_id}"'),
            )
        )
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                AuditEvent.summary.ilike(needle),
                AuditEvent.reason_code.ilike(needle),
                AuditEvent.type.ilike(needle),
                AuditEvent.actor_id.ilike(needle),
            )
        )

    if order == "desc":
        stmt = stmt.order_by(AuditEvent.seq.desc())
    else:
        stmt = stmt.order_by(AuditEvent.seq.asc())

    rows = list(session.execute(stmt.limit(capped_limit + 1)).scalars().all())
    has_more = len(rows) > capped_limit
    items = rows[:capped_limit]
    next_cursor = items[-1].seq if (has_more and items) else None
    watermark = get_high_watermark(session, scope_id=scope_id)

    return {
        "items": [serialize_event(ev) for ev in items],
        "next_cursor": next_cursor,
        "has_more": has_more,
        "high_watermark": watermark,
    }
