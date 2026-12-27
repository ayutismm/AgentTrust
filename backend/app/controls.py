"""Human oversight controls: pause/resume/cancel/retry, agent disable, emergency stop, and startup recovery."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import get_high_watermark, record_event
from app.db import Database
from app.errors import AppError
from app.models import (
    Agent,
    LabRun,
    SystemState,
    Task,
    TaskParticipant,
    utc_now_iso,
)

UNFINISHED_STATES = {"queued", "analyzing", "verifying", "reporting", "paused", "blocked", "needs_correction"}
PAUSABLE_STATES = {"queued", "analyzing", "verifying", "reporting"}
ACTIVE_RUNTIME_STATES = {"queued", "analyzing", "verifying", "reporting"}


def _state_for_checkpoint(checkpoint: str) -> str:
    if checkpoint in {"task.created", "queued"}:
        return "queued"
    if checkpoint in {"analyst.assigned", "analysis.submitted"}:
        return "analyzing"
    if checkpoint in {"analysis.handed_off", "validation.approved"}:
        return "verifying"
    if checkpoint in {"verified.handed_off"}:
        return "reporting"
    return "queued"


def _require_not_stopped(session: Session) -> SystemState:
    sys_state = session.get(SystemState, 1)
    if sys_state is None or sys_state.stopped:
        raise AppError(
            "SYSTEM_STOPPED",
            "Global emergency stop is active. Resume explicitly before continuing.",
            status_code=409,
        )
    return sys_state


def pause_task(
    db: Database,
    *,
    scope_id: str,
    operator_id: str,
    task_id: str,
    expected_revision: int,
    reason: str | None = None,
) -> dict[str, Any]:
    with db.write_tx() as session:
        task = session.get(Task, task_id)
        if task is None or task.scope_id != scope_id:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        if task.revision != expected_revision:
            raise AppError("STALE_REVISION", f"Expected revision {expected_revision}, actual {task.revision}.", status_code=409)
        if task.state not in PAUSABLE_STATES:
            raise AppError("CONFLICT", f"Cannot pause task in state '{task.state}'.", status_code=409)
        task.state = "paused"
        task.reason_code = "PAUSED_BY_OPERATOR"
        task.reason = (reason or "Paused by operator.")[:256]
        task.revision += 1
        task.updated_at = utc_now_iso()
        ev = record_event(
            session,
            scope_id=scope_id,
            task_id=task.id,
            actor_kind="operator",
            actor_id=operator_id,
            event_type="task.paused",
            severity="info",
            reason_code="PAUSED_BY_OPERATOR",
            summary=f"Operator '{operator_id}' paused task at checkpoint '{task.checkpoint}'.",
            correlation_id=task.id,
            details={"checkpoint": task.checkpoint, "revision": task.revision, "reason": task.reason},
        )
        return {
            "id": task.id,
            "state": task.state,
            "checkpoint": task.checkpoint,
            "revision": task.revision,
            "event_cursor": ev.seq,
        }


def resume_task(
    db: Database,
    *,
    scope_id: str,
    operator_id: str,
    task_id: str,
    expected_revision: int,
) -> dict[str, Any]:
    with db.write_tx() as session:
        _require_not_stopped(session)
        task = session.get(Task, task_id)
        if task is None or task.scope_id != scope_id:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        if task.revision != expected_revision:
            raise AppError("STALE_REVISION", f"Expected revision {expected_revision}, actual {task.revision}.", status_code=409)
        if task.state != "paused":
            raise AppError("CONFLICT", f"Only paused tasks can be resumed (current: '{task.state}').", status_code=409)

        # Recheck eligibility of assigned participants; never silently substitute!
        parts = list(session.execute(select(TaskParticipant).where(TaskParticipant.task_id == task.id)).scalars().all())
        for part in parts:
            ag = session.get(Agent, part.agent_id)
            if ag is None or ag.status != "active" or ag.verification_state != "verified":
                task.state = "blocked"
                task.reason_code = "AGENT_DISABLED"
                task.reason = f"Assigned {part.role} '{ag.name if ag else part.agent_id}' is no longer active."
                task.revision += 1
                task.updated_at = utc_now_iso()
                ev = record_event(
                    session,
                    scope_id=scope_id,
                    task_id=task.id,
                    actor_kind="system",
                    actor_id="coordinator",
                    event_type="task.blocked",
                    severity="warning",
                    reason_code="AGENT_DISABLED",
                    summary=task.reason,
                    correlation_id=task.id,
                )
                return {
                    "id": task.id,
                    "state": task.state,
                    "checkpoint": task.checkpoint,
                    "revision": task.revision,
                    "event_cursor": ev.seq,
                    "reason_code": task.reason_code,
                    "reason": task.reason,
                }

        task.state = _state_for_checkpoint(task.checkpoint)
        task.reason_code = None
        task.reason = None
        task.revision += 1
        task.updated_at = utc_now_iso()
        ev = record_event(
            session,
            scope_id=scope_id,
            task_id=task.id,
            actor_kind="operator",
            actor_id=operator_id,
            event_type="task.resumed",
            severity="info",
            reason_code="RESUMED_BY_OPERATOR",
            summary=f"Operator '{operator_id}' resumed task from checkpoint '{task.checkpoint}' into '{task.state}'.",
            correlation_id=task.id,
            details={"checkpoint": task.checkpoint, "revision": task.revision, "state": task.state},
        )
        return {
            "id": task.id,
            "state": task.state,
            "checkpoint": task.checkpoint,
            "revision": task.revision,
            "event_cursor": ev.seq,
        }


def retry_blocked_task(
    db: Database,
    *,
    scope_id: str,
    operator_id: str,
    task_id: str,
    expected_revision: int,
) -> dict[str, Any]:
    with db.write_tx() as session:
        _require_not_stopped(session)
        task = session.get(Task, task_id)
        if task is None or task.scope_id != scope_id:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        if task.revision != expected_revision:
            raise AppError("STALE_REVISION", f"Expected revision {expected_revision}, actual {task.revision}.", status_code=409)
        if task.state != "blocked":
            raise AppError("CONFLICT", f"Only blocked tasks can be retried (current: '{task.state}').", status_code=409)

        parts = list(session.execute(select(TaskParticipant).where(TaskParticipant.task_id == task.id)).scalars().all())
        for part in parts:
            ag = session.get(Agent, part.agent_id)
            if ag is None or ag.status != "active" or ag.verification_state != "verified":
                raise AppError(
                    "AGENT_DISABLED",
                    f"Assigned {part.role} '{ag.name if ag else part.agent_id}' is disabled; start a new task instead.",
                    status_code=409,
                )

        task.state = _state_for_checkpoint(task.checkpoint)
        task.reason_code = None
        task.reason = None
        task.revision += 1
        task.updated_at = utc_now_iso()
        ev = record_event(
            session,
            scope_id=scope_id,
            task_id=task.id,
            actor_kind="operator",
            actor_id=operator_id,
            event_type="task.resumed",
            severity="info",
            reason_code="RETRIED_BY_OPERATOR",
            summary=f"Operator '{operator_id}' retried blocked task from checkpoint '{task.checkpoint}'.",
            correlation_id=task.id,
            details={"checkpoint": task.checkpoint, "revision": task.revision},
        )
        return {
            "id": task.id,
            "state": task.state,
            "checkpoint": task.checkpoint,
            "revision": task.revision,
            "event_cursor": ev.seq,
        }


def cancel_task(
    db: Database,
    *,
    scope_id: str,
    operator_id: str,
    task_id: str,
    reason: str = "Cancelled by operator.",
) -> dict[str, Any]:
    with db.write_tx() as session:
        task = session.get(Task, task_id)
        if task is None or task.scope_id != scope_id:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        if task.state == "completed":
            raise AppError("TASK_COMPLETED", "Completed tasks cannot be cancelled.", status_code=409)
        if task.state == "cancelled":
            return {
                "id": task.id,
                "state": task.state,
                "revision": task.revision,
                "cancelled_by": task.cancelled_by,
                "cancelled_at": task.cancelled_at,
                "reason": task.reason,
                "event_cursor": get_high_watermark(session, scope_id=scope_id),
                "already_cancelled": True,
            }

        now = utc_now_iso()
        task.state = "cancelled"
        task.cancelled_by = operator_id
        task.cancelled_at = now
        task.reason_code = "CANCELLED_BY_OPERATOR"
        task.reason = reason[:256]
        task.revision += 1
        task.updated_at = now
        ev = record_event(
            session,
            scope_id=scope_id,
            task_id=task.id,
            actor_kind="operator",
            actor_id=operator_id,
            event_type="task.cancelled",
            severity="warning",
            reason_code="CANCELLED_BY_OPERATOR",
            summary=f"Operator '{operator_id}' cancelled task: {task.reason}",
            correlation_id=task.id,
            details={"revision": task.revision, "cancelled_at": now, "reason": task.reason},
            created_at=now,
        )
        return {
            "id": task.id,
            "state": task.state,
            "revision": task.revision,
            "cancelled_by": task.cancelled_by,
            "cancelled_at": task.cancelled_at,
            "reason": task.reason,
            "event_cursor": ev.seq,
            "already_cancelled": False,
        }


def disable_agent(
    db: Database,
    *,
    scope_id: str,
    operator_id: str,
    agent_id: str,
    reason: str = "Disabled by operator.",
) -> dict[str, Any]:
    with db.write_tx() as session:
        agent = session.get(Agent, agent_id)
        if agent is None or agent.scope_id != scope_id:
            raise AppError("NOT_FOUND", "Agent not found in this scope.", status_code=404)

        affected_ids: list[str] = []
        if agent.status != "disabled":
            agent.status = "disabled"
            agent.availability = "unavailable"
            agent.disabled_reason = reason[:256]
            agent.version += 1

            record_event(
                session,
                scope_id=scope_id,
                actor_kind="operator",
                actor_id=operator_id,
                event_type="agent.disabled",
                severity="warning",
                reason_code="DISABLED_BY_OPERATOR",
                summary=f"Operator '{operator_id}' disabled agent '{agent.name}': {agent.disabled_reason}",
                evidence_ref=agent.id,
                correlation_id=agent.id,
                details={"agent_id": agent.id, "version": agent.version, "reason": agent.disabled_reason},
            )

        # Block any unfinished dependent tasks in scope (no silent substitution).
        part_task_ids = list(
            session.execute(select(TaskParticipant.task_id).where(TaskParticipant.agent_id == agent_id)).scalars().all()
        )
        now = utc_now_iso()
        for tid in set(part_task_ids):
            task = session.get(Task, tid)
            if task is not None and task.scope_id == scope_id and task.state in (ACTIVE_RUNTIME_STATES | {"paused"}):
                task.state = "blocked"
                task.reason_code = "AGENT_DISABLED"
                task.reason = f"Assigned agent '{agent.name}' was disabled by '{operator_id}'."
                task.revision += 1
                task.updated_at = now
                affected_ids.append(task.id)
                record_event(
                    session,
                    scope_id=scope_id,
                    task_id=task.id,
                    actor_kind="system",
                    actor_id="controls",
                    event_type="task.blocked",
                    severity="warning",
                    reason_code="AGENT_DISABLED",
                    summary=task.reason,
                    evidence_ref=agent.id,
                    correlation_id=task.id,
                    details={"disabled_agent_id": agent.id, "revision": task.revision},
                    created_at=now,
                )

        return {
            "agent_id": agent.id,
            "status": agent.status,
            "version": agent.version,
            "disabled_reason": agent.disabled_reason,
            "affected_task_ids": sorted(affected_ids),
            "event_cursor": get_high_watermark(session, scope_id=scope_id),
        }


def emergency_stop(
    db: Database,
    *,
    operator_id: str,
    reason: str = "Emergency stop triggered by operator.",
) -> dict[str, Any]:
    with db.write_tx() as session:
        now = utc_now_iso()
        sys_state = session.get(SystemState, 1)
        assert sys_state is not None
        sys_state.stopped = True
        sys_state.epoch += 1
        sys_state.operator_id = operator_id
        sys_state.reason = reason[:256]
        sys_state.changed_at = now

        # Cancel ALL unfinished tasks across ALL scopes.
        unfinished = list(
            session.execute(select(Task).where(Task.state.in_(UNFINISHED_STATES))).scalars().all()
        )
        cancelled_task_ids: list[str] = []
        for task in unfinished:
            task.state = "cancelled"
            task.cancelled_by = operator_id
            task.cancelled_at = now
            task.reason_code = "EMERGENCY_STOP"
            task.reason = f"Emergency stop: {sys_state.reason}"[:256]
            task.revision += 1
            task.updated_at = now
            cancelled_task_ids.append(task.id)
            record_event(
                session,
                scope_id=task.scope_id,
                task_id=task.id,
                actor_kind="operator",
                actor_id=operator_id,
                event_type="task.cancelled",
                severity="security",
                reason_code="EMERGENCY_STOP",
                summary=f"Cancelled due to global emergency stop by '{operator_id}'.",
                correlation_id=task.id,
                details={"epoch": sys_state.epoch},
                created_at=now,
            )

        # Abort ALL unfinished lab runs.
        unfinished_runs = list(
            session.execute(select(LabRun).where(LabRun.execution_state.in_({"pending", "running"}))).scalars().all()
        )
        aborted_run_ids: list[str] = []
        for run in unfinished_runs:
            run.execution_state = "aborted"
            run.verdict = "inconclusive"
            run.error_message = f"Aborted by global emergency stop ({operator_id})."
            run.updated_at = now
            aborted_run_ids.append(run.id)
            record_event(
                session,
                scope_id=run.scope_id,
                run_id=run.id,
                actor_kind="operator",
                actor_id=operator_id,
                event_type="lab.interrupted",
                severity="security",
                reason_code="EMERGENCY_STOP",
                summary=f"Aborted lab run '{run.id[:8]}' due to global emergency stop.",
                evidence_ref=run.id,
                created_at=now,
            )

        ev = record_event(
            session,
            scope_id="normal",
            actor_kind="operator",
            actor_id=operator_id,
            event_type="system.stopped",
            severity="security",
            reason_code="EMERGENCY_STOP",
            summary=f"Emergency stop engaged by '{operator_id}' (epoch {sys_state.epoch}): cancelled {len(cancelled_task_ids)} task(s), aborted {len(aborted_run_ids)} lab run(s).",
            details={
                "epoch": sys_state.epoch,
                "cancelled_task_count": len(cancelled_task_ids),
                "aborted_run_count": len(aborted_run_ids),
                "reason": sys_state.reason,
            },
            created_at=now,
        )
        return {
            "stopped": True,
            "epoch": sys_state.epoch,
            "operator_id": operator_id,
            "reason": sys_state.reason,
            "changed_at": now,
            "cancelled_task_count": len(cancelled_task_ids),
            "aborted_run_count": len(aborted_run_ids),
            "cancelled_task_ids": cancelled_task_ids,
            "aborted_run_ids": aborted_run_ids,
            "event_cursor": ev.seq,
        }


def global_resume(
    db: Database,
    *,
    operator_id: str,
    expected_epoch: int,
    reason: str = "Explicit human resume.",
) -> dict[str, Any]:
    with db.write_tx() as session:
        sys_state = session.get(SystemState, 1)
        assert sys_state is not None
        if sys_state.epoch != expected_epoch:
            raise AppError(
                "STALE_EPOCH",
                f"Expected system epoch {expected_epoch}, actual {sys_state.epoch}. Reload state before resuming.",
                status_code=409,
            )
        if not sys_state.stopped:
            return {
                "stopped": False,
                "epoch": sys_state.epoch,
                "operator_id": sys_state.operator_id,
                "changed_at": sys_state.changed_at,
                "already_running": True,
                "event_cursor": get_high_watermark(session, scope_id="normal"),
            }

        now = utc_now_iso()
        sys_state.stopped = False
        sys_state.epoch += 1
        sys_state.operator_id = operator_id
        sys_state.reason = reason[:256]
        sys_state.changed_at = now
        ev = record_event(
            session,
            scope_id="normal",
            actor_kind="operator",
            actor_id=operator_id,
            event_type="system.resumed",
            severity="info",
            reason_code="HUMAN_RESUME",
            summary=f"System resumed by '{operator_id}' (epoch {sys_state.epoch}). Previously cancelled tasks remain cancelled.",
            details={"epoch": sys_state.epoch, "reason": sys_state.reason},
            created_at=now,
        )
        return {
            "stopped": False,
            "epoch": sys_state.epoch,
            "operator_id": operator_id,
            "changed_at": now,
            "already_running": False,
            "event_cursor": ev.seq,
        }


def recover_on_startup(db: Database) -> dict[str, Any]:
    """Read persistent stop gate first; convert interrupted active tasks to paused; never auto-replay."""
    paused_ids: list[str] = []
    interrupted_runs: list[str] = []
    with db.write_tx() as session:
        sys_state = session.get(SystemState, 1)
        stopped = bool(sys_state.stopped) if sys_state else False
        now = utc_now_iso()

        active = list(
            session.execute(select(Task).where(Task.state.in_(ACTIVE_RUNTIME_STATES))).scalars().all()
        )
        for task in active:
            if stopped:
                task.state = "cancelled"
                task.reason_code = "EMERGENCY_STOP"
                task.reason = "Cancelled on recovery while global emergency stop was active."
                task.cancelled_at = now
            else:
                task.state = "paused"
                task.reason_code = "SERVER_RESTART"
                task.reason = "Interrupted by server restart; requires explicit human resume."
            task.revision += 1
            task.updated_at = now
            paused_ids.append(task.id)
            record_event(
                session,
                scope_id=task.scope_id,
                task_id=task.id,
                actor_kind="system",
                actor_id="recovery",
                event_type="task.recovered",
                severity="warning",
                reason_code=task.reason_code,
                summary=task.reason,
                correlation_id=task.id,
                details={"new_state": task.state, "checkpoint": task.checkpoint, "revision": task.revision},
                created_at=now,
            )

        runs = list(
            session.execute(select(LabRun).where(LabRun.execution_state.in_({"pending", "running"}))).scalars().all()
        )
        for run in runs:
            run.execution_state = "interrupted"
            run.verdict = "inconclusive"
            run.error_message = "Interrupted by server restart; rerun in a fresh scope."
            run.updated_at = now
            interrupted_runs.append(run.id)
            record_event(
                session,
                scope_id=run.scope_id,
                run_id=run.id,
                actor_kind="system",
                actor_id="recovery",
                event_type="lab.interrupted",
                severity="warning",
                reason_code="SERVER_RESTART",
                summary=f"Lab run '{run.id[:8]}' marked inconclusive after server restart.",
                evidence_ref=run.id,
                created_at=now,
            )
        return {"stopped": stopped, "recovered_task_ids": paused_ids, "interrupted_run_ids": interrupted_runs}
