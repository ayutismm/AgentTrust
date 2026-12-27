"""Phase 6 tests: V23–V27 (pause/resume, disable, cancel races, global stop/restart, recovery), V32 (auth/CSRF/origin/OpenAPI), V34 (WS replay & origin)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.controls import (
    cancel_task,
    disable_agent,
    emergency_stop,
    global_resume,
    pause_task,
    recover_on_startup,
    resume_task,
)
from app.db import Database
from app.llm import DeterministicModelAdapter
from app.main import create_app
from app.models import Agent, Contribution, Message, ReputationEvent, SystemState, Task
from app.reputation import apply_completion_rewards_in_tx, apply_wrong_contribution_penalty_in_tx
from app.seed import NORMAL_SCOPE, seed_agent_id, seed_database
from app.workflow import create_task_record, run_task_workflow


@pytest.fixture()
def phase6_env(tmp_path: Path):
    db_file = tmp_path / "p6.db"
    key_dir = tmp_path / "keys"
    op_code = "phase6-op-code-5555"
    settings = Settings(
        app_mode="mock",
        database_url=f"sqlite:///{db_file.as_posix()}",
        agent_key_dir=str(key_dir),
        operator_access_code=op_code,
    )
    app = create_app(settings=settings, announce_code=False)
    seed_database(app.state.db, app.state.keystore)
    with TestClient(app) as client:
        res = client.post("/api/v1/session", json={"code": op_code})
        assert res.status_code == 200
        yield {
            "app": app,
            "client": client,
            "csrf": res.json()["csrf_token"],
            "db": app.state.db,
            "ks": app.state.keystore,
            "settings": settings,
            "op_code": op_code,
        }


async def test_v23_pause_discards_stale_response_and_resumes_from_checkpoint(phase6_env):
    env = phase6_env
    db: Database = env["db"]

    created = create_task_record(
        db, env["settings"], scope_id=NORMAL_SCOPE, operator_id="op",
        dataset_id="quotes-balanced-v1", description="Compare quotes.",
        weights={"cost": 40, "quality": 35, "speed": 25},
    )
    tid = created["id"]

    entered_analyst = asyncio.Event()
    release_analyst = asyncio.Event()

    async def _gate_hook(role, _ctx):
        if role == "analyst":
            entered_analyst.set()
            await release_analyst.wait()

    slow_adapter = DeterministicModelAdapter(delay_hook=_gate_hook)
    wf_task = asyncio.create_task(
        run_task_workflow(
            db, env["ks"], env["settings"], task_id=tid, adapter=slow_adapter,
            on_completion_tx=apply_completion_rewards_in_tx,
        )
    )
    await asyncio.wait_for(entered_analyst.wait(), timeout=3.0)

    with db.read_session() as s:
        rev = s.get(Task, tid).revision
    p_res = pause_task(db, scope_id=NORMAL_SCOPE, operator_id="op", task_id=tid, expected_revision=rev)
    assert p_res["state"] == "paused"

    # Release delayed model return -> MUST be discarded!
    release_analyst.set()
    outcome = await wf_task
    assert outcome["state"] == "discarded"

    with db.read_session() as s:
        t = s.get(Task, tid)
        assert t.state == "paused"
        assert t.result_ref is None
        assert len(s.execute(select(Message).where(Message.task_id == tid)).scalars().all()) == 0
        rev_paused = t.revision

    # Resume explicitly -> continues cleanly from checkpoint to completed with single set of rewards.
    r_res = resume_task(db, scope_id=NORMAL_SCOPE, operator_id="op", task_id=tid, expected_revision=rev_paused)
    assert r_res["state"] == "analyzing"
    done = await run_task_workflow(
        db, env["ks"], env["settings"], task_id=tid,
        on_completion_tx=apply_completion_rewards_in_tx,
    )
    assert done["state"] == "completed"
    with db.read_session() as s:
        assert len(s.execute(select(Message).where(Message.task_id == tid)).scalars().all()) == 2
        assert len(s.execute(select(ReputationEvent).where(ReputationEvent.task_id == tid)).scalars().all()) == 3


async def test_v24_disable_assigned_agent_blocks_work_and_discards_inflight(phase6_env):
    env = phase6_env
    db: Database = env["db"]
    aria_id = seed_agent_id("aria-analyst")

    created = create_task_record(
        db, env["settings"], scope_id=NORMAL_SCOPE, operator_id="op",
        dataset_id="quotes-balanced-v1", description="Compare quotes.",
        weights={"cost": 40, "quality": 35, "speed": 25},
    )
    tid = created["id"]
    entered = asyncio.Event()
    release = asyncio.Event()

    async def _hook(role, _ctx):
        if role == "analyst":
            entered.set()
            await release.wait()

    wf_task = asyncio.create_task(
        run_task_workflow(db, env["ks"], env["settings"], task_id=tid, adapter=DeterministicModelAdapter(delay_hook=_hook))
    )
    await asyncio.wait_for(entered.wait(), timeout=3.0)

    dis = disable_agent(db, scope_id=NORMAL_SCOPE, operator_id="op", agent_id=aria_id, reason="Safety hold")
    assert tid in dis["affected_task_ids"]

    release.set()
    outcome = await wf_task
    assert outcome["state"] == "discarded"

    with db.read_session() as s:
        assert s.get(Task, tid).state == "blocked"
        assert s.get(Task, tid).reason_code == "AGENT_DISABLED"
        assert s.get(Agent, aria_id).status == "disabled"


async def test_v25_cancel_during_model_wait_prevents_messages_report_and_rewards(phase6_env):
    env = phase6_env
    db: Database = env["db"]

    created = create_task_record(
        db, env["settings"], scope_id=NORMAL_SCOPE, operator_id="op",
        dataset_id="quotes-balanced-v1", description="Delayed task for cancel.",
        weights={"cost": 40, "quality": 35, "speed": 25},
    )
    tid = created["id"]
    entered = asyncio.Event()
    release = asyncio.Event()

    async def _hook(role, _ctx):
        if role == "reporter":
            entered.set()
            await release.wait()

    wf_task = asyncio.create_task(
        run_task_workflow(
            db, env["ks"], env["settings"], task_id=tid, adapter=DeterministicModelAdapter(delay_hook=_hook),
            on_completion_tx=apply_completion_rewards_in_tx,
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=3.0)

    c_res = cancel_task(db, scope_id=NORMAL_SCOPE, operator_id="op-human", task_id=tid, reason="Stop test")
    assert c_res["state"] == "cancelled"
    assert c_res["cancelled_by"] == "op-human"

    # Repeat cancel is idempotent.
    c_again = cancel_task(db, scope_id=NORMAL_SCOPE, operator_id="op-human", task_id=tid)
    assert c_again["already_cancelled"] is True

    # Release delayed reporter output -> MUST discard, NO report, NO +5 rewards!
    release.set()
    outcome = await wf_task
    assert outcome["state"] == "discarded"

    with db.read_session() as s:
        t = s.get(Task, tid)
        assert t.state == "cancelled"
        assert t.result_ref is None
        reports = s.execute(select(Contribution).where(Contribution.task_id == tid, Contribution.kind == "report")).scalars().all()
        rewards = s.execute(select(ReputationEvent).where(ReputationEvent.task_id == tid)).scalars().all()
        assert len(reports) == 0
        assert len(rewards) == 0
        assert s.get(Agent, seed_agent_id("aria-analyst")).reputation == 50


def test_v26_global_stop_persists_across_restart_and_resume_keeps_cancelled_terminal(phase6_env):
    env = phase6_env
    client: TestClient = env["client"]
    csrf = env["csrf"]
    db: Database = env["db"]

    t_queued = create_task_record(db, env["settings"], scope_id=NORMAL_SCOPE, operator_id="op", dataset_id="quotes-balanced-v1", description="Queued task", weights={"cost": 40, "quality": 35, "speed": 25})
    stop_res = client.post("/api/v1/system/stop", headers={"X-CSRF-Token": csrf, "Idempotency-Key": "stop-1"}, json={"reason": "Demo stop"})
    assert stop_res.status_code == 200
    assert stop_res.json()["stopped"] is True
    assert stop_res.json()["cancelled_task_count"] >= 1
    epoch = stop_res.json()["epoch"]

    # New task rejected while stopped.
    new_t = client.post(
        "/api/v1/tasks",
        headers={"X-CSRF-Token": csrf},
        json={"dataset_id": "quotes-balanced-v1", "description": "Should fail.", "weights": {"cost": 40, "quality": 35, "speed": 25}},
    )
    assert new_t.status_code == 409
    assert new_t.json()["code"] == "SYSTEM_STOPPED"

    # Restart app on same DB -> stopped flag persists!
    restarted = create_app(settings=env["settings"], announce_code=False, auto_recover=True)
    with TestClient(restarted) as rc:
        assert rc.get("/api/v1/health").json()["stopped"] is True
        # Unauthorized resume rejected.
        unauth = rc.post("/api/v1/system/resume", json={"confirm": True, "expected_epoch": epoch})
        assert unauth.status_code == 401
        r_csrf = rc.post("/api/v1/session", json={"code": env["op_code"]}).json()["csrf_token"]
        res_ok = rc.post("/api/v1/system/resume", headers={"X-CSRF-Token": r_csrf}, json={"confirm": True, "expected_epoch": epoch})
        assert res_ok.status_code == 200
        assert res_ok.json()["stopped"] is False
        # Previously cancelled task stays cancelled!
        assert rc.get(f"/api/v1/tasks/{t_queued['id']}").json()["state"] == "cancelled"


async def test_v27_completion_first_vs_cancel_first_and_startup_recovery(phase6_env):
    env = phase6_env
    db: Database = env["db"]

    # Order 1: Completion commits first -> cancel returns TASK_COMPLETED conflict.
    t1 = create_task_record(db, env["settings"], scope_id=NORMAL_SCOPE, operator_id="op", dataset_id="quotes-balanced-v1", description="Complete first", weights={"cost": 40, "quality": 35, "speed": 25})
    out1 = await run_task_workflow(db, env["ks"], env["settings"], task_id=t1["id"], on_completion_tx=apply_completion_rewards_in_tx)
    assert out1["state"] == "completed"
    res_cancel = env["client"].post(f"/api/v1/tasks/{t1['id']}/cancel", headers={"X-CSRF-Token": env["csrf"]}, json={"reason": "Too late"})
    assert res_cancel.status_code == 409
    assert res_cancel.json()["code"] == "TASK_COMPLETED"

    # Simulated mid-task active row -> recover_on_startup converts it to paused!
    t2 = create_task_record(db, env["settings"], scope_id=NORMAL_SCOPE, operator_id="op", dataset_id="quotes-balanced-v1", description="Mid-flight crash", weights={"cost": 40, "quality": 35, "speed": 25})
    with db.write_tx() as s:
        s.get(Task, t2["id"]).state = "analyzing"
    rec = recover_on_startup(db)
    assert t2["id"] in rec["recovered_task_ids"]
    with db.read_session() as s:
        assert s.get(Task, t2["id"]).state == "paused"
        assert s.get(Task, t2["id"]).reason_code == "SERVER_RESTART"


def test_v32_openapi_auth_csrf_and_origin_enforcement(phase6_env):
    client: TestClient = phase6_env["client"]
    csrf = phase6_env["csrf"]

    # OpenAPI reachable and contains key planned paths.
    oa = client.get("/openapi.json")
    assert oa.status_code == 200
    paths = oa.json()["paths"]
    for route in [
        "/api/v1/health",
        "/api/v1/network",
        "/api/v1/agents",
        "/api/v1/tasks",
        "/api/v1/lab/runs",
        "/api/v1/system/stop",
        "/api/v1/system/resume",
        "/api/v1/audit",
        "/api/v1/reviews",
    ]:
        assert route in paths, f"Missing OpenAPI route: {route}"

    # Missing CSRF token fails on mutation.
    no_csrf = client.post("/api/v1/system/stop", json={"reason": "No csrf"})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["code"] == "CSRF_INVALID"

    # Bad Origin header rejected.
    bad_orig = client.post(
        "/api/v1/system/stop",
        headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example.com"},
        json={"reason": "Evil origin"},
    )
    assert bad_orig.status_code == 403
    assert bad_orig.json()["code"] == "ORIGIN_REJECTED"


def test_v34_websocket_replay_read_only_and_origin_rejection(phase6_env):
    client: TestClient = phase6_env["client"]
    csrf = phase6_env["csrf"]

    # Trigger an event so audit has rows.
    audit0 = client.get("/api/v1/audit?limit=100").json()
    first_seq = audit0["items"][0]["seq"]

    # Unauthorized origin rejected on WS upgrade.
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/events?after=0", headers={"Origin": "https://evil.example.com"}):
            pass

    # Valid authenticated session replays strictly in sequence order after cursor.
    with client.websocket_connect(f"/ws/events?after={first_seq}") as ws:
        ev = json.loads(ws.receive_text())
        assert ev["seq"] > first_seq
        # Sending a command gets rejected as READ_ONLY_STREAM.
        ws.send_text('{"cmd":"stop"}')
        # Drain until error frame arrives (may follow remaining seed replay events).
        got_err = False
        for _ in range(25):
            msg = json.loads(ws.receive_text())
            if msg.get("error") == "READ_ONLY_STREAM":
                got_err = True
                break
        assert got_err is True

    # Ensure unauthenticated client cannot open WS.
    fresh_app = create_app(settings=phase6_env["settings"], announce_code=False)
    with TestClient(fresh_app) as anon_client:
        with pytest.raises(WebSocketDisconnect):
            with anon_client.websocket_connect("/ws/events?after=0"):
                pass
    assert csrf
