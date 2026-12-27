"""Thin FastAPI REST router for AgentTrust (Phase 1 core endpoints)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from app.audit import get_high_watermark, query_audit
from app.auth import (
    IDEMPOTENCY_HEADER_NAME,
    SESSION_COOKIE_NAME,
    SessionManager,
    check_idempotency_receipt,
    check_origin,
    require_operator,
    save_idempotency_receipt,
)
from app.config import Settings, get_policy_version, load_contracts, load_datasets
from app.db import Database
from app.discovery import build_role_request, evaluate_candidates, serialize_discovery
from app.errors import AppError
from app.identity import KeyStore
from app.lab import (
    create_lab_run_record,
    execute_lab_scenario,
    get_lab_run,
    list_lab_runs,
    serialize_incident,
)
from app.messages import accept_handoff_message, serialize_message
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
    VerifiedReview,
)
from app.registry import (
    get_agent_profile,
    list_agents,
    list_owners,
    register_agent,
    serialize_reputation_event,
    serialize_review,
)
from app.reputation import rebuild_reputation_from_ledger
from app.reviews import serialize_review_attempt, submit_signed_review
from app.schemas import (
    AgentRegisterRequest,
    DiscoveryPreviewRequest,
    HealthResponse,
    LabRunRequest,
    SessionStartRequest,
    TaskCreateRequest,
)
from app.seed import NORMAL_SCOPE
from app.workflow import (
    create_task_record,
    run_task_workflow,
    serialize_task_detail,
    serialize_task_summary,
)

router = APIRouter(prefix="/api/v1")


def _get_db(request: Request) -> Database:
    return request.app.state.db


def _get_keystore(request: Request) -> KeyStore:
    return request.app.state.keystore


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


@router.get("/health", response_model=HealthResponse, tags=["system"])
def health_check(request: Request) -> dict[str, Any]:
    db = _get_db(request)
    settings = _get_settings(request)
    db_info = db.check_ready()
    with db.read_session() as session:
        sys_state = session.get(SystemState, 1)
        stopped = bool(sys_state.stopped) if sys_state else False
        epoch = int(sys_state.epoch) if sys_state else 1
    return {
        "status": "ok",
        "database": db_info,
        "default_mode": settings.app_mode,
        "live_available": settings.live_available,
        "lab_enabled": settings.enable_lab,
        "stopped": stopped,
        "epoch": epoch,
        "policy_version": get_policy_version(),
    }


@router.post("/session", tags=["session"])
def start_session(payload: SessionStartRequest, request: Request, response: Response) -> dict[str, Any]:
    settings = _get_settings(request)
    check_origin(request.headers.get("origin"), settings.allowed_origins_list, require_present=False)
    mgr: SessionManager = request.app.state.session_manager
    raw_token, op_session = mgr.verify_and_create(payload.code, payload.operator_label)
    mgr.set_cookie(response, raw_token)
    return {
        "authenticated": True,
        "operator_id": op_session.operator_id,
        "csrf_token": op_session.csrf_token,
        "ttl_seconds": settings.session_ttl_seconds,
    }


@router.get("/session", tags=["session"])
def get_session(request: Request) -> dict[str, Any]:
    mgr: SessionManager = request.app.state.session_manager
    op_session = mgr.get_by_token(request.cookies.get(SESSION_COOKIE_NAME))
    if op_session is None:
        return {"authenticated": False}
    return {
        "authenticated": True,
        "operator_id": op_session.operator_id,
        "csrf_token": op_session.csrf_token,
    }


@router.delete("/session", tags=["session"])
def end_session(request: Request, response: Response) -> dict[str, Any]:
    settings = _get_settings(request)
    check_origin(request.headers.get("origin"), settings.allowed_origins_list, require_present=False)
    mgr: SessionManager = request.app.state.session_manager
    op_session = require_operator(request, check_csrf=True)
    mgr.revoke(request.cookies.get(SESSION_COOKIE_NAME))
    mgr.clear_cookie(response)
    return {"authenticated": False, "operator_id": op_session.operator_id}


@router.get("/datasets", tags=["datasets"])
def get_datasets() -> dict[str, Any]:
    data = load_datasets()
    contracts = load_contracts()
    return {
        "schema_version": data["schema_version"],
        "currency": data["currency"],
        "bounds": data["bounds"],
        "presets": data["presets"],
        "datasets": list(data["datasets"].values()),
        "role_templates": contracts["role_templates"],
        "policy_version": contracts["policy_version"],
    }


@router.get("/owners", tags=["registry"])
def get_owners(request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        return {"items": list_owners(session, scope_id=NORMAL_SCOPE)}


@router.post("/agents", status_code=201, tags=["registry"])
def create_agent_route(payload: AgentRegisterRequest, request: Request) -> Response:
    op = require_operator(request, check_csrf=True)
    db = _get_db(request)
    keystore = _get_keystore(request)
    idem_key = request.headers.get(IDEMPOTENCY_HEADER_NAME)
    body_dict = payload.model_dump()
    body_digest, cached = check_idempotency_receipt(
        db,
        operator_id=op.operator_id,
        command="POST /agents",
        idempotency_key=idem_key,
        body_obj=body_dict,
    )
    if cached is not None:
        return JSONResponse(status_code=cached["status_code"], content=cached["response"])

    with db.read_session() as session:
        sys_state = session.get(SystemState, 1)
        if sys_state and sys_state.stopped:
            raise AppError(
                "SYSTEM_STOPPED",
                "Global emergency stop is active. Resume explicitly before registering agents.",
                status_code=409,
            )

    profile = register_agent(
        db,
        keystore,
        scope_id=NORMAL_SCOPE,
        owner_id=payload.owner_id,
        role_template=payload.role_template,
        name=payload.name,
        description=payload.description,
        capabilities=payload.capabilities,
        allowed_operations=payload.allowed_operations,
        denied_operations=payload.denied_operations,
        availability=payload.availability,
        actor_kind="operator",
        actor_id=op.operator_id,
    )
    if idem_key and body_digest:
        with db.write_tx() as session:
            save_idempotency_receipt(
                session,
                operator_id=op.operator_id,
                command="POST /agents",
                idempotency_key=idem_key,
                body_digest=body_digest,
                status_code=201,
                response_obj=profile,
                linked_resource=profile["id"],
            )
    return JSONResponse(status_code=201, content=profile)


@router.get("/agents", tags=["registry"])
def list_agents_route(
    request: Request,
    q: str | None = Query(default=None, max_length=120),
    capability: str | None = Query(default=None, max_length=64),
    verified: bool | None = Query(default=None),
    status: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        return list_agents(
            session,
            scope_id=NORMAL_SCOPE,
            q=q,
            capability=capability,
            verified=verified,
            status=status,
            limit=limit,
            offset=offset,
        )


@router.get("/agents/{agent_id}", tags=["registry"])
def get_agent_route(agent_id: str, request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        return get_agent_profile(session, agent_id, scope_id=NORMAL_SCOPE)


@router.get("/agents/{agent_id}/reputation", tags=["registry"])
def get_agent_reputation_route(
    agent_id: str,
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        agent = session.get(Agent, agent_id)
        if agent is None or agent.scope_id != NORMAL_SCOPE:
            raise AppError("NOT_FOUND", "Agent not found in this scope.", status_code=404)
        rows = list(
            session.execute(
                select(ReputationEvent)
                .where(ReputationEvent.agent_id == agent_id, ReputationEvent.scope_id == NORMAL_SCOPE)
                .order_by(ReputationEvent.created_at.desc(), ReputationEvent.id.desc())
                .limit(limit)
            ).scalars().all()
        )
        return {
            "agent_id": agent_id,
            "current_reputation": agent.reputation,
            "items": [serialize_reputation_event(r) for r in rows],
            "rebuilt_score": rebuild_reputation_from_ledger(session, agent_id)["rebuilt_score"],
        }


@router.get("/agents/{agent_id}/reviews", tags=["registry"])
def get_agent_reviews_route(
    agent_id: str,
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        agent = session.get(Agent, agent_id)
        if agent is None or agent.scope_id != NORMAL_SCOPE:
            raise AppError("NOT_FOUND", "Agent not found in this scope.", status_code=404)
        rows = list(
            session.execute(
                select(VerifiedReview)
                .where(VerifiedReview.subject_id == agent_id, VerifiedReview.scope_id == NORMAL_SCOPE)
                .order_by(VerifiedReview.created_at.desc())
                .limit(limit)
            ).scalars().all()
        )
        return {"agent_id": agent_id, "items": [serialize_review(r) for r in rows]}


@router.post("/discovery", tags=["discovery"])
def preview_discovery_route(payload: DiscoveryPreviewRequest, request: Request) -> dict[str, Any]:
    """Operator preview only — explains ranking without assigning any agent."""
    require_operator(request, check_csrf=True)
    db = _get_db(request)
    req_spec = build_role_request(
        payload.target_role,
        min_reputation=payload.min_reputation,
        mandatory_capabilities=payload.mandatory_capabilities,
        preferred_capabilities=payload.preferred_capabilities,
        required_operations=payload.required_operations,
    )
    with db.read_session() as session:
        result = evaluate_candidates(
            session,
            scope_id=NORMAL_SCOPE,
            request_spec=req_spec,
            task_id=payload.task_id,
            exclude_agent_ids=set(payload.exclude_agent_ids),
        )
        result["preview_only"] = True
        return result


@router.post("/messages", tags=["messages"])
async def submit_message_route(request: Request) -> Response:
    """Validate and accept a signed handoff envelope through the same gateway used internally."""
    require_operator(request, check_csrf=True)
    db = _get_db(request)
    raw = await request.body()
    clock_fn = request.app.state.clock_fn
    res = accept_handoff_message(db, scope_id=NORMAL_SCOPE, raw_bytes=raw, clock_fn=clock_fn)
    if not res.accepted:
        return JSONResponse(
            status_code=res.status_code,
            content={
                "code": res.reason_code,
                "message": res.message,
                "request_id": getattr(request.state, "request_id", "unknown"),
                "retryable": False,
                "field_errors": {},
                "event_ref": str(res.audit_seq) if res.audit_seq else None,
                "verification": res.to_status_dict(),
            },
        )
    return JSONResponse(status_code=201, content=res.to_status_dict())


def _schedule_workflow(app, task_id: str, scope_id: str = NORMAL_SCOPE) -> None:
    adapter = None
    if app.state.model_adapter_factory is not None:
        with app.state.db.read_session() as session:
            t = session.get(Task, task_id)
            if t is not None:
                adapter = app.state.model_adapter_factory(t)

    async def _runner():
        try:
            await run_task_workflow(
                app.state.db,
                app.state.keystore,
                app.state.settings,
                task_id=task_id,
                scope_id=scope_id,
                adapter=adapter,
                clock_fn=app.state.clock_fn,
                on_completion_tx=app.state.on_completion_tx,
                on_rejection_tx=app.state.on_rejection_tx,
            )
        finally:
            app.state.active_tasks.pop(task_id, None)

    coro = asyncio.create_task(_runner())
    app.state.active_tasks[task_id] = coro


@router.post("/tasks", status_code=202, tags=["tasks"])
async def create_task_route(payload: TaskCreateRequest, request: Request) -> Response:
    op = require_operator(request, check_csrf=True)
    db = _get_db(request)
    settings = _get_settings(request)
    idem_key = request.headers.get(IDEMPOTENCY_HEADER_NAME)
    body_dict = payload.model_dump()
    body_digest, cached = check_idempotency_receipt(
        db,
        operator_id=op.operator_id,
        command="POST /tasks",
        idempotency_key=idem_key,
        body_obj=body_dict,
    )
    if cached is not None:
        return JSONResponse(status_code=cached["status_code"], content=cached["response"])

    created = create_task_record(
        db,
        settings,
        scope_id=NORMAL_SCOPE,
        operator_id=op.operator_id,
        dataset_id=payload.dataset_id,
        description=payload.description,
        weights=payload.weights.model_dump(),
        quality_floor=payload.quality_floor,
        mode=payload.mode,
        creation_key=payload.creation_key or idem_key,
    )
    if idem_key and body_digest:
        with db.write_tx() as session:
            save_idempotency_receipt(
                session,
                operator_id=op.operator_id,
                command="POST /tasks",
                idempotency_key=idem_key,
                body_digest=body_digest,
                status_code=202,
                response_obj=created,
                linked_resource=created["id"],
            )

    if created["state"] == "queued":
        _schedule_workflow(request.app, created["id"], scope_id=NORMAL_SCOPE)
    return JSONResponse(status_code=202, content=created)


@router.get("/tasks", tags=["tasks"])
def list_tasks_route(
    request: Request,
    state: str | None = Query(default=None, max_length=32),
    agent_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        stmt = select(Task).where(Task.scope_id == NORMAL_SCOPE)
        if state:
            stmt = stmt.where(Task.state == state)
        if agent_id:
            from app.models import TaskParticipant
            sub = select(TaskParticipant.task_id).where(TaskParticipant.agent_id == agent_id)
            stmt = stmt.where(Task.id.in_(sub))
        total = int(session.execute(select(func.count()).select_from(stmt.subquery())).scalar() or 0)
        rows = list(
            session.execute(stmt.order_by(Task.created_at.desc()).offset(offset).limit(limit)).scalars().all()
        )
        return {
            "items": [serialize_task_summary(t) for t in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


@router.get("/tasks/{task_id}", tags=["tasks"])
def get_task_route(task_id: str, request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        task = session.get(Task, task_id)
        if task is None or task.scope_id != NORMAL_SCOPE:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        data = serialize_task_detail(session, task)
        data["event_cursor"] = get_high_watermark(session, scope_id=NORMAL_SCOPE)
        return data


@router.get("/tasks/{task_id}/report", tags=["tasks"])
def get_task_report_route(task_id: str, request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        task = session.get(Task, task_id)
        if task is None or task.scope_id != NORMAL_SCOPE:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        if task.state != "completed" or not task.result_ref:
            raise AppError(
                "REPORT_UNAVAILABLE",
                f"Verified report is only available after task completion (current state: '{task.state}').",
                status_code=409,
            )
        contrib = session.get(Contribution, task.result_ref)
        if contrib is None:
            raise AppError("REPORT_UNAVAILABLE", "Report artifact is missing.", status_code=409)
        return {
            "task_id": task_id,
            "report_id": contrib.id,
            "artifact_digest": contrib.artifact_digest,
            "created_at": contrib.created_at,
            "report": json.loads(contrib.payload_json),
        }


@router.post("/tasks/{task_id}/correct", status_code=202, tags=["tasks"])
async def create_correction_task_route(task_id: str, request: Request) -> Response:
    op = require_operator(request, check_csrf=True)
    db = _get_db(request)
    settings = _get_settings(request)
    with db.read_session() as session:
        orig = session.get(Task, task_id)
        if orig is None or orig.scope_id != NORMAL_SCOPE:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        if orig.state != "needs_correction":
            raise AppError(
                "CONFLICT",
                f"Correction task can only be started from 'needs_correction' state (current: '{orig.state}').",
                status_code=409,
            )
        frozen_ds = json.loads(orig.frozen_dataset_json)
        weights = json.loads(orig.weights_json)
        desc = orig.description
        floor = orig.quality_floor
        mode = orig.mode

    created = create_task_record(
        db,
        settings,
        scope_id=NORMAL_SCOPE,
        operator_id=op.operator_id,
        dataset_id=frozen_ds["id"],
        description=desc,
        weights=weights,
        quality_floor=floor,
        mode=mode,
        parent_task_id=task_id,
        custom_dataset=frozen_ds,
    )
    _schedule_workflow(request.app, created["id"], scope_id=NORMAL_SCOPE)
    return JSONResponse(status_code=202, content=created)


@router.get("/tasks/{task_id}/discoveries", tags=["tasks"])
def get_task_discoveries_route(task_id: str, request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        task = session.get(Task, task_id)
        if task is None or task.scope_id != NORMAL_SCOPE:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        rows = list(
            session.execute(
                select(Discovery)
                .where(Discovery.task_id == task_id, Discovery.scope_id == NORMAL_SCOPE)
                .order_by(Discovery.created_at.asc(), Discovery.id.asc())
            ).scalars().all()
        )
        return {"task_id": task_id, "items": [serialize_discovery(d) for d in rows]}


@router.get("/tasks/{task_id}/messages", tags=["tasks"])
def get_task_messages_route(task_id: str, request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        task = session.get(Task, task_id)
        if task is None or task.scope_id != NORMAL_SCOPE:
            raise AppError("NOT_FOUND", "Task not found in this scope.", status_code=404)
        rows = list(
            session.execute(
                select(Message)
                .where(Message.task_id == task_id, Message.scope_id == NORMAL_SCOPE)
                .order_by(Message.accepted_at.asc(), Message.id.asc())
            ).scalars().all()
        )
        return {"task_id": task_id, "items": [serialize_message(m) for m in rows]}


@router.post("/reviews", tags=["reviews"])
async def submit_review_route(request: Request) -> Response:
    """Submit a signed peer review envelope through the verified review pipeline."""
    require_operator(request, check_csrf=True)
    db = _get_db(request)
    raw = await request.body()
    res = submit_signed_review(db, scope_id=NORMAL_SCOPE, raw_bytes=raw, clock_fn=request.app.state.clock_fn)
    return JSONResponse(status_code=res["status_code"], content=res)


@router.get("/review-attempts", tags=["reviews"])
def list_review_attempts_route(
    request: Request,
    agent_id: str | None = Query(default=None, max_length=64),
    task_id: str | None = Query(default=None, max_length=64),
    decision: str | None = Query(default=None, max_length=16),
    scope: str = Query(default="normal", max_length=64),
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    scope_id = NORMAL_SCOPE if scope == "normal" else scope
    with db.read_session() as session:
        stmt = select(ReviewAttempt).where(ReviewAttempt.scope_id == scope_id)
        if agent_id:
            stmt = stmt.where((ReviewAttempt.authenticated_actor_id == agent_id) | (ReviewAttempt.target_ref == agent_id))
        if task_id:
            stmt = stmt.where(ReviewAttempt.claimed_task_ref == task_id)
        if decision:
            stmt = stmt.where(ReviewAttempt.decision == decision)
        rows = list(session.execute(stmt.order_by(ReviewAttempt.created_at.desc()).limit(limit)).scalars().all())
        return {"items": [serialize_review_attempt(r) for r in rows]}


@router.post("/lab/runs", status_code=202, tags=["lab"])
async def start_lab_run_route(payload: LabRunRequest, request: Request) -> Response:
    require_operator(request, check_csrf=True)
    settings = _get_settings(request)
    if not settings.enable_lab:
        raise AppError("FORBIDDEN", "Security Lab is disabled by configuration.", status_code=403)
    db = _get_db(request)
    ks = _get_keystore(request)
    meta = create_lab_run_record(db, payload.scenario)

    async def _run():
        try:
            await execute_lab_scenario(
                db,
                ks,
                settings,
                run_id=meta["run_id"],
                scope_id=meta["scope_id"],
                scenario=payload.scenario,
                clock_fn=request.app.state.clock_fn,
            )
        finally:
            request.app.state.active_tasks.pop(f"lab:{meta['run_id']}", None)

    coro = asyncio.create_task(_run())
    request.app.state.active_tasks[f"lab:{meta['run_id']}"] = coro
    return JSONResponse(status_code=202, content=meta)


@router.get("/lab/runs", tags=["lab"])
def list_lab_runs_route(request: Request, limit: int = Query(default=25, ge=1, le=100)) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        return {"items": list_lab_runs(session, limit=limit)}


@router.get("/lab/runs/{run_id}", tags=["lab"])
def get_lab_run_route(run_id: str, request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        return get_lab_run(session, run_id)


@router.get("/incidents", tags=["security"])
def list_incidents_route(
    request: Request,
    category: str | None = Query(default=None, max_length=64),
    severity: str | None = Query(default=None, max_length=16),
    agent_id: str | None = Query(default=None, max_length=64),
    task_id: str | None = Query(default=None, max_length=64),
    run_id: str | None = Query(default=None, max_length=64),
    scope: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        stmt = select(SecurityIncident)
        if run_id:
            stmt = stmt.where(SecurityIncident.run_id == run_id)
        elif scope:
            stmt = stmt.where(SecurityIncident.scope_id == scope)
        else:
            stmt = stmt.where(SecurityIncident.scope_id == NORMAL_SCOPE)
        if category:
            stmt = stmt.where(SecurityIncident.category == category)
        if severity:
            stmt = stmt.where(SecurityIncident.severity == severity)
        if task_id:
            stmt = stmt.where(SecurityIncident.task_id == task_id)
        if agent_id:
            stmt = stmt.where(
                (SecurityIncident.attributed_actor_id == agent_id)
                | (SecurityIncident.claimed_id_text == agent_id)
            )
        rows = list(session.execute(stmt.order_by(SecurityIncident.created_at.desc()).limit(limit)).scalars().all())
        return {"items": [serialize_incident(r) for r in rows]}


@router.get("/incidents/{incident_id}", tags=["security"])
def get_incident_route(incident_id: str, request: Request) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    with db.read_session() as session:
        inc = session.get(SecurityIncident, incident_id)
        if inc is None:
            raise AppError("NOT_FOUND", "Incident not found.", status_code=404)
        return serialize_incident(inc)


@router.get("/audit", tags=["audit"])
def get_audit_route(
    request: Request,
    after: int = Query(default=0, ge=0),
    through: int | None = Query(default=None, ge=0),
    task_id: str | None = Query(default=None, max_length=64),
    agent_id: str | None = Query(default=None, max_length=64),
    run_id: str | None = Query(default=None, max_length=64),
    event_type: str | None = Query(default=None, alias="type", max_length=64),
    severity: str | None = Query(default=None, max_length=16),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=25, ge=1, le=100),
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
    scope: str = Query(default="normal", max_length=64),
) -> dict[str, Any]:
    require_operator(request)
    db = _get_db(request)
    # Allow inspecting normal scope or a specific lab run's scope (never wildcard cross-scope leak by default).
    scope_id = NORMAL_SCOPE if scope == "normal" else scope
    with db.read_session() as session:
        result = query_audit(
            session,
            scope_id=scope_id,
            after=after,
            through=through,
            task_id=task_id,
            agent_id=agent_id,
            run_id=run_id,
            event_type=event_type,
            severity=severity,
            q=q,
            limit=limit,
            order=order,
        )
        result["watermark"] = get_high_watermark(session, scope_id=scope_id)
        return result
