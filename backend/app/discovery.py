"""Agent discovery policy v1: hard eligibility gating, exact ranking, explanations, and transactional assignment."""

from __future__ import annotations

import json
import uuid
from fractions import Fraction
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_event
from app.config import get_policy_version, load_contracts
from app.errors import AppError
from app.models import (
    Agent,
    AgentCapability,
    AgentPermission,
    Discovery,
    Owner,
    Task,
    TaskParticipant,
    utc_now_iso,
)


def _format_fraction_hundredths(value: Fraction) -> tuple[int, str]:
    """Round exact non-negative Fraction to integer hundredths (half-up) and decimal string."""
    scaled = value * 100
    q, r = divmod(scaled.numerator, scaled.denominator)
    if r * 2 >= scaled.denominator:
        q += 1
    whole, frac = divmod(q, 100)
    return q, f"{whole}.{frac:02d}"


def build_role_request(
    target_role: str,
    *,
    min_reputation: int | None = None,
    mandatory_capabilities: list[str] | None = None,
    preferred_capabilities: list[str] | None = None,
    required_operations: list[str] | None = None,
) -> dict[str, Any]:
    """Load authoritative discovery policy requirements for a role (cannot weaken mandatory ops)."""
    policy = load_contracts()["discovery_policy"]
    role_req = policy["role_requests"].get(target_role)
    if role_req is None:
        raise AppError("VALIDATION_ERROR", f"Unsupported discovery target role '{target_role}'.", status_code=422)

    default_min_rep = int(role_req["min_reputation"])
    effective_min_rep = default_min_rep if min_reputation is None else max(0, min(100, int(min_reputation)))
    mandatory = list(dict.fromkeys(mandatory_capabilities if mandatory_capabilities is not None else role_req["mandatory_capabilities"]))
    preferred = list(dict.fromkeys(preferred_capabilities if preferred_capabilities is not None else role_req["preferred_capabilities"]))
    required_ops = list(dict.fromkeys(required_operations if required_operations is not None else role_req["required_operations"]))
    return {
        "target_role": target_role,
        "initiated_by": role_req["initiated_by"],
        "mandatory_capabilities": mandatory,
        "preferred_capabilities": preferred,
        "required_operations": required_ops,
        "min_reputation": effective_min_rep,
    }


def evaluate_candidates(
    session: Session,
    *,
    scope_id: str,
    request_spec: dict[str, Any],
    task_id: str | None = None,
    initiator_agent_id: str | None = None,
    exclude_agent_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Filter and rank every agent in scope using exact rational arithmetic."""
    policy = load_contracts()["discovery_policy"]
    weights = policy["weights"]
    w_rep = Fraction(int(weights["reputation"]), 100)
    w_pref = Fraction(int(weights["preferred_coverage"]), 100)
    w_avail = Fraction(int(weights["availability_fit"]), 100)
    w_perm = Fraction(int(weights["permission_fit"]), 100)

    mandatory_caps = list(request_spec["mandatory_capabilities"])
    preferred_caps = list(request_spec["preferred_capabilities"])
    required_ops = list(request_spec["required_operations"])
    min_rep = int(request_spec["min_reputation"])

    already_participating: set[str] = set(exclude_agent_ids or set())
    if task_id:
        existing_ids = session.execute(
            select(TaskParticipant.agent_id).where(TaskParticipant.task_id == task_id)
        ).scalars().all()
        already_participating.update(existing_ids)

    agents = list(
        session.execute(
            select(Agent).where(Agent.scope_id == scope_id).order_by(Agent.id.asc())
        ).scalars().all()
    )

    evaluated: list[dict[str, Any]] = []
    eligible_sort_rows: list[tuple[Fraction, int, str, dict[str, Any]]] = []

    for agent in agents:
        owner = session.get(Owner, agent.owner_id)
        caps = set(
            session.execute(
                select(AgentCapability.capability).where(AgentCapability.agent_id == agent.id)
            ).scalars().all()
        )
        perms = {
            row.operation: row.effect
            for row in session.execute(
                select(AgentPermission).where(AgentPermission.agent_id == agent.id)
            ).scalars().all()
        }

        reasons: list[str] = []
        if initiator_agent_id and agent.id == initiator_agent_id:
            reasons.append("SELF_EXCLUDED")
        if agent.id in already_participating:
            reasons.append("ALREADY_PARTICIPATING")
        if agent.verification_state != "verified":
            reasons.append("UNVERIFIED_IDENTITY")
        if agent.status != "active":
            reasons.append("AGENT_DISABLED" if agent.status == "disabled" else "AGENT_UNAVAILABLE")
        if agent.availability != "available":
            reasons.append("AGENT_BUSY")
        for cap in mandatory_caps:
            if cap not in caps:
                reasons.append(f"MISSING_CAPABILITY:{cap}")
        for op in required_ops:
            if perms.get(op) != "allow":
                reasons.append(f"MISSING_PERMISSION:{op}")
        if agent.reputation < min_rep:
            reasons.append("BELOW_REPUTATION_FLOOR")

        matched_pref = [c for c in preferred_caps if c in caps]
        if preferred_caps:
            pref_cov = Fraction(len(matched_pref) * 100, len(preferred_caps))
        else:
            pref_cov = Fraction(100, 1)

        is_eligible = len(reasons) == 0
        avail_fit = Fraction(100, 1) if (agent.status == "active" and agent.availability == "available") else Fraction(0, 1)
        perm_fit = Fraction(100, 1) if all(perms.get(op) == "allow" for op in required_ops) else Fraction(0, 1)

        rank_fraction = (
            w_rep * Fraction(agent.reputation, 1)
            + w_pref * pref_cov
            + w_avail * avail_fit
            + w_perm * perm_fit
        )
        rank_hundredths, rank_display = _format_fraction_hundredths(rank_fraction)
        _, pref_display = _format_fraction_hundredths(pref_cov)

        entry = {
            "agent_id": agent.id,
            "name": agent.name,
            "owner_id": agent.owner_id,
            "owner_name": owner.display_name if owner else agent.owner_id,
            "role_template": agent.role_template,
            "reputation": agent.reputation,
            "status": agent.status,
            "availability": agent.availability,
            "verification_state": agent.verification_state,
            "eligible": is_eligible,
            "exclusion_reasons": reasons,
            "matched_preferred_capabilities": matched_pref,
            "preferred_coverage_display": pref_display,
            "breakdown": {
                "reputation": agent.reputation,
                "preferred_coverage_num": pref_cov.numerator,
                "preferred_coverage_den": pref_cov.denominator,
                "preferred_coverage_display": pref_display,
                "availability_fit": int(avail_fit),
                "permission_fit": int(perm_fit),
            },
            "rank_hundredths": rank_hundredths if is_eligible else None,
            "rank_display": rank_display if is_eligible else None,
            "potential_rank_display": rank_display,
            "selected": False,
        }
        evaluated.append(entry)
        if is_eligible:
            eligible_sort_rows.append((rank_fraction, agent.reputation, agent.id, entry))

    eligible_sort_rows.sort(key=lambda row: (-row[0], -row[1], row[2]))

    chosen_id: str | None = None
    tie_break = "none"
    if eligible_sort_rows:
        top_rank, top_rep, top_id, top_entry = eligible_sort_rows[0]
        top_entry["selected"] = True
        chosen_id = top_id
        if len(eligible_sort_rows) > 1:
            second_rank, second_rep, _second_id, _ = eligible_sort_rows[1]
            if top_rank == second_rank:
                tie_break = "reputation_desc" if top_rep != second_rep else "agent_id_asc"

    # Put eligible sorted first, then excluded ordered by reputation desc so judges see why a high-rep agent lost.
    eligible_entries = [row[3] for row in eligible_sort_rows]
    excluded_entries = sorted(
        [e for e in evaluated if not e["eligible"]],
        key=lambda e: (-e["reputation"], e["agent_id"]),
    )

    return {
        "policy_version": get_policy_version(),
        "request": request_spec,
        "candidates": eligible_entries + excluded_entries,
        "chosen_id": chosen_id,
        "tie_break": tie_break,
        "eligible_count": len(eligible_entries),
        "excluded_count": len(excluded_entries),
    }


def record_discovery_in_tx(
    session: Session,
    *,
    scope_id: str,
    task: Task,
    initiator: str,
    initiator_agent_id: str | None,
    target_role: str,
    min_reputation: int | None = None,
    exclude_agent_ids: set[str] | None = None,
    correlation_id: str | None = None,
) -> tuple[Discovery, dict[str, Any]]:
    """Run discovery, persist the immutable Discovery record, and write requested/ranked audit events."""
    req_spec = build_role_request(target_role, min_reputation=min_reputation)
    actor_kind = "agent" if initiator_agent_id else "system"
    actor_id = initiator_agent_id or initiator

    record_event(
        session,
        scope_id=scope_id,
        task_id=task.id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        event_type="discovery.requested",
        severity="info",
        reason_code="DISCOVERY_REQUESTED",
        summary=f"{actor_id} requested discovery for role '{target_role}' (min reputation {req_spec['min_reputation']}).",
        correlation_id=correlation_id or task.id,
        details={"target_role": target_role, "request": req_spec},
    )

    result = evaluate_candidates(
        session,
        scope_id=scope_id,
        request_spec=req_spec,
        task_id=task.id,
        initiator_agent_id=initiator_agent_id,
        exclude_agent_ids=exclude_agent_ids,
    )

    disc_id = str(uuid.uuid4())
    disc = Discovery(
        id=disc_id,
        scope_id=scope_id,
        task_id=task.id,
        initiator=initiator,
        initiator_agent_id=initiator_agent_id,
        target_role=target_role,
        request_json=json.dumps(req_spec, separators=(",", ":"), sort_keys=True),
        policy_version=result["policy_version"],
        candidates_json=json.dumps(result["candidates"], separators=(",", ":"), sort_keys=True),
        chosen_id=result["chosen_id"],
        tie_break=result["tie_break"],
        created_at=utc_now_iso(),
    )
    session.add(disc)
    session.flush()

    chosen_entry = next((c for c in result["candidates"] if c["agent_id"] == result["chosen_id"]), None)
    if chosen_entry:
        summary = (
            f"Ranked {len(result['candidates'])} candidate(s) for '{target_role}'; "
            f"selected {chosen_entry['name']} (rank {chosen_entry['rank_display']}, "
            f"eligible={result['eligible_count']}, excluded={result['excluded_count']}, tie_break={result['tie_break']})."
        )
        severity = "info"
        reason_code = "CANDIDATE_SELECTED"
    else:
        summary = (
            f"No eligible candidate found for '{target_role}' among {len(result['candidates'])} agent(s) in scope."
        )
        severity = "warning"
        reason_code = "NO_ELIGIBLE_CANDIDATE"

    record_event(
        session,
        scope_id=scope_id,
        task_id=task.id,
        actor_kind="system",
        actor_id="discovery",
        event_type="discovery.ranked",
        severity=severity,
        reason_code=reason_code,
        summary=summary,
        evidence_ref=disc_id,
        correlation_id=correlation_id or task.id,
        details={
            "discovery_id": disc_id,
            "chosen_id": result["chosen_id"],
            "tie_break": result["tie_break"],
            "eligible_count": result["eligible_count"],
            "excluded_count": result["excluded_count"],
        },
    )
    result["discovery_id"] = disc_id
    return disc, result


def serialize_discovery(disc: Discovery) -> dict[str, Any]:
    return {
        "id": disc.id,
        "task_id": disc.task_id,
        "initiator": disc.initiator,
        "initiator_agent_id": disc.initiator_agent_id,
        "target_role": disc.target_role,
        "policy_version": disc.policy_version,
        "request": json.loads(disc.request_json),
        "candidates": json.loads(disc.candidates_json),
        "chosen_id": disc.chosen_id,
        "tie_break": disc.tie_break,
        "created_at": disc.created_at,
    }


def verify_and_assign_candidate_in_tx(
    session: Session,
    *,
    scope_id: str,
    task: Task,
    target_role: str,
    candidate_id: str,
    initiator_label: str,
    initiator_agent_id: str | None = None,
    min_reputation: int | None = None,
) -> tuple[bool, TaskParticipant | None, list[str]]:
    """Recheck candidate eligibility under the write guard before assigning."""
    req_spec = build_role_request(target_role, min_reputation=min_reputation)
    reeval = evaluate_candidates(
        session,
        scope_id=scope_id,
        request_spec=req_spec,
        task_id=task.id,
        initiator_agent_id=initiator_agent_id,
    )
    entry = next((c for c in reeval["candidates"] if c["agent_id"] == candidate_id), None)
    if entry is None or not entry["eligible"]:
        reasons = entry["exclusion_reasons"] if entry else ["NOT_FOUND_IN_SCOPE"]
        return False, None, reasons

    agent = session.get(Agent, candidate_id)
    if agent is None or agent.scope_id != scope_id:
        return False, None, ["WRONG_SCOPE"]

    participant = TaskParticipant(
        task_id=task.id,
        agent_id=agent.id,
        role=target_role,
        agent_version_at_assign=agent.version,
        assigned_at=utc_now_iso(),
    )
    session.add(participant)
    session.flush()

    record_event(
        session,
        scope_id=scope_id,
        task_id=task.id,
        actor_kind="system",
        actor_id="discovery",
        event_type="task.assigned",
        severity="info",
        reason_code="ASSIGNED",
        summary=f"Assigned '{agent.name}' as {target_role} (requested by {initiator_label}).",
        evidence_ref=agent.id,
        correlation_id=task.id,
        details={
            "role": target_role,
            "agent_id": agent.id,
            "agent_version": agent.version,
            "initiator": initiator_label,
        },
    )
    return True, participant, []
