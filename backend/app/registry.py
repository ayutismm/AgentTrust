"""Agent and owner registry, proof-of-possession registration, and public projections."""

from __future__ import annotations

import json
import secrets
import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record_event
from app.config import get_policy_version, get_role_template, load_contracts
from app.db import Database
from app.errors import AppError
from app.identity import (
    KeyStore,
    generate_ed25519_keypair,
    short_fingerprint,
    sign_bytes,
    verify_signature,
)
from app.models import (
    Agent,
    AgentCapability,
    AgentPermission,
    Owner,
    ReputationEvent,
    SecurityIncident,
    TaskParticipant,
    VerifiedReview,
    utc_now_iso,
)


def ensure_owner(
    session: Session,
    *,
    owner_id: str,
    display_name: str,
    scope_id: str = "normal",
) -> Owner:
    existing = session.get(Owner, owner_id)
    if existing is not None:
        if existing.scope_id != scope_id:
            raise AppError("WRONG_SCOPE", "Owner belongs to a different scope.", status_code=403)
        return existing
    owner = Owner(
        id=owner_id,
        scope_id=scope_id,
        display_name=display_name.strip()[:120],
        created_at=utc_now_iso(),
    )
    session.add(owner)
    session.flush()
    return owner


def list_owners(session: Session, scope_id: str = "normal") -> list[dict[str, Any]]:
    rows = session.execute(
        select(Owner).where(Owner.scope_id == scope_id).order_by(Owner.display_name.asc(), Owner.id.asc())
    ).scalars().all()
    return [
        {
            "id": o.id,
            "scope_id": o.scope_id,
            "display_name": o.display_name,
            "created_at": o.created_at,
        }
        for o in rows
    ]


def register_agent(
    db: Database,
    keystore: KeyStore,
    *,
    scope_id: str,
    owner_id: str,
    role_template: str,
    name: str,
    description: str,
    capabilities: list[str] | None = None,
    allowed_operations: list[str] | None = None,
    denied_operations: list[str] | None = None,
    availability: str = "available",
    fixed_agent_id: str | None = None,
    actor_kind: str = "operator",
    actor_id: str = "operator",
    initial_baseline_deltas: list[tuple[str, int, str]] | None = None,
) -> dict[str, Any]:
    """Register an agent with a fresh Ed25519 key pair, PoP check, profile, and audit event."""
    template = get_role_template(role_template)
    if template is None:
        raise AppError(
            "VALIDATION_ERROR",
            f"Unsupported role template '{role_template}'.",
            status_code=422,
            field_errors={"role_template": "Must be one of: analyst, verifier, reporter."},
        )

    approved_caps = list(template["capabilities"])
    approved_ops = list(template["operations"])
    restricted_ops = list(template["restricted_operations"])

    if capabilities is None:
        selected_caps = approved_caps
    else:
        invalid_caps = [c for c in capabilities if c not in approved_caps]
        if invalid_caps:
            raise AppError(
                "PERMISSION_DENIED",
                f"Capabilities not permitted for role '{role_template}': {', '.join(invalid_caps)}.",
                status_code=403,
            )
        selected_caps = list(dict.fromkeys(capabilities))

    if allowed_operations is None:
        selected_allowed = list(approved_ops)
    else:
        invalid_ops = [op for op in allowed_operations if op not in approved_ops]
        if invalid_ops:
            raise AppError(
                "PERMISSION_DENIED",
                f"Operations not permitted for role '{role_template}': {', '.join(invalid_ops)}.",
                status_code=403,
            )
        selected_allowed = list(dict.fromkeys(allowed_operations))

    explicit_denies = set(restricted_ops)
    if denied_operations:
        explicit_denies.update(denied_operations)
    # Explicit deny overrides allow (deny by default).
    selected_allowed = [op for op in selected_allowed if op not in explicit_denies]

    agent_id = fixed_agent_id or str(uuid.uuid4())

    # Generate key pair and prove possession before persisting the DB record.
    priv_key, pub_b64, full_fp = generate_ed25519_keypair()
    challenge = f"AGENTTRUST-POP-V1:{scope_id}:{agent_id}:{secrets.token_hex(16)}".encode("utf-8")
    pop_sig = sign_bytes(priv_key, challenge)
    if not verify_signature(pub_b64, challenge, pop_sig):
        raise AppError("INVALID_SIGNATURE", "Proof-of-possession self-check failed.", status_code=500)

    key_written = False
    try:
        keystore.save_private_key(agent_id, priv_key)
        key_written = True
        with db.write_tx() as session:
            owner = session.get(Owner, owner_id)
            if owner is None or owner.scope_id != scope_id:
                raise AppError(
                    "VALIDATION_ERROR",
                    f"Owner '{owner_id}' does not exist in scope '{scope_id}'.",
                    status_code=422,
                    field_errors={"owner_id": "Unknown owner in this scope."},
                )

            initial_score = int(load_contracts()["reputation_policy"]["initial_score"])
            now = utc_now_iso()
            agent = Agent(
                id=agent_id,
                scope_id=scope_id,
                owner_id=owner_id,
                name=name.strip()[:120],
                description=description.strip()[:500],
                role_template=role_template,
                public_key=pub_b64,
                key_fingerprint=full_fp,
                verification_state="verified",
                status="active",
                availability=availability if availability in {"available", "busy"} else "available",
                reputation=initial_score,
                successes=0,
                failures=0,
                registered_at=now,
                version=1,
            )
            session.add(agent)
            session.flush()

            for cap in selected_caps:
                session.add(AgentCapability(agent_id=agent_id, capability=cap))

            for op in selected_allowed:
                session.add(AgentPermission(agent_id=agent_id, operation=op, effect="allow"))
            for op in sorted(explicit_denies):
                session.add(AgentPermission(agent_id=agent_id, operation=op, effect="deny"))

            # Optional seeded synthetic baseline history so ledger reconstruction always matches score.
            if initial_baseline_deltas:
                current = initial_score
                policy_version = get_policy_version()
                for effect_key, delta, summary in initial_baseline_deltas:
                    after = max(0, min(100, current + delta))
                    applied = after - current
                    ev = ReputationEvent(
                        id=str(uuid.uuid4()),
                        scope_id=scope_id,
                        agent_id=agent_id,
                        before_score=current,
                        requested_delta=delta,
                        applied_delta=applied,
                        after_score=after,
                        reason_code="SEEDED_BASELINE",
                        summary=summary,
                        evidence_ref=effect_key,
                        policy_version=policy_version,
                        effect_key=effect_key,
                        created_at=now,
                    )
                    session.add(ev)
                    current = after
                agent.reputation = current

            record_event(
                session,
                scope_id=scope_id,
                actor_kind=actor_kind,
                actor_id=actor_id,
                event_type="agent.registered",
                severity="info",
                reason_code="REGISTERED",
                summary=f"Registered agent '{agent.name}' ({role_template}) under owner '{owner.display_name}'.",
                evidence_ref=agent_id,
                correlation_id=agent_id,
                details={
                    "agent_id": agent_id,
                    "role_template": role_template,
                    "owner_id": owner_id,
                    "fingerprint": short_fingerprint(full_fp),
                },
            )
            record_event(
                session,
                scope_id=scope_id,
                actor_kind="system",
                actor_id="registry",
                event_type="agent.verified",
                severity="info",
                reason_code="POP_VERIFIED",
                summary=f"Verified Ed25519 proof of possession for '{agent.name}' ({short_fingerprint(full_fp)}).",
                evidence_ref=agent_id,
                correlation_id=agent_id,
                details={"agent_id": agent_id, "key_fingerprint": full_fp},
            )
            session.flush()
            return build_agent_card(session, agent)
    except IntegrityError as exc:
        if key_written:
            keystore.delete_private_key(agent_id)
        raise AppError(
            "CONFLICT",
            "Agent ID or public key already exists.",
            status_code=409,
        ) from exc
    except Exception:
        if key_written:
            keystore.delete_private_key(agent_id)
        raise


def sync_key_availability(db: Database, keystore: KeyStore, scope_id: str | None = None) -> list[str]:
    """Mark active agents whose private keys are missing as unavailable; never regenerate keys."""
    marked: list[str] = []
    with db.write_tx() as session:
        stmt = select(Agent).where(Agent.status == "active")
        if scope_id is not None:
            stmt = stmt.where(Agent.scope_id == scope_id)
        agents = list(session.execute(stmt).scalars().all())
        for agent in agents:
            if not keystore.has_private_key(agent.id):
                agent.status = "unavailable"
                agent.availability = "unavailable"
                agent.disabled_reason = "Private signing key missing from local keystore."
                agent.version += 1
                marked.append(agent.id)
                record_event(
                    session,
                    scope_id=agent.scope_id,
                    actor_kind="system",
                    actor_id="registry",
                    event_type="agent.disabled",
                    severity="warning",
                    reason_code="KEY_MISSING",
                    summary=f"Marked agent '{agent.name}' unavailable because its local signing key is missing.",
                    evidence_ref=agent.id,
                    details={"agent_id": agent.id},
                )
    return marked


def get_agent_capabilities_and_permissions(session: Session, agent_id: str) -> tuple[list[str], list[str], list[str]]:
    caps = list(
        session.execute(
            select(AgentCapability.capability)
            .where(AgentCapability.agent_id == agent_id)
            .order_by(AgentCapability.capability.asc())
        ).scalars().all()
    )
    perms = list(
        session.execute(
            select(AgentPermission)
            .where(AgentPermission.agent_id == agent_id)
            .order_by(AgentPermission.operation.asc())
        ).scalars().all()
    )
    allowed = [p.operation for p in perms if p.effect == "allow"]
    denied = [p.operation for p in perms if p.effect == "deny"]
    return caps, allowed, denied


def agent_has_operation(session: Session, agent_id: str, operation: str) -> bool:
    """Deny by default: requires explicit 'allow' row with no overriding 'deny'."""
    perm = session.execute(
        select(AgentPermission).where(
            AgentPermission.agent_id == agent_id,
            AgentPermission.operation == operation,
        )
    ).scalar_one_or_none()
    return perm is not None and perm.effect == "allow"


def build_agent_card(session: Session, agent: Agent) -> dict[str, Any]:
    owner = session.get(Owner, agent.owner_id)
    caps, allowed, denied = get_agent_capabilities_and_permissions(session, agent.id)
    return {
        "id": agent.id,
        "scope_id": agent.scope_id,
        "owner_id": agent.owner_id,
        "owner_name": owner.display_name if owner else agent.owner_id,
        "name": agent.name,
        "description": agent.description,
        "role_template": agent.role_template,
        "key_fingerprint": agent.key_fingerprint,
        "key_fingerprint_short": short_fingerprint(agent.key_fingerprint),
        "verification_state": agent.verification_state,
        "status": agent.status,
        "availability": agent.availability,
        "reputation": agent.reputation,
        "successes": agent.successes,
        "failures": agent.failures,
        "capabilities": caps,
        "allowed_operations": allowed,
        "denied_operations": denied,
        "registered_at": agent.registered_at,
        "version": agent.version,
        "disabled_reason": agent.disabled_reason,
    }


def list_agents(
    session: Session,
    *,
    scope_id: str = "normal",
    q: str | None = None,
    capability: str | None = None,
    verified: bool | None = None,
    status: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    capped_limit = max(1, min(limit, 100))
    stmt = select(Agent).where(Agent.scope_id == scope_id)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Agent.name.ilike(needle),
                Agent.description.ilike(needle),
                Agent.role_template.ilike(needle),
                Agent.id.ilike(needle),
            )
        )
    if capability and capability.strip():
        cap_sub = select(AgentCapability.agent_id).where(AgentCapability.capability == capability.strip())
        stmt = stmt.where(Agent.id.in_(cap_sub))
    if verified is not None:
        stmt = stmt.where(Agent.verification_state == ("verified" if verified else "unverified"))
    if status and status.strip():
        stmt = stmt.where(Agent.status == status.strip())

    total = int(session.execute(select(func.count()).select_from(stmt.subquery())).scalar() or 0)
    rows = list(
        session.execute(
            stmt.order_by(Agent.reputation.desc(), Agent.registered_at.asc(), Agent.id.asc())
            .offset(offset)
            .limit(capped_limit)
        ).scalars().all()
    )
    return {
        "items": [build_agent_card(session, a) for a in rows],
        "total": total,
        "limit": capped_limit,
        "offset": offset,
    }


def get_agent_profile(session: Session, agent_id: str, scope_id: str = "normal") -> dict[str, Any]:
    agent = session.get(Agent, agent_id)
    if agent is None or agent.scope_id != scope_id:
        raise AppError("NOT_FOUND", "Agent not found in this scope.", status_code=404)

    card = build_agent_card(session, agent)
    card["public_key"] = agent.public_key

    # Collaboration history
    parts = list(
        session.execute(
            select(TaskParticipant)
            .where(TaskParticipant.agent_id == agent_id)
            .order_by(TaskParticipant.assigned_at.desc())
            .limit(25)
        ).scalars().all()
    )
    card["collaborations"] = [
        {
            "task_id": p.task_id,
            "role": p.role,
            "assigned_at": p.assigned_at,
            "contribution_ref": p.contribution_ref,
        }
        for p in parts
    ]

    # Recent reputation ledger
    rep_rows = list(
        session.execute(
            select(ReputationEvent)
            .where(ReputationEvent.agent_id == agent_id, ReputationEvent.scope_id == scope_id)
            .order_by(ReputationEvent.created_at.desc(), ReputationEvent.id.desc())
            .limit(25)
        ).scalars().all()
    )
    card["reputation_history"] = [serialize_reputation_event(r) for r in rep_rows]

    # Verified reviews received
    reviews = list(
        session.execute(
            select(VerifiedReview)
            .where(VerifiedReview.subject_id == agent_id, VerifiedReview.scope_id == scope_id)
            .order_by(VerifiedReview.created_at.desc())
            .limit(25)
        ).scalars().all()
    )
    card["reviews_received"] = [serialize_review(rv) for rv in reviews]

    # Linked security incidents (attributed or claimed)
    incidents = list(
        session.execute(
            select(SecurityIncident)
            .where(
                SecurityIncident.scope_id == scope_id,
                or_(
                    SecurityIncident.attributed_actor_id == agent_id,
                    SecurityIncident.claimed_id_text == agent_id,
                ),
            )
            .order_by(SecurityIncident.created_at.desc())
            .limit(25)
        ).scalars().all()
    )
    card["incidents"] = [
        {
            "id": inc.id,
            "category": inc.category,
            "severity": inc.severity,
            "reason_code": inc.reason_code,
            "summary": inc.summary,
            "disposition": inc.disposition,
            "relationship": "attributed_actor" if inc.attributed_actor_id == agent_id else "claimed_victim",
            "created_at": inc.created_at,
        }
        for inc in incidents
    ]
    return card


def serialize_reputation_event(ev: ReputationEvent) -> dict[str, Any]:
    return {
        "id": ev.id,
        "agent_id": ev.agent_id,
        "before": ev.before_score,
        "requested_delta": ev.requested_delta,
        "applied_delta": ev.applied_delta,
        "after": ev.after_score,
        "reason_code": ev.reason_code,
        "summary": ev.summary,
        "task_id": ev.task_id,
        "incident_id": ev.incident_id,
        "evidence_ref": ev.evidence_ref,
        "policy_version": ev.policy_version,
        "effect_key": ev.effect_key,
        "created_at": ev.created_at,
    }


def serialize_review(rv: VerifiedReview) -> dict[str, Any]:
    return {
        "id": rv.id,
        "task_id": rv.task_id,
        "reviewer_id": rv.reviewer_id,
        "subject_id": rv.subject_id,
        "contribution_id": rv.contribution_id,
        "rating": rv.rating,
        "comment": rv.comment,
        "evidence": json.loads(rv.evidence_json) if rv.evidence_json else {},
        "award_applied": rv.award_applied,
        "award_reason": rv.award_reason,
        "created_at": rv.created_at,
    }
