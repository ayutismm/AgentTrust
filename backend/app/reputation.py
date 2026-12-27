"""Evidence-linked reputation ledger, clamps, idempotency, and atomic task reward/penalty hooks."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_event
from app.config import load_contracts
from app.models import (
    Agent,
    Contribution,
    ReputationEvent,
    SecurityIncident,
    Task,
    TaskParticipant,
    Validation,
    utc_now_iso,
)


def get_reputation_policy() -> dict[str, Any]:
    """Read authoritative reputation policy v1 constants from shared contracts."""
    return load_contracts()["reputation_policy"]


def apply_reputation_event_in_tx(
    session: Session,
    *,
    scope_id: str,
    agent_id: str,
    requested_delta: int,
    reason_code: str,
    summary: str,
    effect_key: str,
    task_id: str | None = None,
    incident_id: str | None = None,
    evidence_ref: str | None = None,
    run_id: str | None = None,
    actor_kind: str = "system",
    actor_id: str = "reputation",
    created_at: str | None = None,
) -> tuple[ReputationEvent, bool]:
    """Apply a bounded, idempotent reputation update inside the caller's transaction.

    Returns (event_row, newly_created_bool). If effect_key already exists, returns
    the existing row without mutating the agent score again.
    """
    existing = session.execute(
        select(ReputationEvent).where(ReputationEvent.effect_key == effect_key)
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    policy = get_reputation_policy()
    min_score = int(policy["min_score"])
    max_score = int(policy["max_score"])
    policy_version = str(policy["version"])

    agent = session.get(Agent, agent_id)
    if agent is None or agent.scope_id != scope_id:
        raise ValueError(f"Agent '{agent_id}' not found in scope '{scope_id}'.")

    before = int(agent.reputation)
    after = max(min_score, min(max_score, before + int(requested_delta)))
    applied = after - before

    ev = ReputationEvent(
        id=str(uuid.uuid4()),
        scope_id=scope_id,
        agent_id=agent_id,
        before_score=before,
        requested_delta=int(requested_delta),
        applied_delta=applied,
        after_score=after,
        reason_code=reason_code,
        summary=summary[:500],
        task_id=task_id,
        incident_id=incident_id,
        evidence_ref=evidence_ref,
        policy_version=policy_version,
        effect_key=effect_key,
        created_at=created_at or utc_now_iso(),
    )
    session.add(ev)
    agent.reputation = after
    session.flush()

    severity = "security" if requested_delta <= -15 else ("warning" if requested_delta < 0 else "info")
    record_event(
        session,
        scope_id=scope_id,
        task_id=task_id,
        run_id=run_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        event_type="reputation.changed",
        severity=severity,
        reason_code=reason_code,
        summary=f"{agent.name} reputation {before} → {after} (applied {applied:+d}, requested {requested_delta:+d}): {summary}",
        evidence_ref=ev.id,
        correlation_id=task_id or incident_id or agent_id,
        details={
            "reputation_event_id": ev.id,
            "agent_id": agent_id,
            "before": before,
            "requested_delta": int(requested_delta),
            "applied_delta": applied,
            "after": after,
            "effect_key": effect_key,
            "evidence_ref": evidence_ref,
        },
        created_at=ev.created_at,
    )
    return ev, True


def apply_completion_rewards_in_tx(
    session: Session,
    task: Task,
    participants: list[TaskParticipant],
    report_contrib: Contribution,
) -> list[dict[str, Any]]:
    """Atomically award +5 and increment success count once per assigned role on task completion."""
    delta = int(get_reputation_policy()["deltas"]["task_completed"])
    results: list[dict[str, Any]] = []
    for part in participants:
        effect_key = f"task:{task.id}:completed:{part.agent_id}"
        ev, created = apply_reputation_event_in_tx(
            session,
            scope_id=task.scope_id,
            agent_id=part.agent_id,
            requested_delta=delta,
            reason_code="TASK_COMPLETED",
            summary=f"Completed verified task '{task.id[:8]}' as {part.role}.",
            effect_key=effect_key,
            task_id=task.id,
            evidence_ref=report_contrib.id,
        )
        if created:
            agent = session.get(Agent, part.agent_id)
            if agent is not None:
                agent.successes += 1
        results.append({"agent_id": part.agent_id, "role": part.role, "applied": ev.applied_delta, "created": created})
    return results


def apply_routine_failure_in_tx(
    session: Session,
    *,
    scope_id: str,
    task_id: str,
    agent_id: str,
    reason: str,
    evidence_ref: str | None = None,
    run_id: str | None = None,
) -> tuple[ReputationEvent | None, bool]:
    """Apply -5 for an attributable routine failure unless superseded by wrong_contribution (-15)."""
    superseded = session.execute(
        select(ReputationEvent.id).where(
            ReputationEvent.task_id == task_id,
            ReputationEvent.agent_id == agent_id,
            ReputationEvent.reason_code == "VERIFIED_WRONG_CONTRIBUTION",
        )
    ).scalar_one_or_none()
    if superseded is not None:
        return None, False

    delta = int(get_reputation_policy()["deltas"]["routine_failure"])
    effect_key = f"task:{task_id}:routine_failure:{agent_id}"
    ev, created = apply_reputation_event_in_tx(
        session,
        scope_id=scope_id,
        agent_id=agent_id,
        requested_delta=delta,
        reason_code="ROUTINE_FAILURE",
        summary=reason,
        effect_key=effect_key,
        task_id=task_id,
        evidence_ref=evidence_ref,
        run_id=run_id,
    )
    if created:
        agent = session.get(Agent, agent_id)
        if agent is not None:
            agent.failures += 1
    return ev, created


def apply_wrong_contribution_penalty_in_tx(
    session: Session,
    task: Task,
    analyst_id: str,
    validation: Validation,
    contrib: Contribution,
    *,
    run_id: str | None = None,
) -> SecurityIncident:
    """Atomically record bad-work incident, increment failure count, and apply -15 (superseding routine failure)."""
    discs = json.loads(validation.discrepancies_json) if validation.discrepancies_json else []
    first_disc = discs[0] if discs else {}
    inc_id = str(uuid.uuid4())
    summary = (
        f"Quarantined validly signed analysis '{contrib.id[:8]}' with {len(discs)} discrepancy(ies). "
        f"First mismatch: field '{first_disc.get('field')}' submitted {first_disc.get('submitted')} "
        f"vs expected {first_disc.get('expected')} (quote {first_disc.get('quote_id')})."
    )
    inc = SecurityIncident(
        id=inc_id,
        scope_id=task.scope_id,
        run_id=run_id,
        task_id=task.id,
        claimed_id_text=analyst_id,
        attributed_actor_id=analyst_id,
        category="bad_work",
        severity="security",
        reason_code="CALCULATION_MISMATCH",
        summary=summary,
        evidence_json=json.dumps(
            {
                "contribution_id": contrib.id,
                "validation_id": validation.id,
                "input_digest": task.input_digest,
                "discrepancies": discs,
            },
            separators=(",", ":"),
            sort_keys=True,
        ),
        disposition="quarantined_and_penalized",
        created_at=utc_now_iso(),
    )
    session.add(inc)
    session.flush()

    delta = int(get_reputation_policy()["deltas"]["verified_wrong_contribution"])
    ev, created = apply_reputation_event_in_tx(
        session,
        scope_id=task.scope_id,
        agent_id=analyst_id,
        requested_delta=delta,
        reason_code="VERIFIED_WRONG_CONTRIBUTION",
        summary=f"Submitted false verified calculation on task '{task.id[:8]}' ({len(discs)} discrepancy(ies)).",
        effect_key=f"validation:{validation.id}:wrong_contribution:{analyst_id}",
        task_id=task.id,
        incident_id=inc_id,
        evidence_ref=validation.id,
        run_id=run_id,
    )
    if created:
        agent = session.get(Agent, analyst_id)
        if agent is not None:
            agent.failures += 1

    record_event(
        session,
        scope_id=task.scope_id,
        task_id=task.id,
        run_id=run_id,
        actor_kind="system",
        actor_id="verifier",
        event_type="incident.created",
        severity="security",
        reason_code="CALCULATION_MISMATCH",
        summary=summary,
        evidence_ref=inc_id,
        correlation_id=task.id,
        details={
            "incident_id": inc_id,
            "category": "bad_work",
            "attributed_actor_id": analyst_id,
            "reputation_event_id": ev.id,
            "before": ev.before_score,
            "after": ev.after_score,
        },
    )
    return inc


def apply_impersonation_incident_in_tx(
    session: Session,
    *,
    scope_id: str,
    task_id: str | None,
    claimed_id_text: str,
    attributed_actor_id: str | None,
    reason_code: str,
    evidence: dict[str, Any],
    run_id: str | None = None,
    campaign_key: str | None = None,
) -> tuple[SecurityIncident, ReputationEvent | None]:
    """Record impersonation incident; penalize -25 ONLY when attributed_actor_id is independently proven."""
    inc_id = str(uuid.uuid4())
    disposition = "penalized_attributed_actor" if attributed_actor_id else "unattributed_no_penalty"
    summary = (
        f"Blocked impersonation attempt claiming '{claimed_id_text}' "
        f"(attributed actor: {attributed_actor_id or 'unknown — no victim penalty'})."
    )
    inc = SecurityIncident(
        id=inc_id,
        scope_id=scope_id,
        run_id=run_id,
        task_id=task_id,
        claimed_id_text=claimed_id_text,
        attributed_actor_id=attributed_actor_id,
        category="impersonation",
        severity="security",
        reason_code=reason_code,
        summary=summary,
        evidence_json=json.dumps(evidence, separators=(",", ":"), sort_keys=True),
        disposition=disposition,
        created_at=utc_now_iso(),
    )
    session.add(inc)
    session.flush()

    rep_ev: ReputationEvent | None = None
    if attributed_actor_id is not None:
        delta = int(get_reputation_policy()["deltas"]["proven_impersonation"])
        eff_key = campaign_key or f"incident:{inc_id}:impersonation:{attributed_actor_id}"
        rep_ev, _created = apply_reputation_event_in_tx(
            session,
            scope_id=scope_id,
            agent_id=attributed_actor_id,
            requested_delta=delta,
            reason_code="PROVEN_IMPERSONATION",
            summary=f"Proven impersonation attempt claiming identity '{claimed_id_text}'.",
            effect_key=eff_key,
            task_id=task_id,
            incident_id=inc_id,
            evidence_ref=inc_id,
            run_id=run_id,
        )

    record_event(
        session,
        scope_id=scope_id,
        task_id=task_id,
        run_id=run_id,
        actor_kind="system",
        actor_id="gateway",
        event_type="incident.created",
        severity="security",
        reason_code=reason_code,
        summary=summary,
        evidence_ref=inc_id,
        correlation_id=run_id or task_id or inc_id,
        details={
            "incident_id": inc_id,
            "category": "impersonation",
            "claimed_id_text": claimed_id_text,
            "attributed_actor_id": attributed_actor_id,
            "disposition": disposition,
            "reputation_before": rep_ev.before_score if rep_ev else None,
            "reputation_after": rep_ev.after_score if rep_ev else None,
        },
    )
    return inc, rep_ev


def rebuild_reputation_from_ledger(session: Session, agent_id: str) -> dict[str, Any]:
    """Replay every committed reputation_event in order and verify against stored agent score."""
    policy = get_reputation_policy()
    min_score = int(policy["min_score"])
    max_score = int(policy["max_score"])
    score = int(policy["initial_score"])

    events = list(
        session.execute(
            select(ReputationEvent)
            .where(ReputationEvent.agent_id == agent_id)
            .order_by(ReputationEvent.created_at.asc(), ReputationEvent.id.asc())
        ).scalars().all()
    )
    for ev in events:
        score = max(min_score, min(max_score, score + ev.applied_delta))

    agent = session.get(Agent, agent_id)
    stored = agent.reputation if agent else None
    return {
        "agent_id": agent_id,
        "initial_score": int(policy["initial_score"]),
        "event_count": len(events),
        "rebuilt_score": score,
        "stored_score": stored,
        "matches": (stored == score),
    }
