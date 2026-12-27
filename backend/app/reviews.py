"""Signed verified peer reviews, ownership/participant/cap checks, attempts log, and manipulation detection."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.audit import record_event
from app.db import Database
from app.errors import AppError
from app.identity import canonical_json_str, sha256_digest
from app.messages import validate_envelope_shape, verify_envelope_core
from app.models import (
    Agent,
    Contribution,
    Message,
    ReviewAttempt,
    SecurityIncident,
    SystemState,
    Task,
    TaskParticipant,
    VerifiedReview,
    utc_now_iso,
)
from app.registry import agent_has_operation
from app.reputation import apply_reputation_event_in_tx, get_reputation_policy

CAMPAIGN_PROHIBITED_REASONS = {
    "SELF_REVIEW",
    "SAME_OWNER",
    "NOT_PARTICIPANT",
    "TASK_UNKNOWN",
    "TASK_INCOMPLETE",
    "DUPLICATE_REVIEW",
    "WRONG_CONTRIBUTION_OWNER",
}


def _default_clock() -> datetime:
    return datetime.now(timezone.utc)


def _utc_day_prefix(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


def _record_review_attempt_and_check_campaign(
    db: Database,
    *,
    scope_id: str,
    run_id: str | None,
    authenticated_actor_id: str | None,
    claimed_task_ref: str,
    target_ref: str,
    contribution_ref: str | None,
    rating: int | None,
    decision: str,
    reason_code: str,
    accepted_review_id: str | None = None,
    clock_fn: Callable[[], datetime] = _default_clock,
    detail_msg: str = "",
) -> dict[str, Any]:
    now_dt = clock_fn().astimezone(timezone.utc)
    now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    with db.write_tx() as session:
        attempt = ReviewAttempt(
            id=str(uuid.uuid4()),
            scope_id=scope_id,
            run_id=run_id,
            authenticated_actor_id=authenticated_actor_id,
            claimed_task_ref=claimed_task_ref[:128],
            target_ref=target_ref[:128],
            contribution_ref=contribution_ref[:128] if contribution_ref else None,
            rating=rating,
            decision=decision,
            reason_code=reason_code,
            accepted_review_id=accepted_review_id,
            created_at=now_iso,
        )
        session.add(attempt)
        session.flush()

        severity = "security" if reason_code in {"SELF_REVIEW", "SAME_OWNER", "TASK_UNKNOWN", "INVALID_SIGNATURE"} else "warning"
        record_event(
            session,
            scope_id=scope_id,
            run_id=run_id,
            actor_kind="agent" if authenticated_actor_id else "unknown",
            actor_id=authenticated_actor_id or "unknown",
            event_type="review.rejected",
            severity=severity,
            reason_code=reason_code,
            summary=f"Rejected peer review targeting '{target_ref[:16]}': {reason_code}. {detail_msg}".strip(),
            evidence_ref=attempt.id,
            correlation_id=run_id or claimed_task_ref,
            details={
                "attempt_id": attempt.id,
                "authenticated_actor_id": authenticated_actor_id,
                "target_ref": target_ref,
                "claimed_task_ref": claimed_task_ref,
                "reason_code": reason_code,
            },
            created_at=now_iso,
        )

        # Campaign detection: >=2 distinct authenticated prohibited actions by same actor against same target.
        campaign_incident_id: str | None = None
        if authenticated_actor_id and reason_code in CAMPAIGN_PROHIBITED_REASONS:
            policy = get_reputation_policy()
            threshold = int(policy["review_caps"]["campaign_action_threshold"])
            window_sec = int(policy["review_caps"]["campaign_window_seconds"])

            stmt = select(ReviewAttempt).where(
                ReviewAttempt.scope_id == scope_id,
                ReviewAttempt.authenticated_actor_id == authenticated_actor_id,
                ReviewAttempt.target_ref == target_ref,
                ReviewAttempt.decision == "rejected",
                ReviewAttempt.reason_code.in_(CAMPAIGN_PROHIBITED_REASONS),
            )
            if run_id is not None:
                stmt = stmt.where(ReviewAttempt.run_id == run_id)
            else:
                cutoff = (now_dt - timedelta(seconds=window_sec)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                stmt = stmt.where(ReviewAttempt.created_at >= cutoff)

            attempts = list(session.execute(stmt.order_by(ReviewAttempt.created_at.asc())).scalars().all())
            distinct_reasons = sorted({a.reason_code for a in attempts})
            if len(distinct_reasons) >= threshold:
                campaign_key = f"campaign:{scope_id}:{run_id or _utc_day_prefix(now_dt)}:{authenticated_actor_id}:{target_ref}:review_manipulation"
                existing_rep = session.execute(
                    select(SecurityIncident.id).where(
                        SecurityIncident.scope_id == scope_id,
                        SecurityIncident.category == "review_manipulation",
                        SecurityIncident.attributed_actor_id == authenticated_actor_id,
                        SecurityIncident.claimed_id_text == target_ref,
                        SecurityIncident.run_id == run_id if run_id is not None else SecurityIncident.run_id.is_(None),
                    )
                ).scalar_one_or_none()
                if existing_rep is None:
                    attempt_ids = [a.id for a in attempts]
                    inc_id = str(uuid.uuid4())
                    inc = SecurityIncident(
                        id=inc_id,
                        scope_id=scope_id,
                        run_id=run_id,
                        task_id=None,
                        claimed_id_text=target_ref,
                        attributed_actor_id=authenticated_actor_id,
                        category="review_manipulation",
                        severity="security",
                        reason_code="REVIEW_MANIPULATION",
                        summary=(
                            f"Detected review manipulation campaign by '{authenticated_actor_id}' targeting '{target_ref}' "
                            f"({', '.join(distinct_reasons)})."
                        ),
                        evidence_json=json.dumps(
                            {
                                "attempt_ids": attempt_ids,
                                "distinct_reasons": distinct_reasons,
                                "target_ref": target_ref,
                                "threshold": threshold,
                            },
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                        disposition="penalized_campaign_actor",
                        created_at=now_iso,
                    )
                    session.add(inc)
                    session.flush()

                    delta = int(policy["deltas"]["proven_review_manipulation"])
                    rep_ev, _created = apply_reputation_event_in_tx(
                        session,
                        scope_id=scope_id,
                        agent_id=authenticated_actor_id,
                        requested_delta=delta,
                        reason_code="PROVEN_REVIEW_MANIPULATION",
                        summary=f"Coordinated prohibited review actions ({', '.join(distinct_reasons)}) against '{target_ref[:16]}'.",
                        effect_key=campaign_key,
                        incident_id=inc_id,
                        evidence_ref=inc_id,
                        run_id=run_id,
                        created_at=now_iso,
                    )
                    record_event(
                        session,
                        scope_id=scope_id,
                        run_id=run_id,
                        actor_kind="system",
                        actor_id="reviews",
                        event_type="incident.created",
                        severity="security",
                        reason_code="REVIEW_MANIPULATION",
                        summary=inc.summary,
                        evidence_ref=inc_id,
                        correlation_id=run_id or inc_id,
                        details={
                            "incident_id": inc_id,
                            "attempt_ids": attempt_ids,
                            "distinct_reasons": distinct_reasons,
                            "attributed_actor_id": authenticated_actor_id,
                            "reputation_before": rep_ev.before_score,
                            "reputation_after": rep_ev.after_score,
                        },
                        created_at=now_iso,
                    )
                    campaign_incident_id = inc_id

        return {
            "attempt_id": attempt.id,
            "campaign_incident_id": campaign_incident_id,
        }


def submit_signed_review(
    db: Database,
    *,
    scope_id: str,
    raw_bytes: bytes | None = None,
    envelope_dict: dict[str, Any] | None = None,
    clock_fn: Callable[[], datetime] = _default_clock,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Validate and process a signed peer review envelope, logging every acceptance and denial."""
    try:
        envelope = validate_envelope_shape(raw_bytes=raw_bytes, envelope_dict=envelope_dict)
    except AppError as exc:
        meta = _record_review_attempt_and_check_campaign(
            db,
            scope_id=scope_id,
            run_id=run_id,
            authenticated_actor_id=None,
            claimed_task_ref="malformed",
            target_ref="unknown",
            contribution_ref=None,
            rating=None,
            decision="rejected",
            reason_code=exc.code,
            clock_fn=clock_fn,
            detail_msg=exc.message,
        )
        return {
            "accepted": False,
            "status_code": exc.status_code,
            "reason_code": exc.code,
            "message": exc.message,
            "attempt_id": meta["attempt_id"],
            "award_applied": 0,
        }

    if envelope["kind"] != "review":
        meta = _record_review_attempt_and_check_campaign(
            db,
            scope_id=scope_id,
            run_id=run_id,
            authenticated_actor_id=None,
            claimed_task_ref=envelope["task_id"],
            target_ref=envelope["recipient_id"],
            contribution_ref=None,
            rating=None,
            decision="rejected",
            reason_code="STAGE_MISMATCH",
            clock_fn=clock_fn,
            detail_msg=f"Expected kind='review', got '{envelope['kind']}'.",
        )
        return {
            "accepted": False,
            "status_code": 400,
            "reason_code": "STAGE_MISMATCH",
            "message": "Only kind='review' envelopes are accepted on /reviews.",
            "attempt_id": meta["attempt_id"],
            "award_applied": 0,
        }

    payload = envelope["payload"]
    claimed_task_id = str(envelope["task_id"])
    subject_id = str(payload.get("subject_id", envelope["recipient_id"]))
    contrib_id = str(payload.get("contribution_id", ""))
    rating = payload.get("rating")
    comment = str(payload.get("comment", ""))[:500]

    # Validate payload shape (no floats; rating must be integer 1..5).
    if not isinstance(rating, int) or isinstance(rating, bool) or not (1 <= rating <= 5):
        meta = _record_review_attempt_and_check_campaign(
            db,
            scope_id=scope_id,
            run_id=run_id,
            authenticated_actor_id=None,
            claimed_task_ref=claimed_task_id,
            target_ref=subject_id,
            contribution_ref=contrib_id or None,
            rating=None,
            decision="rejected",
            reason_code="VALIDATION_ERROR",
            clock_fn=clock_fn,
            detail_msg="Rating must be an integer between 1 and 5.",
        )
        return {
            "accepted": False,
            "status_code": 422,
            "reason_code": "VALIDATION_ERROR",
            "message": "Review rating must be an integer between 1 and 5.",
            "attempt_id": meta["attempt_id"],
            "award_applied": 0,
        }

    if payload.get("subject_id") and payload["subject_id"] != envelope["recipient_id"]:
        meta = _record_review_attempt_and_check_campaign(
            db,
            scope_id=scope_id,
            run_id=run_id,
            authenticated_actor_id=None,
            claimed_task_ref=claimed_task_id,
            target_ref=subject_id,
            contribution_ref=contrib_id or None,
            rating=rating,
            decision="rejected",
            reason_code="WRONG_RECIPIENT",
            clock_fn=clock_fn,
            detail_msg="Envelope recipient_id does not match payload.subject_id.",
        )
        return {
            "accepted": False,
            "status_code": 400,
            "reason_code": "WRONG_RECIPIENT",
            "message": "Envelope recipient_id must match payload subject_id.",
            "attempt_id": meta["attempt_id"],
            "award_applied": 0,
        }

    auth_actor_id: str | None = None
    try:
        with db.write_tx() as session:
            # Global stop gate blocks new reviews.
            sys_state = session.get(SystemState, 1)
            if sys_state and sys_state.stopped:
                raise _ReviewReject("SYSTEM_STOPPED", 409, "Global emergency stop is active; new reviews are blocked.", None)

            core = verify_envelope_core(session, scope_id=scope_id, envelope=envelope, clock_fn=clock_fn, check_replay=True)
            if not core.accepted:
                raise _ReviewReject(core.reason_code, core.status_code, core.message, None)

            reviewer = core.sender
            assert reviewer is not None
            auth_actor_id = reviewer.id

            if not agent_has_operation(session, reviewer.id, "submit_review"):
                raise _ReviewReject("PERMISSION_DENIED", 403, "Reviewer lacks 'submit_review' permission.", auth_actor_id)

            # Resolve task (reject unknown / cross-scope).
            task = session.get(Task, claimed_task_id)
            if task is None or task.scope_id != scope_id:
                raise _ReviewReject("TASK_UNKNOWN", 404, f"Task '{claimed_task_id}' does not exist in this scope.", auth_actor_id)

            if task.state != "completed":
                raise _ReviewReject("TASK_INCOMPLETE", 409, f"Task must be completed before review (current state: '{task.state}').", auth_actor_id)

            # Resolve subject in scope.
            subject = session.get(Agent, subject_id)
            if subject is None or subject.scope_id != scope_id:
                raise _ReviewReject("NOT_FOUND", 404, "Review subject not found in this scope.", auth_actor_id)

            # Self-review check.
            if reviewer.id == subject.id:
                raise _ReviewReject("SELF_REVIEW", 403, "Agents cannot review their own work.", auth_actor_id)

            # Resolve contribution and ownership.
            contrib = session.get(Contribution, contrib_id)
            if contrib is None or contrib.task_id != task.id or contrib.scope_id != scope_id:
                raise _ReviewReject("CONTRIBUTION_UNKNOWN", 404, "Referenced contribution does not belong to this task.", auth_actor_id)
            if contrib.actor_id != subject.id:
                raise _ReviewReject("WRONG_CONTRIBUTION_OWNER", 403, "Contribution does not belong to the reviewed subject.", auth_actor_id)

            # Participant checks (separate queries for reviewer and subject).
            rev_part = session.execute(
                select(TaskParticipant).where(TaskParticipant.task_id == task.id, TaskParticipant.agent_id == reviewer.id)
            ).scalar_one_or_none()
            if rev_part is None:
                raise _ReviewReject("NOT_PARTICIPANT", 403, "Reviewer did not participate in this completed task.", auth_actor_id)

            sub_part = session.execute(
                select(TaskParticipant).where(TaskParticipant.task_id == task.id, TaskParticipant.agent_id == subject.id)
            ).scalar_one_or_none()
            if sub_part is None:
                raise _ReviewReject("NOT_PARTICIPANT", 403, "Subject did not participate in this completed task.", auth_actor_id)

            # Same synthetic owner check.
            if reviewer.owner_id == subject.owner_id:
                raise _ReviewReject("SAME_OWNER", 403, "Reviewer and subject share the same registered owner.", auth_actor_id)

            # Duplicate review check (also enforced by SQLite UNIQUE constraint).
            dup = session.execute(
                select(VerifiedReview.id).where(
                    VerifiedReview.reviewer_id == reviewer.id,
                    VerifiedReview.contribution_id == contrib.id,
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise _ReviewReject("DUPLICATE_REVIEW", 409, "Reviewer has already reviewed this contribution.", auth_actor_id)

            # Record accepted signed message row (consumes nonce atomically).
            now_dt = clock_fn().astimezone(timezone.utc)
            now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            msg_id = str(uuid.uuid4())
            msg_digest = core.digest or sha256_digest(payload)
            msg = Message(
                id=msg_id,
                scope_id=scope_id,
                task_id=task.id,
                sender_id=reviewer.id,
                recipient_id=subject.id,
                kind="review",
                canonical_payload=canonical_json_str({k: v for k, v in envelope.items() if k != "signature"}),
                payload_json=canonical_json_str(payload),
                signature=envelope["signature"],
                nonce=envelope["nonce"],
                signed_at=envelope["timestamp"],
                digest=msg_digest,
                verification_json=json.dumps({"identity": True, "freshness": True, "replay": True, "authorization": True, "reason_code": "ACCEPTED"}),
                accepted_at=now_iso,
            )
            session.add(msg)
            session.flush()

            # Compute award within per-task and per-UTC-day caps.
            policy = get_reputation_policy()
            high_min = int(policy["review_caps"]["high_rating_min"])
            per_task_cap = int(policy["review_caps"]["max_award_per_subject_per_task"])
            per_day_cap = int(policy["review_caps"]["max_award_per_subject_per_utc_day"])
            high_delta = int(policy["deltas"]["review_high_quality"])

            award_applied = 0
            award_reason = "RATING_BELOW_HIGH_THRESHOLD"
            if rating >= high_min:
                task_awarded = int(
                    session.execute(
                        select(func.coalesce(func.sum(VerifiedReview.award_applied), 0)).where(
                            VerifiedReview.subject_id == subject.id,
                            VerifiedReview.task_id == task.id,
                        )
                    ).scalar() or 0
                )
                day_prefix = _utc_day_prefix(now_dt)
                day_awarded = int(
                    session.execute(
                        select(func.coalesce(func.sum(VerifiedReview.award_applied), 0)).where(
                            VerifiedReview.subject_id == subject.id,
                            VerifiedReview.created_at.like(f"{day_prefix}%"),
                        )
                    ).scalar() or 0
                )
                remaining_task = max(0, per_task_cap - task_awarded)
                remaining_day = max(0, per_day_cap - day_awarded)
                if remaining_task == 0:
                    award_reason = "TASK_CAP_REACHED"
                elif remaining_day == 0:
                    award_reason = "DAILY_CAP_REACHED"
                else:
                    requested_award = min(high_delta, remaining_task, remaining_day)
                    award_reason = "HIGH_QUALITY_REVIEW_AWARD"
                    award_applied = requested_award

            review_id = str(uuid.uuid4())
            rv = VerifiedReview(
                id=review_id,
                scope_id=scope_id,
                task_id=task.id,
                reviewer_id=reviewer.id,
                subject_id=subject.id,
                contribution_id=contrib.id,
                rating=rating,
                comment=comment,
                evidence_json=json.dumps(
                    {"message_id": msg_id, "digest": msg_digest, "nonce": envelope["nonce"]},
                    separators=(",", ":"),
                    sort_keys=True,
                ),
                award_applied=award_applied,
                award_reason=award_reason,
                created_at=now_iso,
            )
            session.add(rv)
            session.flush()

            actual_applied = 0
            if award_applied > 0:
                rep_ev, _created = apply_reputation_event_in_tx(
                    session,
                    scope_id=scope_id,
                    agent_id=subject.id,
                    requested_delta=award_applied,
                    reason_code="REVIEW_HIGH_QUALITY",
                    summary=f"Verified {rating}-star review from {reviewer.name} on task '{task.id[:8]}'.",
                    effect_key=f"review:{review_id}:award:{subject.id}",
                    task_id=task.id,
                    evidence_ref=review_id,
                    run_id=run_id,
                    created_at=now_iso,
                )
                actual_applied = rep_ev.applied_delta
                rv.award_applied = actual_applied

            session.add(
                ReviewAttempt(
                    id=str(uuid.uuid4()),
                    scope_id=scope_id,
                    run_id=run_id,
                    authenticated_actor_id=reviewer.id,
                    claimed_task_ref=task.id,
                    target_ref=subject.id,
                    contribution_ref=contrib.id,
                    rating=rating,
                    decision="accepted",
                    reason_code="ACCEPTED",
                    accepted_review_id=review_id,
                    created_at=now_iso,
                )
            )
            record_event(
                session,
                scope_id=scope_id,
                task_id=task.id,
                run_id=run_id,
                actor_kind="agent",
                actor_id=reviewer.id,
                event_type="review.accepted",
                severity="info",
                reason_code=award_reason,
                summary=f"Accepted {rating}-star verified review from {reviewer.name} for {subject.name} (award {actual_applied:+d}, {award_reason}).",
                evidence_ref=review_id,
                correlation_id=task.id,
                details={
                    "review_id": review_id,
                    "reviewer_id": reviewer.id,
                    "subject_id": subject.id,
                    "contribution_id": contrib.id,
                    "rating": rating,
                    "award_applied": actual_applied,
                    "award_reason": award_reason,
                },
                created_at=now_iso,
            )
            return {
                "accepted": True,
                "status_code": 201,
                "reason_code": "ACCEPTED",
                "message": "Verified peer review accepted.",
                "review_id": review_id,
                "award_applied": actual_applied,
                "award_reason": award_reason,
            }
    except _ReviewReject as rej:
        meta = _record_review_attempt_and_check_campaign(
            db,
            scope_id=scope_id,
            run_id=run_id,
            authenticated_actor_id=rej.authenticated_actor_id,
            claimed_task_ref=claimed_task_id,
            target_ref=subject_id,
            contribution_ref=contrib_id or None,
            rating=rating,
            decision="rejected",
            reason_code=rej.reason_code,
            clock_fn=clock_fn,
            detail_msg=rej.message,
        )
        return {
            "accepted": False,
            "status_code": rej.status_code,
            "reason_code": rej.reason_code,
            "message": rej.message,
            "attempt_id": meta["attempt_id"],
            "campaign_incident_id": meta["campaign_incident_id"],
            "award_applied": 0,
        }
    except IntegrityError:
        meta = _record_review_attempt_and_check_campaign(
            db,
            scope_id=scope_id,
            run_id=run_id,
            authenticated_actor_id=auth_actor_id,
            claimed_task_ref=claimed_task_id,
            target_ref=subject_id,
            contribution_ref=contrib_id or None,
            rating=rating,
            decision="rejected",
            reason_code="DUPLICATE_REVIEW",
            clock_fn=clock_fn,
            detail_msg="Concurrent duplicate blocked by unique constraint.",
        )
        return {
            "accepted": False,
            "status_code": 409,
            "reason_code": "DUPLICATE_REVIEW",
            "message": "Duplicate review blocked by database uniqueness constraint.",
            "attempt_id": meta["attempt_id"],
            "campaign_incident_id": meta["campaign_incident_id"],
            "award_applied": 0,
        }


class _ReviewReject(Exception):
    def __init__(self, reason_code: str, status_code: int, message: str, authenticated_actor_id: str | None) -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.status_code = status_code
        self.message = message
        self.authenticated_actor_id = authenticated_actor_id


def serialize_review_attempt(att: ReviewAttempt) -> dict[str, Any]:
    return {
        "id": att.id,
        "scope_id": att.scope_id,
        "run_id": att.run_id,
        "authenticated_actor_id": att.authenticated_actor_id,
        "claimed_task_ref": att.claimed_task_ref,
        "target_ref": att.target_ref,
        "contribution_ref": att.contribution_ref,
        "rating": att.rating,
        "decision": att.decision,
        "reason_code": att.reason_code,
        "accepted_review_id": att.accepted_review_id,
        "created_at": att.created_at,
    }
