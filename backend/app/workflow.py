"""Asynchronous ten-step collaboration workflow with durable checkpoints and race guards."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_event
from app.config import Settings, get_dataset, get_policy_version
from app.db import Database
from app.discovery import record_discovery_in_tx, verify_and_assign_candidate_in_tx
from app.errors import AppError
from app.identity import KeyStore, sha256_digest
from app.llm import (
    AnalystPlanOutput,
    ModelAdapter,
    ReporterNarrativeOutput,
    VerifierNarrativeOutput,
    check_supported_task_description,
    create_model_adapter,
)
from app.messages import accept_handoff_message
from app.models import (
    Agent,
    Contribution,
    Discovery,
    Message,
    SystemState,
    Task,
    TaskParticipant,
    Validation,
    utc_now_iso,
)
from app.runtime import (
    analyst_compute_from_task,
    reporter_assemble_from_snapshot,
    sign_runtime_handoff,
    verifier_check_contribution,
)
from app.suppliers import compute_input_digest, validate_quote_set


class StaleTokenError(Exception):
    """Raised when revision, global epoch, or agent version changed during async work."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(detail)
        self.reason_code = reason_code
        self.detail = detail


def _capture_guard_snapshot(
    session: Session,
    task_id: str,
    scope_id: str,
    *,
    required_states: set[str] | None = None,
    agent_ids: list[str] | None = None,
) -> dict[str, Any]:
    sys_state = session.get(SystemState, 1)
    if sys_state is None or sys_state.stopped:
        raise StaleTokenError("SYSTEM_STOPPED", "Global emergency stop is active.")
    task = session.get(Task, task_id)
    if task is None or task.scope_id != scope_id:
        raise StaleTokenError("NOT_FOUND", "Task missing from scope.")
    if required_states and task.state not in required_states:
        raise StaleTokenError(
            "STALE_STATE",
            f"Task moved to '{task.state}' (expected one of {sorted(required_states)}).",
        )
    versions: dict[str, int] = {}
    for aid in agent_ids or []:
        agent = session.get(Agent, aid)
        if agent is None or agent.status != "active":
            raise StaleTokenError("AGENT_DISABLED", f"Agent '{aid}' is no longer active.")
        versions[aid] = agent.version
    return {
        "epoch": sys_state.epoch,
        "revision": task.revision,
        "state": task.state,
        "agent_versions": versions,
    }


def _verify_guard_snapshot(
    session: Session,
    task_id: str,
    scope_id: str,
    snap: dict[str, Any],
    *,
    required_states: set[str] | None = None,
) -> Task:
    sys_state = session.get(SystemState, 1)
    if sys_state is None or sys_state.stopped:
        raise StaleTokenError("SYSTEM_STOPPED", "Global emergency stop is active.")
    if sys_state.epoch != snap["epoch"]:
        raise StaleTokenError("STALE_EPOCH", f"Global epoch changed ({snap['epoch']} -> {sys_state.epoch}).")
    task = session.get(Task, task_id)
    if task is None or task.scope_id != scope_id:
        raise StaleTokenError("NOT_FOUND", "Task missing from scope.")
    if task.revision != snap["revision"]:
        raise StaleTokenError("STALE_REVISION", f"Task revision changed ({snap['revision']} -> {task.revision}).")
    if required_states and task.state not in required_states:
        raise StaleTokenError("STALE_STATE", f"Task state changed to '{task.state}'.")
    for aid, ver in snap["agent_versions"].items():
        agent = session.get(Agent, aid)
        if agent is None or agent.status != "active":
            raise StaleTokenError("AGENT_DISABLED", f"Assigned agent '{aid}' is no longer active.")
        if agent.version != ver:
            raise StaleTokenError("STALE_AGENT_VERSION", f"Assigned agent '{aid}' version changed ({ver} -> {agent.version}).")
    return task


def _record_discard(
    db: Database,
    *,
    scope_id: str,
    task_id: str,
    stage: str,
    reason_code: str,
    detail: str,
    run_id: str | None = None,
) -> None:
    with db.write_tx() as session:
        record_event(
            session,
            scope_id=scope_id,
            task_id=task_id,
            run_id=run_id,
            actor_kind="system",
            actor_id="coordinator",
            event_type="response.discarded",
            severity="warning",
            reason_code=reason_code,
            summary=f"Discarded in-flight '{stage}' output: {detail}",
            correlation_id=task_id,
            details={"stage": stage, "reason_code": reason_code},
        )


def _block_task(
    db: Database,
    *,
    scope_id: str,
    task_id: str,
    reason_code: str,
    reason: str,
    expected_revision: int | None = None,
    expected_epoch: int | None = None,
    run_id: str | None = None,
    severity: str = "warning",
) -> None:
    with db.write_tx() as session:
        sys_state = session.get(SystemState, 1)
        if sys_state and sys_state.stopped:
            return
        if expected_epoch is not None and sys_state and sys_state.epoch != expected_epoch:
            return
        task = session.get(Task, task_id)
        if task is None or task.scope_id != scope_id:
            return
        if task.state in {"cancelled", "completed", "paused"}:
            return
        if expected_revision is not None and task.revision != expected_revision:
            return
        task.state = "blocked"
        task.reason_code = reason_code
        task.reason = reason[:500]
        task.revision += 1
        task.updated_at = utc_now_iso()
        record_event(
            session,
            scope_id=scope_id,
            task_id=task_id,
            run_id=run_id,
            actor_kind="system",
            actor_id="coordinator",
            event_type="task.blocked",
            severity=severity,
            reason_code=reason_code,
            summary=f"Task blocked: {reason}",
            correlation_id=task_id,
            details={"checkpoint": task.checkpoint, "revision": task.revision},
        )


def create_task_record(
    db: Database,
    settings: Settings,
    *,
    scope_id: str,
    operator_id: str,
    dataset_id: str,
    description: str,
    weights: dict[str, int],
    quality_floor: int = 0,
    mode: str = "mock",
    creation_key: str | None = None,
    parent_task_id: str | None = None,
    custom_dataset: dict[str, Any] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Validate, freeze inputs, check active gate, and persist a new queued task."""
    check_supported_task_description(description)

    if mode not in {"mock", "live"}:
        raise AppError("VALIDATION_ERROR", f"Unsupported mode '{mode}'.", status_code=422)
    if mode == "live" and not settings.live_available:
        raise AppError(
            "MODEL_ERROR",
            "Live mode is unavailable because no authorized LLM provider credentials are configured. Never silently switching to mock.",
            status_code=503,
        )

    raw_ds = custom_dataset if custom_dataset is not None else get_dataset(dataset_id)
    if raw_ds is None:
        raise AppError(
            "VALIDATION_ERROR",
            f"Unknown synthetic dataset '{dataset_id}'.",
            status_code=422,
            field_errors={"dataset_id": "Unknown dataset fixture."},
        )

    frozen = validate_quote_set(raw_ds, weights, quality_floor)
    policy_version = get_policy_version()
    input_digest = compute_input_digest(frozen, weights, quality_floor, policy_version)
    ckey = creation_key or str(uuid.uuid4())
    task_id = str(uuid.uuid4())
    now = utc_now_iso()

    with db.write_tx() as session:
        sys_state = session.get(SystemState, 1)
        if sys_state and sys_state.stopped:
            raise AppError(
                "SYSTEM_STOPPED",
                "Global emergency stop is active. Resume explicitly before creating new tasks.",
                status_code=409,
            )

        existing = session.execute(
            select(Task).where(Task.operator_id == operator_id, Task.creation_key == ckey)
        ).scalar_one_or_none()
        if existing is not None:
            return serialize_task_summary(existing)

        if parent_task_id:
            parent = session.get(Task, parent_task_id)
            if parent is None or parent.scope_id != scope_id:
                raise AppError("NOT_FOUND", "Parent task not found in this scope.", status_code=404)

        task = Task(
            id=task_id,
            scope_id=scope_id,
            operator_id=operator_id,
            creation_key=ckey,
            parent_task_id=parent_task_id,
            dataset_id=frozen["id"],
            description=description.strip(),
            frozen_dataset_json=json.dumps(frozen, separators=(",", ":"), sort_keys=True),
            input_digest=input_digest,
            weights_json=json.dumps(
                {"cost": int(weights["cost"]), "quality": int(weights["quality"]), "speed": int(weights["speed"])},
                separators=(",", ":"),
                sort_keys=True,
            ),
            quality_floor=int(quality_floor),
            policy_version=policy_version,
            mode=mode,
            state="queued",
            checkpoint="task.created",
            revision=1,
            model_calls_used=0,
            created_at=now,
            updated_at=now,
        )
        session.add(task)
        session.flush()

        ev = record_event(
            session,
            scope_id=scope_id,
            task_id=task_id,
            run_id=run_id,
            actor_kind="operator",
            actor_id=operator_id,
            event_type="task.created",
            severity="info",
            reason_code="CREATED",
            summary=f"Created task using dataset '{frozen['id']}' in '{mode}' mode (weights {weights['cost']}/{weights['quality']}/{weights['speed']}, floor {quality_floor}).",
            evidence_ref=input_digest,
            correlation_id=task_id,
            details={
                "dataset_id": frozen["id"],
                "input_digest": input_digest,
                "weights": weights,
                "quality_floor": quality_floor,
                "mode": mode,
                "parent_task_id": parent_task_id,
            },
        )
        return {
            "id": task.id,
            "scope_id": task.scope_id,
            "state": task.state,
            "checkpoint": task.checkpoint,
            "revision": task.revision,
            "input_digest": task.input_digest,
            "dataset_id": task.dataset_id,
            "mode": task.mode,
            "policy_version": task.policy_version,
            "event_cursor": ev.seq,
            "created_at": task.created_at,
        }


def _discover_and_assign_with_recheck(
    session: Session,
    *,
    scope_id: str,
    task: Task,
    target_role: str,
    initiator_label: str,
    initiator_agent_id: str | None = None,
    min_reputation: int | None = None,
) -> tuple[bool, TaskParticipant | None, str | None]:
    """Run discovery, recheck eligibility under write guard, retry once if stale."""
    for _attempt in range(2):
        _disc, res = record_discovery_in_tx(
            session,
            scope_id=scope_id,
            task=task,
            initiator=initiator_label,
            initiator_agent_id=initiator_agent_id,
            target_role=target_role,
            min_reputation=min_reputation,
            correlation_id=task.id,
        )
        chosen_id = res["chosen_id"]
        if chosen_id is None:
            return False, None, f"No eligible '{target_role}' candidate found in scope."
        ok, part, _reasons = verify_and_assign_candidate_in_tx(
            session,
            scope_id=scope_id,
            task=task,
            target_role=target_role,
            candidate_id=chosen_id,
            initiator_label=initiator_label,
            initiator_agent_id=initiator_agent_id,
            min_reputation=min_reputation,
        )
        if ok and part is not None:
            return True, part, None
    return False, None, f"Selected '{target_role}' candidate became ineligible during assignment."


def _get_participant(session: Session, task_id: str, role: str) -> TaskParticipant | None:
    return session.execute(
        select(TaskParticipant).where(TaskParticipant.task_id == task_id, TaskParticipant.role == role)
    ).scalar_one_or_none()


async def run_task_workflow(
    db: Database,
    keystore: KeyStore,
    settings: Settings,
    *,
    task_id: str,
    scope_id: str = "normal",
    adapter: ModelAdapter | None = None,
    clock_fn: Callable[[], datetime] | None = None,
    run_id: str | None = None,
    analysis_tamper_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    on_before_commit_hook: Callable[[str], Any] | None = None,
    on_completion_tx: Callable[[Session, Task, list[TaskParticipant], Contribution], None] | None = None,
    on_rejection_tx: Callable[[Session, Task, str, Validation, Contribution], None] | None = None,
) -> dict[str, Any]:
    """Execute or resume a task through all ten signed, audited workflow steps.

    Supports durable checkpoints: resuming a paused or retried task continues from
    the last committed step without duplicating prior accepted messages or work.
    """
    eff_clock = clock_fn or (lambda: datetime.now(timezone.utc))

    # Load task metadata for adapter creation (read-only).
    with db.read_session() as session:
        t0 = session.get(Task, task_id)
        if t0 is None or t0.scope_id != scope_id:
            return {"task_id": task_id, "state": "not_found"}
        if t0.state in {"cancelled", "completed", "needs_correction", "paused"}:
            return {"task_id": task_id, "state": t0.state, "checkpoint": t0.checkpoint}
        task_mode = t0.mode

    try:
        model_adapter = adapter or create_model_adapter(settings, task_mode)
    except AppError as exc:
        _block_task(db, scope_id=scope_id, task_id=task_id, reason_code=exc.code, reason=exc.message, run_id=run_id)
        return {"task_id": task_id, "state": "blocked", "reason_code": exc.code}

    # --- STEP 2: Discover & assign Analyst ---
    try:
        with db.write_tx() as session:
            snap = _capture_guard_snapshot(session, task_id, scope_id, required_states={"queued", "analyzing", "verifying", "reporting"})
            task = session.get(Task, task_id)
            assert task is not None
            analyst_part = _get_participant(session, task_id, "analyst")
            if analyst_part is None:
                record_event(
                    session,
                    scope_id=scope_id,
                    task_id=task_id,
                    run_id=run_id,
                    actor_kind="system",
                    actor_id="coordinator",
                    event_type="task.started",
                    severity="info",
                    reason_code="STARTED",
                    summary=f"Workflow started for task '{task_id[:8]}' in '{task.mode}' mode.",
                    correlation_id=task_id,
                )
                ok, analyst_part, err = _discover_and_assign_with_recheck(
                    session,
                    scope_id=scope_id,
                    task=task,
                    target_role="analyst",
                    initiator_label="coordinator",
                )
                if not ok or analyst_part is None:
                    task.state = "blocked"
                    task.reason_code = "NO_ELIGIBLE_CANDIDATE"
                    task.reason = err
                    task.revision += 1
                    task.updated_at = utc_now_iso()
                    record_event(
                        session,
                        scope_id=scope_id,
                        task_id=task_id,
                        run_id=run_id,
                        actor_kind="system",
                        actor_id="coordinator",
                        event_type="task.blocked",
                        severity="warning",
                        reason_code="NO_ELIGIBLE_CANDIDATE",
                        summary=err or "No eligible Analyst candidate.",
                        correlation_id=task_id,
                    )
                    return {"task_id": task_id, "state": "blocked", "reason_code": "NO_ELIGIBLE_CANDIDATE"}
                task.state = "analyzing"
                task.checkpoint = "analyst.assigned"
                task.revision += 1
                task.updated_at = utc_now_iso()
            analyst_id = analyst_part.agent_id
            checkpoint = task.checkpoint
    except StaleTokenError as st:
        _record_discard(db, scope_id=scope_id, task_id=task_id, stage="analyst.assign", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
        return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

    # --- STEP 3: Analyst calculation & model reasoning (NO DB LOCK HELD DURING MODEL CALL) ---
    if checkpoint == "analyst.assigned":
        with db.read_session() as session:
            try:
                guard = _capture_guard_snapshot(session, task_id, scope_id, required_states={"analyzing"}, agent_ids=[analyst_id])
            except StaleTokenError as st:
                return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}
            task = session.get(Task, task_id)
            assert task is not None
            if task.model_calls_used >= settings.max_model_calls:
                _block_task(db, scope_id=scope_id, task_id=task_id, reason_code="BUDGET_EXHAUSTED", reason="Task-wide model call budget exhausted.", expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
                return {"task_id": task_id, "state": "blocked", "reason_code": "BUDGET_EXHAUSTED"}
            raw_calc = analyst_compute_from_task(task)
            if analysis_tamper_fn is not None:
                raw_calc = analysis_tamper_fn(raw_calc)
            analyst_ctx = {
                "description": task.description,
                "weights": json.loads(task.weights_json),
                "quality_floor": task.quality_floor,
                "calculation": raw_calc,
            }
            calls_before = task.model_calls_used

        try:
            plan_out, meta = await model_adapter.generate_structured(
                role="analyst",
                context=analyst_ctx,
                output_schema=AnalystPlanOutput,
                timeout_seconds=settings.llm_timeout_seconds,
            )
        except asyncio.CancelledError:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="analyst.model", reason_code="TASK_CANCELLED", detail="Coroutine cancelled during Analyst inference.", run_id=run_id)
            return {"task_id": task_id, "state": "cancelled"}
        except AppError as exc:
            _block_task(db, scope_id=scope_id, task_id=task_id, reason_code=exc.code, reason=exc.message, expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
            return {"task_id": task_id, "state": "blocked", "reason_code": exc.code}

        try:
            with db.write_tx() as session:
                task = _verify_guard_snapshot(session, task_id, scope_id, guard, required_states={"analyzing"})
                task.model_calls_used = calls_before + meta.attempts
                contrib_payload = {
                    "kind": "analysis",
                    "intent": plan_out.intent,
                    "tool_plan": list(plan_out.tool_plan),
                    "explanation": plan_out.explanation,
                    "cited_fact_refs": list(plan_out.cited_fact_refs),
                    "calculation": raw_calc,
                    "model_meta": meta.model_dump(),
                }
                contrib_id = str(uuid.uuid4())
                art_digest = sha256_digest(contrib_payload)
                contrib = Contribution(
                    id=contrib_id,
                    scope_id=scope_id,
                    task_id=task_id,
                    actor_id=analyst_id,
                    kind="analysis",
                    input_digest=task.input_digest,
                    artifact_digest=art_digest,
                    payload_json=json.dumps(contrib_payload, separators=(",", ":"), sort_keys=True),
                    status="submitted",
                    created_at=utc_now_iso(),
                )
                session.add(contrib)
                part = _get_participant(session, task_id, "analyst")
                if part:
                    part.contribution_ref = contrib_id
                task.checkpoint = "analysis.submitted"
                task.revision += 1
                task.updated_at = utc_now_iso()
                record_event(
                    session,
                    scope_id=scope_id,
                    task_id=task_id,
                    run_id=run_id,
                    actor_kind="agent",
                    actor_id=analyst_id,
                    event_type="contribution.submitted",
                    severity="info",
                    reason_code="SUBMITTED",
                    summary=f"Analyst submitted calculation (winner={raw_calc.get('winner_id')}, mode={meta.mode}, {meta.duration_ms}ms).",
                    evidence_ref=contrib_id,
                    correlation_id=task_id,
                    details={"contribution_id": contrib_id, "artifact_digest": art_digest, "model_meta": meta.model_dump()},
                )
                checkpoint = task.checkpoint
        except StaleTokenError as st:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="analyst.commit", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
            return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

    # --- STEP 4 & 5: Analyst discovers Verifier & sends signed analysis handoff ---
    if checkpoint == "analysis.submitted":
        try:
            with db.write_tx() as session:
                guard = _capture_guard_snapshot(session, task_id, scope_id, required_states={"analyzing"}, agent_ids=[analyst_id])
                task = session.get(Task, task_id)
                assert task is not None
                verifier_part = _get_participant(session, task_id, "verifier")
                if verifier_part is None:
                    ok, verifier_part, err = _discover_and_assign_with_recheck(
                        session,
                        scope_id=scope_id,
                        task=task,
                        target_role="verifier",
                        initiator_label="analyst",
                        initiator_agent_id=analyst_id,
                    )
                    if not ok or verifier_part is None:
                        task.state = "blocked"
                        task.reason_code = "NO_ELIGIBLE_CANDIDATE"
                        task.reason = err
                        task.revision += 1
                        task.updated_at = utc_now_iso()
                        record_event(
                            session,
                            scope_id=scope_id,
                            task_id=task_id,
                            run_id=run_id,
                            actor_kind="system",
                            actor_id="coordinator",
                            event_type="task.blocked",
                            severity="warning",
                            reason_code="NO_ELIGIBLE_CANDIDATE",
                            summary=err or "No eligible Verifier candidate.",
                            correlation_id=task_id,
                        )
                        return {"task_id": task_id, "state": "blocked", "reason_code": "NO_ELIGIBLE_CANDIDATE"}
                verifier_id = verifier_part.agent_id
                analyst_part = _get_participant(session, task_id, "analyst")
                assert analyst_part and analyst_part.contribution_ref
                analysis_contrib = session.get(Contribution, analyst_part.contribution_ref)
                assert analysis_contrib is not None
                analysis_id = analysis_contrib.id
                analysis_digest = analysis_contrib.artifact_digest
                input_digest = task.input_digest
                expected_rev = task.revision
                expected_epoch = guard["epoch"]
                sender_ver = guard["agent_versions"][analyst_id]
        except StaleTokenError as st:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="verifier.assign", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
            return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

        envelope = sign_runtime_handoff(
            keystore,
            sender_id=analyst_id,
            recipient_id=verifier_id,
            task_id=task_id,
            kind="analysis",
            payload={
                "contribution_id": analysis_id,
                "input_digest": input_digest,
                "artifact_digest": analysis_digest,
            },
            clock_fn=eff_clock,
        )
        msg_res = accept_handoff_message(
            db,
            scope_id=scope_id,
            envelope_dict=envelope,
            clock_fn=eff_clock,
            expected_task_revision=expected_rev,
            expected_epoch=expected_epoch,
            expected_sender_version=sender_ver,
            run_id=run_id,
            correlation_id=task_id,
        )
        if not msg_res.accepted:
            if msg_res.reason_code in {"SYSTEM_STOPPED", "STALE_EPOCH", "STALE_REVISION"}:
                _record_discard(db, scope_id=scope_id, task_id=task_id, stage="analysis.handoff", reason_code=msg_res.reason_code, detail=msg_res.message, run_id=run_id)
                return {"task_id": task_id, "state": "discarded", "reason_code": msg_res.reason_code}
            _block_task(db, scope_id=scope_id, task_id=task_id, reason_code=msg_res.reason_code, reason=msg_res.message, run_id=run_id)
            return {"task_id": task_id, "state": "blocked", "reason_code": msg_res.reason_code}

        try:
            with db.write_tx() as session:
                task = _verify_guard_snapshot(
                    session,
                    task_id,
                    scope_id,
                    {"epoch": expected_epoch, "revision": expected_rev, "agent_versions": {analyst_id: sender_ver}},
                    required_states={"analyzing"},
                )
                analysis_contrib = session.get(Contribution, analysis_id)
                if analysis_contrib:
                    analysis_contrib.source_message_id = msg_res.message_id
                task.state = "verifying"
                task.checkpoint = "analysis.handed_off"
                task.revision += 1
                task.updated_at = utc_now_iso()
                checkpoint = task.checkpoint
        except StaleTokenError as st:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="analysis.handoff.advance", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
            return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

    # --- STEP 6: Verifier independent check + model explanation ---
    if checkpoint == "analysis.handed_off":
        with db.read_session() as session:
            vpart = _get_participant(session, task_id, "verifier")
            apart = _get_participant(session, task_id, "analyst")
            if not vpart or not apart or not apart.contribution_ref:
                _block_task(db, scope_id=scope_id, task_id=task_id, reason_code="CONTRIBUTION_UNKNOWN", reason="Missing assigned verifier or analysis contribution.", run_id=run_id)
                return {"task_id": task_id, "state": "blocked", "reason_code": "CONTRIBUTION_UNKNOWN"}
            verifier_id = vpart.agent_id
            analyst_id = apart.agent_id
            analysis_id = apart.contribution_ref
            try:
                guard = _capture_guard_snapshot(session, task_id, scope_id, required_states={"verifying"}, agent_ids=[verifier_id])
            except StaleTokenError as st:
                return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}
            task = session.get(Task, task_id)
            assert task is not None
            if task.model_calls_used >= settings.max_model_calls:
                _block_task(db, scope_id=scope_id, task_id=task_id, reason_code="BUDGET_EXHAUSTED", reason="Task-wide model call budget exhausted.", expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
                return {"task_id": task_id, "state": "blocked", "reason_code": "BUDGET_EXHAUSTED"}
            analysis_contrib = session.get(Contribution, analysis_id)
            assert analysis_contrib is not None
            submitted_payload = json.loads(analysis_contrib.payload_json)
            ver_result = verifier_check_contribution(task, analysis_id, submitted_payload)
            calls_before = task.model_calls_used

        try:
            ver_out, meta = await model_adapter.generate_structured(
                role="verifier",
                context={
                    "decision": ver_result["decision"],
                    "discrepancies": ver_result["discrepancies"],
                    "expected": ver_result["expected"],
                },
                output_schema=VerifierNarrativeOutput,
                timeout_seconds=settings.llm_timeout_seconds,
            )
        except asyncio.CancelledError:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="verifier.model", reason_code="TASK_CANCELLED", detail="Coroutine cancelled during Verifier inference.", run_id=run_id)
            return {"task_id": task_id, "state": "cancelled"}
        except AppError as exc:
            _block_task(db, scope_id=scope_id, task_id=task_id, reason_code=exc.code, reason=exc.message, expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
            return {"task_id": task_id, "state": "blocked", "reason_code": exc.code}

        try:
            with db.write_tx() as session:
                task = _verify_guard_snapshot(session, task_id, scope_id, guard, required_states={"verifying"})
                task.model_calls_used = calls_before + meta.attempts
                analysis_contrib = session.get(Contribution, analysis_id)
                assert analysis_contrib is not None
                val_id = str(uuid.uuid4())
                if ver_result["decision"] == "rejected":
                    analysis_contrib.status = "quarantined"
                    val = Validation(
                        id=val_id,
                        scope_id=scope_id,
                        task_id=task_id,
                        contribution_id=analysis_id,
                        verifier_id=verifier_id,
                        input_digest=task.input_digest,
                        decision="rejected",
                        discrepancies_json=json.dumps(ver_result["discrepancies"], separators=(",", ":"), sort_keys=True),
                        explanation=ver_out.explanation,
                        created_at=utc_now_iso(),
                    )
                    session.add(val)
                    session.flush()
                    task.state = "needs_correction"
                    task.checkpoint = "validation.rejected"
                    task.reason_code = ver_result["reason_code"]
                    task.reason = f"Independent verification quarantined contribution with {len(ver_result['discrepancies'])} discrepancy(ies)."
                    task.revision += 1
                    task.updated_at = utc_now_iso()
                    record_event(
                        session,
                        scope_id=scope_id,
                        task_id=task_id,
                        run_id=run_id,
                        actor_kind="agent",
                        actor_id=verifier_id,
                        event_type="validation.rejected",
                        severity="security",
                        reason_code="CALCULATION_MISMATCH",
                        summary=ver_out.explanation,
                        evidence_ref=val_id,
                        correlation_id=task_id,
                        details={
                            "validation_id": val_id,
                            "contribution_id": analysis_id,
                            "discrepancy_count": len(ver_result["discrepancies"]),
                            "first_discrepancy": ver_result["discrepancies"][0] if ver_result["discrepancies"] else None,
                        },
                    )
                    if on_rejection_tx is not None:
                        on_rejection_tx(session, task, analyst_id, val, analysis_contrib)
                    return {
                        "task_id": task_id,
                        "state": "needs_correction",
                        "validation_id": val_id,
                        "discrepancies": ver_result["discrepancies"],
                    }

                # Approved branch.
                analysis_contrib.status = "approved"
                snap_ref = f"snap-{val_id}"
                val = Validation(
                    id=val_id,
                    scope_id=scope_id,
                    task_id=task_id,
                    contribution_id=analysis_id,
                    verifier_id=verifier_id,
                    input_digest=task.input_digest,
                    decision="approved",
                    discrepancies_json="[]",
                    approved_snapshot_ref=snap_ref,
                    approved_snapshot_digest=ver_result["approved_snapshot_digest"],
                    approved_snapshot_json=json.dumps(ver_result["approved_snapshot"], separators=(",", ":"), sort_keys=True),
                    explanation=ver_out.explanation,
                    created_at=utc_now_iso(),
                )
                session.add(val)
                vpart = _get_participant(session, task_id, "verifier")
                if vpart:
                    vpart.contribution_ref = None  # Will link verified contribution after handoff.
                task.checkpoint = "validation.approved"
                task.revision += 1
                task.updated_at = utc_now_iso()
                record_event(
                    session,
                    scope_id=scope_id,
                    task_id=task_id,
                    run_id=run_id,
                    actor_kind="agent",
                    actor_id=verifier_id,
                    event_type="validation.approved",
                    severity="info",
                    reason_code="VERIFIED",
                    summary=ver_out.explanation,
                    evidence_ref=val_id,
                    correlation_id=task_id,
                    details={
                        "validation_id": val_id,
                        "approved_snapshot_ref": snap_ref,
                        "approved_snapshot_digest": ver_result["approved_snapshot_digest"],
                        "model_meta": meta.model_dump(),
                    },
                )
                checkpoint = task.checkpoint
        except StaleTokenError as st:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="verifier.commit", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
            return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

    # --- STEP 7 & 8a: Verifier discovers Reporter & sends signed verified handoff ---
    if checkpoint == "validation.approved":
        try:
            with db.write_tx() as session:
                vpart = _get_participant(session, task_id, "verifier")
                assert vpart is not None
                verifier_id = vpart.agent_id
                guard = _capture_guard_snapshot(session, task_id, scope_id, required_states={"verifying"}, agent_ids=[verifier_id])
                task = session.get(Task, task_id)
                assert task is not None
                val = session.execute(
                    select(Validation).where(Validation.task_id == task_id, Validation.decision == "approved").order_by(Validation.created_at.desc())
                ).scalar_one_or_none()
                assert val and val.approved_snapshot_ref and val.approved_snapshot_digest
                r_part = _get_participant(session, task_id, "reporter")
                if r_part is None:
                    ok, r_part, err = _discover_and_assign_with_recheck(
                        session,
                        scope_id=scope_id,
                        task=task,
                        target_role="reporter",
                        initiator_label="verifier",
                        initiator_agent_id=verifier_id,
                    )
                    if not ok or r_part is None:
                        task.state = "blocked"
                        task.reason_code = "NO_ELIGIBLE_CANDIDATE"
                        task.reason = err
                        task.revision += 1
                        task.updated_at = utc_now_iso()
                        record_event(
                            session,
                            scope_id=scope_id,
                            task_id=task_id,
                            run_id=run_id,
                            actor_kind="system",
                            actor_id="coordinator",
                            event_type="task.blocked",
                            severity="warning",
                            reason_code="NO_ELIGIBLE_CANDIDATE",
                            summary=err or "No eligible Reporter candidate.",
                            correlation_id=task_id,
                        )
                        return {"task_id": task_id, "state": "blocked", "reason_code": "NO_ELIGIBLE_CANDIDATE"}
                reporter_id = r_part.agent_id

                # Record Verifier's immutable verified-snapshot contribution for message digest binding & peer review.
                ver_contrib = session.execute(
                    select(Contribution).where(Contribution.task_id == task_id, Contribution.kind == "verified")
                ).scalar_one_or_none()
                if ver_contrib is None:
                    ver_payload = {
                        "validation_id": val.id,
                        "approved_snapshot_ref": val.approved_snapshot_ref,
                        "approved_snapshot_digest": val.approved_snapshot_digest,
                        "input_digest": task.input_digest,
                    }
                    ver_contrib = Contribution(
                        id=str(uuid.uuid4()),
                        scope_id=scope_id,
                        task_id=task_id,
                        actor_id=verifier_id,
                        kind="verified",
                        input_digest=task.input_digest,
                        artifact_digest=sha256_digest(ver_payload),
                        payload_json=json.dumps(ver_payload, separators=(",", ":"), sort_keys=True),
                        status="approved",
                        created_at=utc_now_iso(),
                    )
                    session.add(ver_contrib)
                    session.flush()
                vpart.contribution_ref = ver_contrib.id

                ver_contrib_id = ver_contrib.id
                ver_contrib_digest = ver_contrib.artifact_digest
                snap_ref = val.approved_snapshot_ref
                snap_digest = val.approved_snapshot_digest
                input_digest = task.input_digest
                expected_rev = task.revision
                expected_epoch = guard["epoch"]
                sender_ver = guard["agent_versions"][verifier_id]
        except StaleTokenError as st:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="reporter.assign", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
            return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

        envelope = sign_runtime_handoff(
            keystore,
            sender_id=verifier_id,
            recipient_id=reporter_id,
            task_id=task_id,
            kind="verified",
            payload={
                "contribution_id": ver_contrib_id,
                "approved_snapshot_ref": snap_ref,
                "approved_snapshot_digest": snap_digest,
                "input_digest": input_digest,
                "artifact_digest": ver_contrib_digest,
            },
            clock_fn=eff_clock,
        )
        msg_res = accept_handoff_message(
            db,
            scope_id=scope_id,
            envelope_dict=envelope,
            clock_fn=eff_clock,
            expected_task_revision=expected_rev,
            expected_epoch=expected_epoch,
            expected_sender_version=sender_ver,
            run_id=run_id,
            correlation_id=task_id,
        )
        if not msg_res.accepted:
            if msg_res.reason_code in {"SYSTEM_STOPPED", "STALE_EPOCH", "STALE_REVISION"}:
                _record_discard(db, scope_id=scope_id, task_id=task_id, stage="verified.handoff", reason_code=msg_res.reason_code, detail=msg_res.message, run_id=run_id)
                return {"task_id": task_id, "state": "discarded", "reason_code": msg_res.reason_code}
            _block_task(db, scope_id=scope_id, task_id=task_id, reason_code=msg_res.reason_code, reason=msg_res.message, run_id=run_id)
            return {"task_id": task_id, "state": "blocked", "reason_code": msg_res.reason_code}

        try:
            with db.write_tx() as session:
                task = _verify_guard_snapshot(
                    session,
                    task_id,
                    scope_id,
                    {"epoch": expected_epoch, "revision": expected_rev, "agent_versions": {verifier_id: sender_ver}},
                    required_states={"verifying"},
                )
                vc = session.get(Contribution, ver_contrib_id)
                if vc:
                    vc.source_message_id = msg_res.message_id
                task.state = "reporting"
                task.checkpoint = "verified.handed_off"
                task.revision += 1
                task.updated_at = utc_now_iso()
                checkpoint = task.checkpoint
        except StaleTokenError as st:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="verified.handoff.advance", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
            return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

    # --- STEP 8b & 9: Reporter builds grounded report + atomic completion transaction ---
    if checkpoint == "verified.handed_off":
        with db.read_session() as session:
            r_part = _get_participant(session, task_id, "reporter")
            if not r_part:
                _block_task(db, scope_id=scope_id, task_id=task_id, reason_code="PERMISSION_DENIED", reason="Reporter missing.", run_id=run_id)
                return {"task_id": task_id, "state": "blocked", "reason_code": "PERMISSION_DENIED"}
            reporter_id = r_part.agent_id
            try:
                guard = _capture_guard_snapshot(session, task_id, scope_id, required_states={"reporting"}, agent_ids=[reporter_id])
            except StaleTokenError as st:
                return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}
            task = session.get(Task, task_id)
            assert task is not None
            if task.model_calls_used >= settings.max_model_calls:
                _block_task(db, scope_id=scope_id, task_id=task_id, reason_code="BUDGET_EXHAUSTED", reason="Task-wide model call budget exhausted.", expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
                return {"task_id": task_id, "state": "blocked", "reason_code": "BUDGET_EXHAUSTED"}
            val = session.execute(
                select(Validation).where(Validation.task_id == task_id, Validation.decision == "approved").order_by(Validation.created_at.desc())
            ).scalar_one_or_none()
            if val is None or not val.approved_snapshot_json or not val.approved_snapshot_digest or not val.approved_snapshot_ref:
                _block_task(db, scope_id=scope_id, task_id=task_id, reason_code="REPORT_UNAVAILABLE", reason="Approved verification snapshot missing.", expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
                return {"task_id": task_id, "state": "blocked", "reason_code": "REPORT_UNAVAILABLE"}
            approved_snapshot = json.loads(val.approved_snapshot_json)
            snap_digest = val.approved_snapshot_digest
            snap_ref = val.approved_snapshot_ref
            task_desc = task.description
            calls_before = task.model_calls_used
            mode_val = task.mode

        try:
            rep_out, meta = await model_adapter.generate_structured(
                role="reporter",
                context={"description": task_desc, "approved_snapshot": approved_snapshot},
                output_schema=ReporterNarrativeOutput,
                timeout_seconds=settings.llm_timeout_seconds,
            )
        except asyncio.CancelledError:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="reporter.model", reason_code="TASK_CANCELLED", detail="Coroutine cancelled during Reporter inference.", run_id=run_id)
            return {"task_id": task_id, "state": "cancelled"}
        except AppError as exc:
            _block_task(db, scope_id=scope_id, task_id=task_id, reason_code=exc.code, reason=exc.message, expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
            return {"task_id": task_id, "state": "blocked", "reason_code": exc.code}

        if on_before_commit_hook is not None:
            maybe = on_before_commit_hook("task.complete")
            if asyncio.iscoroutine(maybe):
                await maybe

        try:
            report_payload = reporter_assemble_from_snapshot(
                approved_snapshot=approved_snapshot,
                approved_snapshot_digest=snap_digest,
                approved_snapshot_ref=snap_ref,
                task_description=task_desc,
                narrative_summary=rep_out.narrative,
                cited_fact_refs=list(rep_out.cited_fact_refs),
                mode=mode_val,
            )
            report_payload["model_meta"] = meta.model_dump()
        except AppError as exc:
            _block_task(db, scope_id=scope_id, task_id=task_id, reason_code=exc.code, reason=exc.message, expected_revision=guard["revision"], expected_epoch=guard["epoch"], run_id=run_id)
            return {"task_id": task_id, "state": "blocked", "reason_code": exc.code}

        try:
            with db.write_tx() as session:
                task = _verify_guard_snapshot(session, task_id, scope_id, guard, required_states={"reporting"})
                task.model_calls_used = calls_before + meta.attempts
                rep_id = str(uuid.uuid4())
                rep_digest = sha256_digest(report_payload)
                rep_contrib = Contribution(
                    id=rep_id,
                    scope_id=scope_id,
                    task_id=task_id,
                    actor_id=reporter_id,
                    kind="report",
                    input_digest=task.input_digest,
                    artifact_digest=rep_digest,
                    payload_json=json.dumps(report_payload, separators=(",", ":"), sort_keys=True),
                    status="approved",
                    created_at=utc_now_iso(),
                )
                session.add(rep_contrib)
                session.flush()

                r_part = _get_participant(session, task_id, "reporter")
                if r_part:
                    r_part.contribution_ref = rep_id

                record_event(
                    session,
                    scope_id=scope_id,
                    task_id=task_id,
                    run_id=run_id,
                    actor_kind="agent",
                    actor_id=reporter_id,
                    event_type="report.ready",
                    severity="info",
                    reason_code="REPORT_READY",
                    summary=report_payload["recommendation"]["headline"],
                    evidence_ref=rep_id,
                    correlation_id=task_id,
                    details={"report_id": rep_id, "winner_id": report_payload["winner_id"], "digest": rep_digest},
                )

                task.result_ref = rep_id
                task.state = "completed"
                task.checkpoint = "task.completed"
                task.revision += 1
                task.updated_at = utc_now_iso()

                participants = list(
                    session.execute(select(TaskParticipant).where(TaskParticipant.task_id == task_id)).scalars().all()
                )
                if on_completion_tx is not None:
                    on_completion_tx(session, task, participants, rep_contrib)

                record_event(
                    session,
                    scope_id=scope_id,
                    task_id=task_id,
                    run_id=run_id,
                    actor_kind="system",
                    actor_id="coordinator",
                    event_type="task.completed",
                    severity="info",
                    reason_code="COMPLETED",
                    summary=f"Task completed with verified report '{rep_id[:8]}' (winner={report_payload['winner_id']}).",
                    evidence_ref=rep_id,
                    correlation_id=task_id,
                    details={"winner_id": report_payload["winner_id"], "model_calls_used": task.model_calls_used},
                )
                return {
                    "task_id": task_id,
                    "state": "completed",
                    "result_ref": rep_id,
                    "winner_id": report_payload["winner_id"],
                }
        except StaleTokenError as st:
            _record_discard(db, scope_id=scope_id, task_id=task_id, stage="task.complete", reason_code=st.reason_code, detail=st.detail, run_id=run_id)
            return {"task_id": task_id, "state": "discarded", "reason_code": st.reason_code}

    with db.read_session() as session:
        t = session.get(Task, task_id)
        return {"task_id": task_id, "state": t.state if t else "unknown", "checkpoint": t.checkpoint if t else None}


def serialize_task_summary(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "scope_id": task.scope_id,
        "parent_task_id": task.parent_task_id,
        "dataset_id": task.dataset_id,
        "description": task.description,
        "weights": json.loads(task.weights_json),
        "quality_floor": task.quality_floor,
        "policy_version": task.policy_version,
        "mode": task.mode,
        "state": task.state,
        "checkpoint": task.checkpoint,
        "revision": task.revision,
        "result_ref": task.result_ref,
        "reason": task.reason,
        "reason_code": task.reason_code,
        "model_calls_used": task.model_calls_used,
        "cancelled_by": task.cancelled_by,
        "cancelled_at": task.cancelled_at,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
    }


def serialize_task_detail(session: Session, task: Task) -> dict[str, Any]:
    summary = serialize_task_summary(task)
    summary["frozen_dataset"] = json.loads(task.frozen_dataset_json)
    summary["input_digest"] = task.input_digest

    parts = list(
        session.execute(select(TaskParticipant).where(TaskParticipant.task_id == task.id).order_by(TaskParticipant.assigned_at.asc())).scalars().all()
    )
    summary["participants"] = []
    for p in parts:
        ag = session.get(Agent, p.agent_id)
        summary["participants"].append(
            {
                "role": p.role,
                "agent_id": p.agent_id,
                "name": ag.name if ag else p.agent_id,
                "reputation": ag.reputation if ag else None,
                "status": ag.status if ag else None,
                "assigned_at": p.assigned_at,
                "contribution_ref": p.contribution_ref,
            }
        )

    contribs = list(
        session.execute(select(Contribution).where(Contribution.task_id == task.id).order_by(Contribution.created_at.asc())).scalars().all()
    )
    summary["contributions"] = [
        {
            "id": c.id,
            "actor_id": c.actor_id,
            "kind": c.kind,
            "status": c.status,
            "artifact_digest": c.artifact_digest,
            "source_message_id": c.source_message_id,
            "payload": json.loads(c.payload_json),
            "created_at": c.created_at,
        }
        for c in contribs
    ]

    vals = list(
        session.execute(select(Validation).where(Validation.task_id == task.id).order_by(Validation.created_at.asc())).scalars().all()
    )
    summary["validations"] = [
        {
            "id": v.id,
            "contribution_id": v.contribution_id,
            "verifier_id": v.verifier_id,
            "decision": v.decision,
            "discrepancies": json.loads(v.discrepancies_json),
            "approved_snapshot_ref": v.approved_snapshot_ref,
            "approved_snapshot_digest": v.approved_snapshot_digest,
            "explanation": v.explanation,
            "created_at": v.created_at,
        }
        for v in vals
    ]

    discs = list(
        session.execute(select(Discovery).where(Discovery.task_id == task.id).order_by(Discovery.created_at.asc())).scalars().all()
    )
    summary["discoveries"] = [
        {
            "id": d.id,
            "initiator": d.initiator,
            "initiator_agent_id": d.initiator_agent_id,
            "target_role": d.target_role,
            "chosen_id": d.chosen_id,
            "tie_break": d.tie_break,
            "request": json.loads(d.request_json),
            "candidates": json.loads(d.candidates_json),
            "created_at": d.created_at,
        }
        for d in discs
    ]

    msgs = list(
        session.execute(select(Message).where(Message.task_id == task.id).order_by(Message.accepted_at.asc())).scalars().all()
    )
    summary["messages"] = [
        {
            "id": m.id,
            "sender_id": m.sender_id,
            "recipient_id": m.recipient_id,
            "kind": m.kind,
            "nonce": m.nonce,
            "signed_at": m.signed_at,
            "digest": m.digest,
            "signature": m.signature,
            "verification": json.loads(m.verification_json),
            "accepted_at": m.accepted_at,
        }
        for m in msgs
    ]
    return summary
