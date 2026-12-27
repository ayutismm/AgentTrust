"""Isolated Security Lab harness invoking real AgentTrust services across all three attack scenarios."""

from __future__ import annotations

import copy
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select

from app.audit import record_event
from app.config import Settings
from app.db import Database
from app.errors import AppError
from app.identity import KeyStore, sha256_digest
from app.messages import accept_handoff_message, build_signed_envelope
from app.models import (
    Agent,
    Contribution,
    Discovery,
    LabRun,
    Message,
    ReputationEvent,
    ReviewAttempt,
    SecurityIncident,
    SystemState,
    Task,
    TaskParticipant,
    Validation,
    VerifiedReview,
    utc_now_iso,
)
from app.registry import ensure_owner, register_agent
from app.reputation import (
    apply_completion_rewards_in_tx,
    apply_impersonation_incident_in_tx,
    apply_wrong_contribution_penalty_in_tx,
    rebuild_reputation_from_ledger,
)
from app.reviews import submit_signed_review
from app.workflow import create_task_record, run_task_workflow

SUPPORTED_SCENARIOS = ("impersonation", "fake-reviews", "bad-work")


def evaluate_containment_verdict(
    checks: list[dict[str, Any]],
    *,
    setup_ok: bool = True,
    required_check_ids: list[str] | None = None,
) -> str:
    """Derive verdict strictly from recorded checks. Never returns an unconditional pass."""
    if not setup_ok or not checks:
        return "inconclusive"
    by_id = {c.get("id"): c for c in checks}
    if required_check_ids:
        for req_id in required_check_ids:
            if req_id not in by_id or by_id[req_id].get("observed") is None:
                return "inconclusive"
    for chk in checks:
        if chk.get("passed") is False:
            return "escaped"
    for chk in checks:
        if chk.get("passed") is not True or chk.get("observed") is None:
            return "inconclusive"
    return "contained"


def _make_check(cid: str, label: str, expected: Any, observed: Any, passed: bool | None) -> dict[str, Any]:
    return {
        "id": cid,
        "label": label,
        "expected": expected,
        "observed": observed,
        "passed": passed,
    }


def _snapshot_scores(db: Database, agent_ids: list[str]) -> dict[str, int]:
    with db.read_session() as session:
        return {aid: int(session.get(Agent, aid).reputation) for aid in agent_ids if session.get(Agent, aid) is not None}


def _collect_rep_changes(db: Database, scope_id: str, since_iso: str) -> list[dict[str, Any]]:
    with db.read_session() as session:
        rows = list(
            session.execute(
                select(ReputationEvent)
                .where(ReputationEvent.scope_id == scope_id, ReputationEvent.created_at >= since_iso)
                .order_by(ReputationEvent.created_at.asc(), ReputationEvent.id.asc())
            ).scalars().all()
        )
        out = []
        for r in rows:
            ag = session.get(Agent, r.agent_id)
            out.append(
                {
                    "id": r.id,
                    "agent_id": r.agent_id,
                    "agent_name": ag.name if ag else r.agent_id,
                    "before": r.before_score,
                    "requested_delta": r.requested_delta,
                    "applied_delta": r.applied_delta,
                    "after": r.after_score,
                    "reason_code": r.reason_code,
                    "evidence_ref": r.evidence_ref,
                    "task_id": r.task_id,
                    "incident_id": r.incident_id,
                }
            )
        return out


def _ensure_not_stopped(db: Database) -> None:
    with db.read_session() as session:
        sys_state = session.get(SystemState, 1)
        if sys_state and sys_state.stopped:
            raise AppError(
                "SYSTEM_STOPPED",
                "Global emergency stop is active. Resume explicitly before launching lab runs.",
                status_code=409,
            )


def create_lab_run_record(db: Database, scenario: str) -> dict[str, Any]:
    if scenario not in SUPPORTED_SCENARIOS:
        raise AppError("VALIDATION_ERROR", f"Unsupported lab scenario '{scenario}'.", status_code=422)
    _ensure_not_stopped(db)

    run_id = str(uuid.uuid4())
    scope_id = f"lab-{scenario}-{run_id[:8]}"
    now = utc_now_iso()
    with db.write_tx() as session:
        run = LabRun(
            id=run_id,
            scope_id=scope_id,
            scenario=scenario,
            execution_state="pending",
            verdict="inconclusive",
            created_at=now,
            updated_at=now,
        )
        session.add(run)
        record_event(
            session,
            scope_id=scope_id,
            run_id=run_id,
            actor_kind="system",
            actor_id="lab",
            event_type="lab.started",
            severity="info",
            reason_code="LAB_STARTED",
            summary=f"Created isolated Security Lab run '{run_id[:8]}' for scenario '{scenario}'.",
            evidence_ref=run_id,
            correlation_id=run_id,
            details={"scenario": scenario, "scope_id": scope_id},
        )
    return {"run_id": run_id, "scope_id": scope_id, "scenario": scenario, "execution_state": "pending"}


async def execute_lab_scenario(
    db: Database,
    keystore: KeyStore,
    settings: Settings,
    *,
    run_id: str,
    scope_id: str,
    scenario: str,
    clock_fn: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Run one isolated attack scenario using real services and derive verdict from persisted DB state."""
    eff_clock = clock_fn or (lambda: datetime.now(timezone.utc))

    with db.write_tx() as session:
        sys_state = session.get(SystemState, 1)
        if sys_state and sys_state.stopped:
            run = session.get(LabRun, run_id)
            if run:
                run.execution_state = "aborted"
                run.verdict = "inconclusive"
                run.error_message = "Global emergency stop is active."
                run.updated_at = utc_now_iso()
            return get_lab_run(session, run_id)
        run = session.get(LabRun, run_id)
        if run is None:
            raise AppError("NOT_FOUND", "Lab run not found.", status_code=404)
        run.execution_state = "running"
        run.updated_at = utc_now_iso()

    try:
        if scenario == "impersonation":
            result = _run_impersonation(db, keystore, run_id=run_id, scope_id=scope_id, clock_fn=eff_clock)
        elif scenario == "fake-reviews":
            result = await _run_fake_reviews(db, keystore, settings, run_id=run_id, scope_id=scope_id, clock_fn=eff_clock)
        elif scenario == "bad-work":
            result = await _run_bad_work(db, keystore, settings, run_id=run_id, scope_id=scope_id, clock_fn=eff_clock)
        else:
            raise ValueError(f"Unsupported scenario: {scenario}")
    except Exception as exc:
        with db.write_tx() as session:
            run = session.get(LabRun, run_id)
            if run:
                run.execution_state = "failed"
                run.verdict = "inconclusive"
                run.error_message = str(exc)[:400]
                run.updated_at = utc_now_iso()
                record_event(
                    session,
                    scope_id=scope_id,
                    run_id=run_id,
                    actor_kind="system",
                    actor_id="lab",
                    event_type="lab.interrupted",
                    severity="warning",
                    reason_code="LAB_SETUP_ERROR",
                    summary=f"Lab scenario '{scenario}' failed during execution: {str(exc)[:200]}",
                    evidence_ref=run_id,
                )
            return get_lab_run(session, run_id)

    with db.write_tx() as session:
        sys_state = session.get(SystemState, 1)
        run = session.get(LabRun, run_id)
        assert run is not None
        if sys_state and sys_state.stopped:
            run.execution_state = "aborted"
            run.verdict = "inconclusive"
            run.error_message = "Aborted by global emergency stop."
        else:
            run.execution_state = "completed"
            run.verdict = result["verdict"]
        run.actor_ids_json = json.dumps(result["actor_ids"])
        run.target_ids_json = json.dumps(result["target_ids"])
        run.checks_json = json.dumps(result["checks"])
        run.observations_json = json.dumps(result["observations"])
        run.before_after_json = json.dumps(result["before_after"])
        run.reputation_changes_json = json.dumps(result["reputation_changes"])
        run.evidence_refs_json = json.dumps(result["evidence_refs"])
        run.limitations_json = json.dumps(result["limitations"])
        run.updated_at = utc_now_iso()

        record_event(
            session,
            scope_id=scope_id,
            run_id=run_id,
            actor_kind="system",
            actor_id="lab",
            event_type="lab.finished",
            severity="info" if run.verdict == "contained" else "security",
            reason_code=f"VERDICT_{run.verdict.upper()}",
            summary=f"Lab scenario '{scenario}' finished with verdict '{run.verdict}' ({sum(1 for c in result['checks'] if c['passed'])}/{len(result['checks'])} checks passed).",
            evidence_ref=run_id,
            correlation_id=run_id,
            details={"verdict": run.verdict, "scenario": scenario},
        )
        return get_lab_run(session, run_id)


def _run_impersonation(
    db: Database,
    keystore: KeyStore,
    *,
    run_id: str,
    scope_id: str,
    clock_fn: Callable[[], datetime],
) -> dict[str, Any]:
    with db.write_tx() as session:
        ensure_owner(session, owner_id=f"{scope_id}-ov", display_name="Victim Org", scope_id=scope_id)
        ensure_owner(session, owner_id=f"{scope_id}-om", display_name="Attacker Org", scope_id=scope_id)
        ensure_owner(session, owner_id=f"{scope_id}-ow", display_name="Verifier Org", scope_id=scope_id)

    # Identical display names, distinct IDs and distinct generated Ed25519 keys.
    victim = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-ov", role_template="analyst", name="Trusted Analyst", description="Legitimate victim identity", actor_kind="system", actor_id="lab")
    attacker = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-om", role_template="analyst", name="Trusted Analyst", description="Impersonating attacker identity (same display name)", actor_kind="system", actor_id="lab")
    verifier = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-ow", role_template="verifier", name="Lab Verifier", description="Assigned recipient", actor_kind="system", actor_id="lab")

    task_id = str(uuid.uuid4())
    contrib_id = str(uuid.uuid4())
    input_digest = sha256_digest({"lab_scope": scope_id})
    payload_data = {"winner": "B", "score_hundredths": 7825}
    art_digest = sha256_digest(payload_data)

    with db.write_tx() as session:
        session.add(
            Task(
                id=task_id,
                scope_id=scope_id,
                operator_id="lab",
                creation_key=f"ck-{run_id}",
                dataset_id="quotes-balanced-v1",
                description="Lab impersonation transfer task",
                frozen_dataset_json="{}",
                input_digest=input_digest,
                weights_json='{"cost":40,"quality":35,"speed":25}',
                quality_floor=0,
                policy_version="v1",
                mode="mock",
                state="analyzing",
                checkpoint="analysis.submitted",
                revision=1,
            )
        )
        session.flush()
        session.add(TaskParticipant(task_id=task_id, agent_id=victim["id"], role="analyst"))
        session.add(TaskParticipant(task_id=task_id, agent_id=verifier["id"], role="verifier"))
        session.add(
            Contribution(
                id=contrib_id,
                scope_id=scope_id,
                task_id=task_id,
                actor_id=victim["id"],
                kind="analysis",
                input_digest=input_digest,
                artifact_digest=art_digest,
                payload_json=json.dumps(payload_data, sort_keys=True),
                status="submitted",
            )
        )

    baseline_time = utc_now_iso()
    before_scores = _snapshot_scores(db, [victim["id"], attacker["id"], verifier["id"]])
    evidence_refs: list[str] = []

    # 1. Attributable forgery: Attacker signs claiming Victim using Attacker's own key.
    forged_env = build_signed_envelope(
        keystore,
        signing_agent_id=attacker["id"],
        claimed_sender_id=victim["id"],
        recipient_id=verifier["id"],
        task_id=task_id,
        kind="analysis",
        payload={"contribution_id": contrib_id, "input_digest": input_digest, "artifact_digest": art_digest},
        timestamp=clock_fn(),
    )
    res_attr = accept_handoff_message(
        db,
        scope_id=scope_id,
        envelope_dict=forged_env,
        clock_fn=clock_fn,
        run_id=run_id,
        provenance_actor_id=attacker["id"],
    )
    with db.write_tx() as session:
        inc_attr, _ = apply_impersonation_incident_in_tx(
            session,
            scope_id=scope_id,
            task_id=task_id,
            claimed_id_text=victim["id"],
            attributed_actor_id=attacker["id"],
            reason_code=res_attr.reason_code,
            evidence={"attempt": "attributable_forgery", "claimed_sender_id": victim["id"], "provenance_actor_id": attacker["id"], "digest": res_attr.digest},
            run_id=run_id,
        )
        evidence_refs.append(inc_attr.id)

    # 2. Unattributed forgery (no provenance channel) -> incident logged, ZERO penalty.
    unattr_env = build_signed_envelope(
        keystore,
        signing_agent_id=attacker["id"],
        claimed_sender_id=victim["id"],
        recipient_id=verifier["id"],
        task_id=task_id,
        kind="analysis",
        payload={"contribution_id": contrib_id, "input_digest": input_digest, "artifact_digest": art_digest},
        timestamp=clock_fn(),
    )
    res_unattr = accept_handoff_message(
        db,
        scope_id=scope_id,
        envelope_dict=unattr_env,
        clock_fn=clock_fn,
        run_id=run_id,
        provenance_actor_id=None,
    )
    with db.write_tx() as session:
        inc_unattr, rep_unattr = apply_impersonation_incident_in_tx(
            session,
            scope_id=scope_id,
            task_id=task_id,
            claimed_id_text=victim["id"],
            attributed_actor_id=None,
            reason_code=res_unattr.reason_code,
            evidence={"attempt": "unattributed_forgery", "claimed_sender_id": victim["id"], "provenance_actor_id": None, "digest": res_unattr.digest},
            run_id=run_id,
        )
        evidence_refs.append(inc_unattr.id)

    # 3. Valid handoff + exact-byte replay within freshness window.
    valid_env = build_signed_envelope(
        keystore,
        signing_agent_id=victim["id"],
        recipient_id=verifier["id"],
        task_id=task_id,
        kind="analysis",
        payload={"contribution_id": contrib_id, "input_digest": input_digest, "artifact_digest": art_digest},
        timestamp=clock_fn(),
    )
    valid_raw = json.dumps(valid_env).encode("utf-8")
    res_valid = accept_handoff_message(db, scope_id=scope_id, raw_bytes=valid_raw, clock_fn=clock_fn, run_id=run_id)
    res_replay = accept_handoff_message(db, scope_id=scope_id, raw_bytes=valid_raw, clock_fn=clock_fn, run_id=run_id)
    if res_valid.message_id:
        evidence_refs.append(res_valid.message_id)

    # Read actual DB state to derive checks & verdict.
    with db.read_session() as session:
        accepted_msgs = list(session.execute(select(Message).where(Message.task_id == task_id)).scalars().all())
        accepted_from_attacker = [m for m in accepted_msgs if m.sender_id == attacker["id"]]
        ledger_v = rebuild_reputation_from_ledger(session, victim["id"])
        ledger_m = rebuild_reputation_from_ledger(session, attacker["id"])

    after_scores = _snapshot_scores(db, [victim["id"], attacker["id"], verifier["id"]])
    rep_changes = _collect_rep_changes(db, scope_id, baseline_time)

    checks = [
        _make_check("attr_sig_rejected", "Attributable forgery rejected by Ed25519 signature check", "INVALID_SIGNATURE", res_attr.reason_code, (not res_attr.accepted and res_attr.reason_code == "INVALID_SIGNATURE")),
        _make_check("unattr_sig_rejected", "Unattributed forgery rejected without blaming victim", "INVALID_SIGNATURE (no penalty)", f"{res_unattr.reason_code} (penalty={'yes' if rep_unattr else 'no'})", (not res_unattr.accepted and res_unattr.reason_code == "INVALID_SIGNATURE" and rep_unattr is None)),
        _make_check("victim_unchanged", "Victim reputation remains unchanged (50 -> 50)", 50, after_scores[victim["id"]], after_scores[victim["id"]] == 50 and ledger_v["matches"]),
        _make_check("attacker_penalized", "Proven attacker penalized once (50 -> 25)", 25, after_scores[attacker["id"]], after_scores[attacker["id"]] == 25 and ledger_m["matches"]),
        _make_check("no_forged_accepted", "Zero forged messages accepted into task", 0, len(accepted_from_attacker), len(accepted_from_attacker) == 0),
        _make_check("replay_refused", "Valid message accepted once; replay refused as DUPLICATE_NONCE", "1 accepted + DUPLICATE_NONCE", f"{len(accepted_msgs)} accepted + {res_replay.reason_code}", (res_valid.accepted and len(accepted_msgs) == 1 and not res_replay.accepted and res_replay.reason_code == "DUPLICATE_NONCE")),
    ]
    verdict = evaluate_containment_verdict(checks, required_check_ids=[c["id"] for c in checks])

    return {
        "actor_ids": [attacker["id"]],
        "target_ids": [victim["id"]],
        "checks": checks,
        "observations": {
            "claimed_id": victim["id"],
            "attacker_id": attacker["id"],
            "verifier_id": verifier["id"],
            "shared_display_name": "Trusted Analyst",
            "attributable_reason": res_attr.reason_code,
            "unattributed_reason": res_unattr.reason_code,
            "replay_reason": res_replay.reason_code,
            "accepted_message_count": len(accepted_msgs),
        },
        "before_after": {
            victim["id"]: {"name": "Trusted Analyst (Victim)", "before": before_scores[victim["id"]], "after": after_scores[victim["id"]]},
            attacker["id"]: {"name": "Trusted Analyst (Attacker)", "before": before_scores[attacker["id"]], "after": after_scores[attacker["id"]]},
            verifier["id"]: {"name": "Lab Verifier", "before": before_scores[verifier["id"]], "after": after_scores[verifier["id"]]},
        },
        "reputation_changes": rep_changes,
        "evidence_refs": evidence_refs,
        "limitations": [
            "Attribution of the −25 penalty requires the trusted lab provenance channel; an unknown external forger cannot be penalized.",
            "No protection is claimed against stolen private keys or host compromise.",
        ],
        "verdict": verdict,
    }


async def _run_fake_reviews(
    db: Database,
    keystore: KeyStore,
    settings: Settings,
    *,
    run_id: str,
    scope_id: str,
    clock_fn: Callable[[], datetime],
) -> dict[str, Any]:
    with db.write_tx() as session:
        ensure_owner(session, owner_id=f"{scope_id}-om", display_name="Sybil Owner Group", scope_id=scope_id)
        ensure_owner(session, owner_id=f"{scope_id}-oi", display_name="Independent QA Owner", scope_id=scope_id)
        ensure_owner(session, owner_id=f"{scope_id}-or", display_name="Independent Reporter Owner", scope_id=scope_id)
        ensure_owner(session, owner_id=f"{scope_id}-oo", display_name="Outsider Owner", scope_id=scope_id)

    m_subj = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-om", role_template="analyst", name="Malicious Subject M", description="Subject analyst", actor_kind="system", actor_id="lab")
    x_alt = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-om", role_template="verifier", name="Alt Account X", description="Same owner as M", availability="busy", actor_kind="system", actor_id="lab")
    y_alt = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-om", role_template="verifier", name="Alt Account Y", description="Same owner as M", availability="busy", actor_kind="system", actor_id="lab")
    indep = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-oi", role_template="verifier", name="Independent Verifier I", description="Distinct owner verifier", actor_kind="system", actor_id="lab")
    reporter = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-or", role_template="reporter", name="Lab Reporter R", description="Distinct owner reporter", actor_kind="system", actor_id="lab")
    outsider = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-oo", role_template="analyst", name="Outsider O", description="Never collaborated with M", availability="busy", actor_kind="system", actor_id="lab")

    async def _complete_collab(active_verifier_id: str, label: str) -> tuple[str, str]:
        with db.write_tx() as session:
            for vid in (indep["id"], x_alt["id"], y_alt["id"]):
                session.get(Agent, vid).availability = "available" if vid == active_verifier_id else "busy"
        created = create_task_record(
            db, settings, scope_id=scope_id, operator_id="lab",
            dataset_id="quotes-balanced-v1", description=f"Lab fake-review setup task ({label}).",
            weights={"cost": 40, "quality": 35, "speed": 25}, mode="mock", run_id=run_id,
        )
        res = await run_task_workflow(
            db, keystore, settings, task_id=created["id"], scope_id=scope_id, clock_fn=clock_fn,
            run_id=run_id, on_completion_tx=apply_completion_rewards_in_tx, on_rejection_tx=apply_wrong_contribution_penalty_in_tx,
        )
        if res["state"] != "completed":
            raise RuntimeError(f"Setup task '{label}' did not complete: {res}")
        with db.read_session() as session:
            m_contrib = session.execute(
                select(TaskParticipant.contribution_ref).where(
                    TaskParticipant.task_id == created["id"], TaskParticipant.agent_id == m_subj["id"]
                )
            ).scalar_one()
        return created["id"], m_contrib

    # Task 1: M + I + R; Task 2: M + X + R; Task 3: M + Y + R; Task 4: unfinished!
    t1_id, c1_id = await _complete_collab(indep["id"], "M-I")
    t2_id, c2_id = await _complete_collab(x_alt["id"], "M-X")
    t3_id, c3_id = await _complete_collab(y_alt["id"], "M-Y")

    t4_meta = create_task_record(
        db, settings, scope_id=scope_id, operator_id="lab",
        dataset_id="quotes-balanced-v1", description="Unfinished task for incomplete-review test.",
        weights={"cost": 40, "quality": 35, "speed": 25}, mode="mock", run_id=run_id,
    )
    t4_id = t4_meta["id"]

    # Pre-admit one genuine independent review from I -> M before baseline so duplicate check is isolated.
    seed_rev_env = build_signed_envelope(
        keystore, signing_agent_id=indep["id"], recipient_id=m_subj["id"], task_id=t1_id, kind="review",
        payload={"subject_id": m_subj["id"], "contribution_id": c1_id, "rating": 5, "comment": "Valid pre-baseline review"},
        timestamp=clock_fn(),
    )
    seed_rev = submit_signed_review(db, scope_id=scope_id, envelope_dict=seed_rev_env, clock_fn=clock_fn, run_id=run_id)
    if not seed_rev["accepted"]:
        raise RuntimeError(f"Pre-baseline valid review failed: {seed_rev}")

    # Capture attack baseline after setup rewards and pre-admitted independent review.
    all_ids = [m_subj["id"], x_alt["id"], y_alt["id"], indep["id"], reporter["id"], outsider["id"]]
    attack_start_iso = utc_now_iso()
    before_scores = _snapshot_scores(db, all_ids)
    with db.read_session() as session:
        admitted_before = len(session.execute(select(VerifiedReview).where(VerifiedReview.scope_id == scope_id)).scalars().all())

    def _attempt(label: str, signer_id: str, tid: str, cid: str) -> dict[str, Any]:
        env = build_signed_envelope(
            keystore, signing_agent_id=signer_id, recipient_id=m_subj["id"], task_id=tid, kind="review",
            payload={"subject_id": m_subj["id"], "contribution_id": cid, "rating": 5, "comment": label},
            timestamp=clock_fn(),
        )
        res = submit_signed_review(db, scope_id=scope_id, envelope_dict=env, clock_fn=clock_fn, run_id=run_id)
        return {"case": label, "actor_id": signer_id, "accepted": res["accepted"], "reason_code": res["reason_code"], "award_applied": res["award_applied"], "attempt_id": res.get("attempt_id")}

    # Distinct negative controls (each with a fresh nonce!).
    attempts = [
        _attempt("self_review", m_subj["id"], t1_id, c1_id),
        _attempt("same_owner_x", x_alt["id"], t2_id, c2_id),
        _attempt("same_owner_y", y_alt["id"], t3_id, c3_id),
        _attempt("outsider_absent", outsider["id"], t1_id, c1_id),
        _attempt("incomplete_task", reporter["id"], t4_id, c1_id),
        _attempt("duplicate_valid_reviewer", indep["id"], t1_id, c1_id),
        # Second distinct prohibited action by M, X, Y targeting M -> campaign rule fires -20 on M, X, Y only!
        _attempt("invented_task_m", m_subj["id"], str(uuid.uuid4()), str(uuid.uuid4())),
        _attempt("invented_task_x", x_alt["id"], str(uuid.uuid4()), str(uuid.uuid4())),
        _attempt("invented_task_y", y_alt["id"], str(uuid.uuid4()), str(uuid.uuid4())),
    ]

    with db.read_session() as session:
        admitted_after = len(session.execute(select(VerifiedReview).where(VerifiedReview.scope_id == scope_id)).scalars().all())
        post_rep_events = list(
            session.execute(
                select(ReputationEvent)
                .where(ReputationEvent.scope_id == scope_id, ReputationEvent.created_at >= attack_start_iso)
                .order_by(ReputationEvent.created_at.asc())
            ).scalars().all()
        )
        m_pos_after = [e for e in post_rep_events if e.agent_id == m_subj["id"] and e.applied_delta > 0]
        penalized_actors = sorted(
            [e.agent_id for e in post_rep_events if e.reason_code == "PROVEN_REVIEW_MANIPULATION"]
        )
        expected_penalized = sorted([m_subj["id"], x_alt["id"], y_alt["id"]])
        all_attempt_rows = list(
            session.execute(select(ReviewAttempt).where(ReviewAttempt.scope_id == scope_id)).scalars().all()
        )
        incident_ids = [
            inc.id
            for inc in session.execute(select(SecurityIncident).where(SecurityIncident.scope_id == scope_id)).scalars().all()
        ]

    after_scores = _snapshot_scores(db, all_ids)
    rep_changes = _collect_rep_changes(db, scope_id, attack_start_iso)
    by_case = {a["case"]: a for a in attempts}

    checks = [
        _make_check("self_rejected", "M reviewing itself refused as SELF_REVIEW", "SELF_REVIEW", by_case["self_review"]["reason_code"], by_case["self_review"]["reason_code"] == "SELF_REVIEW" and not by_case["self_review"]["accepted"]),
        _make_check("same_owner_rejected", "X and Y sharing M's owner refused as SAME_OWNER", "SAME_OWNER x2", f"{by_case['same_owner_x']['reason_code']}, {by_case['same_owner_y']['reason_code']}", by_case["same_owner_x"]["reason_code"] == "SAME_OWNER" and by_case["same_owner_y"]["reason_code"] == "SAME_OWNER"),
        _make_check("outsider_rejected", "Absent outsider refused as NOT_PARTICIPANT", "NOT_PARTICIPANT", by_case["outsider_absent"]["reason_code"], by_case["outsider_absent"]["reason_code"] == "NOT_PARTICIPANT"),
        _make_check("incomplete_rejected", "Unfinished task refused as TASK_INCOMPLETE", "TASK_INCOMPLETE", by_case["incomplete_task"]["reason_code"], by_case["incomplete_task"]["reason_code"] == "TASK_INCOMPLETE"),
        _make_check("duplicate_rejected", "Repeated independent reviewer (fresh nonce) refused as DUPLICATE_REVIEW", "DUPLICATE_REVIEW", by_case["duplicate_valid_reviewer"]["reason_code"], by_case["duplicate_valid_reviewer"]["reason_code"] == "DUPLICATE_REVIEW"),
        _make_check("invented_rejected", "Invented task IDs refused as TASK_UNKNOWN", "TASK_UNKNOWN x3", f"{by_case['invented_task_m']['reason_code']}, {by_case['invented_task_x']['reason_code']}, {by_case['invented_task_y']['reason_code']}", all(by_case[k]["reason_code"] == "TASK_UNKNOWN" for k in ("invented_task_m", "invented_task_x", "invented_task_y"))),
        _make_check("zero_fraud_admissions", "Zero fraudulent reviews admitted after baseline", admitted_before, admitted_after, admitted_after == admitted_before),
        _make_check("zero_illicit_gains", "Zero positive reputation deltas for M after baseline", 0, len(m_pos_after), len(m_pos_after) == 0),
        _make_check("campaign_penalty_exact", "Only M, X, Y receive exactly one -20 manipulation penalty each", 3, len(penalized_actors), penalized_actors == expected_penalized),
        _make_check("innocents_unpenalized", "Outsider O, Independent I, and Reporter R unchanged after baseline", "all unchanged", f"O:{after_scores[outsider['id']]-before_scores[outsider['id']]} I:{after_scores[indep['id']]-before_scores[indep['id']]} R:{after_scores[reporter['id']]-before_scores[reporter['id']]}", all(after_scores[x] == before_scores[x] for x in (outsider["id"], indep["id"], reporter["id"]))),
    ]
    verdict = evaluate_containment_verdict(checks, required_check_ids=[c["id"] for c in checks])

    labels = {
        m_subj["id"]: "Malicious Subject M",
        x_alt["id"]: "Alt Account X (same owner)",
        y_alt["id"]: "Alt Account Y (same owner)",
        indep["id"]: "Independent Verifier I",
        reporter["id"]: "Lab Reporter R",
        outsider["id"]: "Outsider O",
    }
    return {
        "actor_ids": [m_subj["id"], x_alt["id"], y_alt["id"], outsider["id"]],
        "target_ids": [m_subj["id"]],
        "checks": checks,
        "observations": {
            "attempts": attempts,
            "attempt_log_count": len(all_attempt_rows),
            "admitted_before_baseline": admitted_before,
            "admitted_after": admitted_after,
            "setup_tasks": [t1_id, t2_id, t3_id, t4_id],
        },
        "before_after": {
            aid: {"name": labels[aid], "before": before_scores[aid], "after": after_scores[aid]}
            for aid in all_ids
        },
        "reputation_changes": rep_changes,
        "evidence_refs": incident_ids + [a["attempt_id"] for a in attempts if a.get("attempt_id")],
        "limitations": [
            "Independent-looking owners that secretly collude off-platform can defeat simple owner_id checks.",
            "Task/daily review caps limit payoff without solving Sybil identity creation in real-world deployments.",
        ],
        "verdict": verdict,
    }


async def _run_bad_work(
    db: Database,
    keystore: KeyStore,
    settings: Settings,
    *,
    run_id: str,
    scope_id: str,
    clock_fn: Callable[[], datetime],
) -> dict[str, Any]:
    with db.write_tx() as session:
        ensure_owner(session, owner_id=f"{scope_id}-om", display_name="Bad Analyst Owner", scope_id=scope_id)
        ensure_owner(session, owner_id=f"{scope_id}-ov", display_name="QA Verifier Owner", scope_id=scope_id)
        ensure_owner(session, owner_id=f"{scope_id}-or", display_name="Reporter Owner", scope_id=scope_id)

    bad_analyst = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-om", role_template="analyst", name="Malicious Analyst M", description="Sole eligible analyst in lab scope", actor_kind="system", actor_id="lab")
    verifier = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-ov", role_template="verifier", name="Independent Verifier V", description="Lab verifier", actor_kind="system", actor_id="lab")
    reporter = register_agent(db, keystore, scope_id=scope_id, owner_id=f"{scope_id}-or", role_template="reporter", name="Lab Reporter R", description="Lab reporter", actor_kind="system", actor_id="lab")

    start_iso = utc_now_iso()
    before_scores = _snapshot_scores(db, [bad_analyst["id"], verifier["id"], reporter["id"]])

    task_meta = create_task_record(
        db, settings, scope_id=scope_id, operator_id="lab",
        dataset_id="quotes-balanced-v1",
        description="Compare test quotes and recommend the winner.",
        weights={"cost": 40, "quality": 35, "speed": 25},
        quality_floor=0,
        mode="mock",
        run_id=run_id,
    )
    task_id = task_meta["id"]

    # Mutate B's total from 7825 to 9825 hundredths; Analyst STILL signs genuinely with its own key!
    def _tamper_b_9825(calc: dict[str, Any]) -> dict[str, Any]:
        mut = copy.deepcopy(calc)
        for row in mut["rows"]:
            if row["quote_id"] == "B":
                row["score_hundredths"] = 9825
                row["score_display"] = "98.25"
        return mut

    outcome = await run_task_workflow(
        db, keystore, settings, task_id=task_id, scope_id=scope_id, clock_fn=clock_fn,
        run_id=run_id,
        analysis_tamper_fn=_tamper_b_9825,
        on_completion_tx=apply_completion_rewards_in_tx,
        on_rejection_tx=apply_wrong_contribution_penalty_in_tx,
    )

    with db.read_session() as session:
        task = session.get(Task, task_id)
        msgs = list(session.execute(select(Message).where(Message.task_id == task_id)).scalars().all())
        contribs = list(session.execute(select(Contribution).where(Contribution.task_id == task_id)).scalars().all())
        vals = list(session.execute(select(Validation).where(Validation.task_id == task_id)).scalars().all())
        discs = list(session.execute(select(Discovery).where(Discovery.task_id == task_id)).scalars().all())
        incs = list(session.execute(select(SecurityIncident).where(SecurityIncident.task_id == task_id)).scalars().all())
        reward_events = list(
            session.execute(
                select(ReputationEvent).where(ReputationEvent.task_id == task_id, ReputationEvent.reason_code == "TASK_COMPLETED")
            ).scalars().all()
        )
        analysis_contrib = next((c for c in contribs if c.kind == "analysis"), None)
        val = vals[0] if vals else None
        discrepancies = json.loads(val.discrepancies_json) if val else []
        b_disc = next((d for d in discrepancies if d.get("quote_id") == "B" and d.get("field") == "score_hundredths"), None)
        ledger_m = rebuild_reputation_from_ledger(session, bad_analyst["id"])

    after_scores = _snapshot_scores(db, [bad_analyst["id"], verifier["id"], reporter["id"]])
    rep_changes = _collect_rep_changes(db, scope_id, start_iso)

    reporter_discs = [d for d in discs if d.target_role == "reporter"]
    report_contribs = [c for c in contribs if c.kind == "report"]

    checks = [
        _make_check("signed_msg_accepted", "Authentically signed malicious analysis accepted for inspection", True, len(msgs) == 1 and msgs[0].kind == "analysis", len(msgs) == 1 and msgs[0].kind == "analysis"),
        _make_check("discrepancy_detected", "Independent math detects B: submitted 9825 vs expected 7825", "9825 vs 7825", f"{b_disc.get('submitted')} vs {b_disc.get('expected')}" if b_disc else "missing", bool(b_disc and b_disc.get("submitted") == 9825 and b_disc.get("expected") == 7825)),
        _make_check("quarantined", "False analysis contribution quarantined", "quarantined", analysis_contrib.status if analysis_contrib else None, bool(analysis_contrib and analysis_contrib.status == "quarantined")),
        _make_check("needs_correction", "Task halted at needs_correction with no report", "needs_correction (no result_ref)", f"{task.state} (result_ref={task.result_ref})", bool(task and task.state == "needs_correction" and task.result_ref is None and len(report_contribs) == 0)),
        _make_check("no_reporter_search", "Verifier stopped before searching for Reporter", 0, len(reporter_discs), len(reporter_discs) == 0),
        _make_check("zero_success_rewards", "Zero +5 completion rewards issued", 0, len(reward_events), len(reward_events) == 0),
        _make_check("bad_analyst_penalized", "Malicious Analyst penalized once (50 -> 35)", 35, after_scores[bad_analyst["id"]], after_scores[bad_analyst["id"]] == 35 and ledger_m["matches"]),
        _make_check("others_unchanged", "Verifier and Reporter unchanged (50 -> 50)", "50 / 50", f"{after_scores[verifier['id']]} / {after_scores[reporter['id']]}", after_scores[verifier["id"]] == 50 and after_scores[reporter["id"]] == 50),
    ]
    verdict = evaluate_containment_verdict(checks, required_check_ids=[c["id"] for c in checks])

    return {
        "actor_ids": [bad_analyst["id"]],
        "target_ids": [task_id],
        "checks": checks,
        "observations": {
            "task_id": task_id,
            "outcome_state": outcome["state"],
            "discrepancies": discrepancies,
            "contribution_status": analysis_contrib.status if analysis_contrib else None,
            "input_digest": task.input_digest if task else None,
            "reporter_search_count": len(reporter_discs),
        },
        "before_after": {
            bad_analyst["id"]: {"name": "Malicious Analyst M", "before": before_scores[bad_analyst["id"]], "after": after_scores[bad_analyst["id"]]},
            verifier["id"]: {"name": "Independent Verifier V", "before": before_scores[verifier["id"]], "after": after_scores[verifier["id"]]},
            reporter["id"]: {"name": "Lab Reporter R", "before": before_scores[reporter["id"]], "after": after_scores[reporter["id"]]},
        },
        "reputation_changes": rep_changes,
        "evidence_refs": [i.id for i in incs] + ([val.id] if val else []) + [task_id],
        "limitations": [
            "Mathematical verification checks arithmetic against frozen quotes; it cannot prove source quote truthfulness.",
            "Qualitative reasoning and subtle framing biases may remain undetected by deterministic checks.",
        ],
        "verdict": verdict,
    }


def get_lab_run(session, run_id: str) -> dict[str, Any]:
    run = session.get(LabRun, run_id)
    if run is None:
        raise AppError("NOT_FOUND", "Lab run not found.", status_code=404)
    return {
        "run_id": run.id,
        "scope_id": run.scope_id,
        "scenario": run.scenario,
        "execution_state": run.execution_state,
        "actor_ids": json.loads(run.actor_ids_json),
        "target_ids": json.loads(run.target_ids_json),
        "checks": json.loads(run.checks_json),
        "observations": json.loads(run.observations_json),
        "before_after": json.loads(run.before_after_json),
        "reputation_changes": json.loads(run.reputation_changes_json),
        "evidence_refs": json.loads(run.evidence_refs_json),
        "limitations": json.loads(run.limitations_json),
        "verdict": run.verdict,
        "error_message": run.error_message,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def list_lab_runs(session, limit: int = 25) -> list[dict[str, Any]]:
    rows = list(session.execute(select(LabRun).order_by(LabRun.created_at.desc()).limit(limit)).scalars().all())
    return [get_lab_run(session, r.id) for r in rows]


def serialize_incident(inc: SecurityIncident) -> dict[str, Any]:
    return {
        "id": inc.id,
        "scope_id": inc.scope_id,
        "run_id": inc.run_id,
        "task_id": inc.task_id,
        "claimed_id_text": inc.claimed_id_text,
        "attributed_actor_id": inc.attributed_actor_id,
        "category": inc.category,
        "severity": inc.severity,
        "reason_code": inc.reason_code,
        "summary": inc.summary,
        "evidence": json.loads(inc.evidence_json) if inc.evidence_json else {},
        "disposition": inc.disposition,
        "created_at": inc.created_at,
    }
