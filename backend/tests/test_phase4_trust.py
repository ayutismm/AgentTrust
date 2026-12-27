"""Phase 4 tests: full V09 rewards + V13–V17 (ledger, penalties, clamps, rollback, reviews, caps, concurrency)."""

from __future__ import annotations

import copy
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Database
from app.identity import KeyStore
from app.main import create_app
from app.messages import build_signed_envelope
from app.models import Agent, Contribution, ReputationEvent, Task, TaskParticipant
from app.registry import ensure_owner, register_agent
from app.reputation import (
    apply_completion_rewards_in_tx,
    apply_impersonation_incident_in_tx,
    apply_reputation_event_in_tx,
    apply_routine_failure_in_tx,
    apply_wrong_contribution_penalty_in_tx,
    rebuild_reputation_from_ledger,
)
from app.reviews import submit_signed_review
from app.seed import NORMAL_SCOPE, seed_agent_id, seed_database
from app.workflow import create_task_record, run_task_workflow

DAY1 = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
DAY2 = datetime(2026, 12, 28, 1, 0, 0, tzinfo=timezone.utc)


@pytest.fixture()
def phase4_env(tmp_path: Path):
    db_file = tmp_path / "p4.db"
    key_dir = tmp_path / "keys"
    op_code = "phase4-op-code-3333"
    clock_box = {"now": DAY1}
    settings = Settings(
        app_mode="mock",
        database_url=f"sqlite:///{db_file.as_posix()}",
        agent_key_dir=str(key_dir),
        operator_access_code=op_code,
    )
    app = create_app(settings=settings, announce_code=False, clock_fn=lambda: clock_box["now"])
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
            "clock_box": clock_box,
        }


def _run_completed_task(env, *, dataset_id="quotes-balanced-v1", scope_id=NORMAL_SCOPE):
    created = create_task_record(
        env["db"],
        env["settings"],
        scope_id=scope_id,
        operator_id="tester",
        dataset_id=dataset_id,
        description="Compare test quotes.",
        weights={"cost": 40, "quality": 35, "speed": 25},
        quality_floor=0,
        mode="mock",
    )
    import asyncio
    res = asyncio.run(
        run_task_workflow(
            env["db"],
            env["ks"],
            env["settings"],
            task_id=created["id"],
            scope_id=scope_id,
            clock_fn=lambda: env["clock_box"]["now"],
            on_completion_tx=apply_completion_rewards_in_tx,
            on_rejection_tx=apply_wrong_contribution_penalty_in_tx,
        )
    )
    assert res["state"] == "completed"
    return created["id"]


def _wait_completed(client: TestClient, task_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"/api/v1/tasks/{task_id}")
        if r.json()["state"] == "completed":
            return r.json()
        time.sleep(0.05)
    raise AssertionError("Task did not complete.")


def test_v09_full_rewards_and_v13_ledger_idempotency(phase4_env):
    env = phase4_env
    client: TestClient = env["client"]
    csrf = env["csrf"]
    db: Database = env["db"]

    resp = client.post(
        "/api/v1/tasks",
        headers={"X-CSRF-Token": csrf},
        json={
            "dataset_id": "quotes-balanced-v1",
            "description": "Compare quotes and explain trade-offs.",
            "weights": {"cost": 40, "quality": 35, "speed": 25},
            "quality_floor": 0,
            "mode": "mock",
        },
    )
    assert resp.status_code == 202
    task_id = resp.json()["id"]
    _wait_completed(client, task_id)

    for slug in ("aria-analyst", "victor-verifier", "rhea-reporter"):
        aid = seed_agent_id(slug)
        profile = client.get(f"/api/v1/agents/{aid}").json()
        assert profile["reputation"] == 55
        assert profile["successes"] == 1
        rep_data = client.get(f"/api/v1/agents/{aid}/reputation").json()
        assert rep_data["rebuilt_score"] == 55
        assert len(rep_data["items"]) == 1
        ev = rep_data["items"][0]
        assert ev["before"] == 50 and ev["after"] == 55 and ev["applied_delta"] == 5 and ev["evidence_ref"]

    # Retrying completion reward transaction cannot double-award.
    with db.write_tx() as session:
        t = session.get(Task, task_id)
        parts = list(session.execute(select(TaskParticipant).where(TaskParticipant.task_id == task_id)).scalars().all())
        rc = session.get(Contribution, t.result_ref)
        second = apply_completion_rewards_in_tx(session, t, parts, rc)
        assert all(item["created"] is False for item in second)
        aria = session.get(Agent, seed_agent_id("aria-analyst"))
        assert aria.reputation == 55
        assert aria.successes == 1

    # Direct score edit endpoint does not exist (no PUT/PATCH route).
    bad_edit = client.patch(f"/api/v1/agents/{seed_agent_id('aria-analyst')}", headers={"X-CSRF-Token": csrf}, json={"reputation": 100})
    assert bad_edit.status_code in {404, 405}


def test_v14_penalties_supersede_and_bounds_clamping(phase4_env):
    db: Database = phase4_env["db"]
    ks: KeyStore = phase4_env["ks"]
    scope = "pen-scope"
    with db.write_tx() as session:
        ensure_owner(session, owner_id="po1", display_name="PO1", scope_id=scope)

    a_routine = register_agent(db, ks, scope_id=scope, owner_id="po1", role_template="analyst", name="Routine", description="")
    a_wrong = register_agent(db, ks, scope_id=scope, owner_id="po1", role_template="analyst", name="Wrong", description="")
    a_imp = register_agent(db, ks, scope_id=scope, owner_id="po1", role_template="analyst", name="Imp", description="")
    a_high = register_agent(db, ks, scope_id=scope, owner_id="po1", role_template="analyst", name="High", description="", initial_baseline_deltas=[("h:b", 48, "Base 98")])
    a_low = register_agent(db, ks, scope_id=scope, owner_id="po1", role_template="analyst", name="Low", description="", initial_baseline_deltas=[("l:b", -47, "Base 3")])

    with db.write_tx() as session:
        # Routine failure: 50 -> 45
        ev1, c1 = apply_routine_failure_in_tx(session, scope_id=scope, task_id="t-r", agent_id=a_routine["id"], reason="Routine miss")
        assert c1 and ev1.before_score == 50 and ev1.after_score == 45

        # Wrong contribution (-15) supersedes routine failure!
        ev_w, _ = apply_reputation_event_in_tx(
            session, scope_id=scope, agent_id=a_wrong["id"], requested_delta=-15,
            reason_code="VERIFIED_WRONG_CONTRIBUTION", summary="Bad math", effect_key="val:1:wrong", task_id="t-w"
        )
        assert ev_w.after_score == 35
        ev_sup, c_sup = apply_routine_failure_in_tx(session, scope_id=scope, task_id="t-w", agent_id=a_wrong["id"], reason="Should skip")
        assert ev_sup is None and c_sup is False
        assert session.get(Agent, a_wrong["id"]).reputation == 35

        # Proven impersonation: 50 -> 25
        _inc, rep_imp = apply_impersonation_incident_in_tx(
            session, scope_id=scope, task_id="t-i", claimed_id_text="victim", attributed_actor_id=a_imp["id"],
            reason_code="INVALID_SIGNATURE", evidence={"k": "v"}
        )
        assert rep_imp is not None and rep_imp.before_score == 50 and rep_imp.after_score == 25

        # Ceiling clamp: 98 + 5 -> 100 (applied +2)
        ev_hi, _ = apply_reputation_event_in_tx(
            session, scope_id=scope, agent_id=a_high["id"], requested_delta=5,
            reason_code="TASK_COMPLETED", summary="Clamp high", effect_key="clamp:hi"
        )
        assert ev_hi.before_score == 98 and ev_hi.requested_delta == 5 and ev_hi.applied_delta == 2 and ev_hi.after_score == 100

        # Floor clamp: 3 - 15 -> 0 (applied -3)
        ev_lo, _ = apply_reputation_event_in_tx(
            session, scope_id=scope, agent_id=a_low["id"], requested_delta=-15,
            reason_code="VERIFIED_WRONG_CONTRIBUTION", summary="Clamp low", effect_key="clamp:lo"
        )
        assert ev_lo.before_score == 3 and ev_lo.requested_delta == -15 and ev_lo.applied_delta == -3 and ev_lo.after_score == 0

        for aid in (a_routine["id"], a_wrong["id"], a_imp["id"], a_high["id"], a_low["id"]):
            assert rebuild_reputation_from_ledger(session, aid)["matches"] is True


def test_v15_rollback_atomicity_and_concurrent_effect_keys(phase4_env):
    db: Database = phase4_env["db"]
    aria_id = seed_agent_id("aria-analyst")

    # Force exception after reputation write before commit -> full rollback.
    with pytest.raises(RuntimeError, match="forced crash"):
        with db.write_tx() as session:
            apply_reputation_event_in_tx(
                session, scope_id=NORMAL_SCOPE, agent_id=aria_id, requested_delta=5,
                reason_code="TASK_COMPLETED", summary="Should roll back", effect_key="rb:test:1"
            )
            raise RuntimeError("forced crash")

    with db.read_session() as session:
        assert session.get(Agent, aria_id).reputation == 50
        assert session.execute(select(ReputationEvent).where(ReputationEvent.effect_key == "rb:test:1")).scalar_one_or_none() is None

    # Concurrent threads applying same effect_key -> exactly one ledger write.
    barrier = threading.Barrier(4)
    created_flags = []

    def _apply():
        barrier.wait()
        with db.write_tx() as session:
            _, created = apply_reputation_event_in_tx(
                session, scope_id=NORMAL_SCOPE, agent_id=aria_id, requested_delta=5,
                reason_code="TASK_COMPLETED", summary="Concurrent once", effect_key="conc:test:1"
            )
            created_flags.append(created)

    threads = [threading.Thread(target=_apply) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sum(1 for c in created_flags if c) == 1
    with db.read_session() as session:
        assert session.get(Agent, aria_id).reputation == 55
        assert rebuild_reputation_from_ledger(session, aria_id)["matches"] is True


def test_v16_verified_review_gates_and_low_rating(phase4_env):
    env = phase4_env
    db: Database = env["db"]
    ks: KeyStore = env["ks"]

    # Register an outsider and a same-owner agent as busy during setup so Aria participates in task_id.
    outsider = register_agent(db, ks, scope_id=NORMAL_SCOPE, owner_id="owner-beacon", role_template="analyst", name="Outsider", description="", availability="busy")
    _same_owner = register_agent(db, ks, scope_id=NORMAL_SCOPE, owner_id="owner-veritas", role_template="analyst", name="SameOwner", description="", availability="busy")

    task_id = _run_completed_task(env)
    with db.read_session() as session:
        detail = env["client"].get(f"/api/v1/tasks/{task_id}").json()
    aria_id = seed_agent_id("aria-analyst")
    victor_id = seed_agent_id("victor-verifier")
    rhea_id = seed_agent_id("rhea-reporter")
    aria_contrib = next(p["contribution_ref"] for p in detail["participants"] if p["agent_id"] == aria_id)
    victor_contrib = next(p["contribution_ref"] for p in detail["participants"] if p["agent_id"] == victor_id)

    def _send_rev(signer, target, tid, cid, rating, claimed=None):
        en = build_signed_envelope(
            ks, signing_agent_id=signer, claimed_sender_id=claimed, recipient_id=target,
            task_id=tid, kind="review",
            payload={"subject_id": target, "contribution_id": cid, "rating": rating, "comment": "Review"},
            timestamp=DAY1,
        )
        return submit_signed_review(db, scope_id=NORMAL_SCOPE, envelope_dict=en, clock_fn=lambda: DAY1)

    # 1. Valid high-quality review: Victor reviews Aria's analysis (+2).
    ok = _send_rev(victor_id, aria_id, task_id, aria_contrib, 5)
    assert ok["accepted"] is True and ok["award_applied"] == 2
    with db.read_session() as session:
        assert session.get(Agent, aria_id).reputation == 57  # 50 + 5 + 2

    # 2. Valid low rating (2 stars): Rhea reviews Victor -> accepted, ZERO automatic penalty!
    low = _send_rev(rhea_id, victor_id, task_id, victor_contrib, 2)
    assert low["accepted"] is True and low["award_applied"] == 0
    assert low["award_reason"] == "RATING_BELOW_HIGH_THRESHOLD"
    with db.read_session() as session:
        assert session.get(Agent, victor_id).reputation == 55

    # 3. Self review.
    r_self = _send_rev(aria_id, aria_id, task_id, aria_contrib, 5)
    assert r_self["accepted"] is False and r_self["reason_code"] == "SELF_REVIEW"

    # 4. Unknown reviewer.
    unk_env = build_signed_envelope(ks, signing_agent_id=outsider["id"], claimed_sender_id="ghost-id", recipient_id=aria_id, task_id=task_id, kind="review", payload={"subject_id": aria_id, "contribution_id": aria_contrib, "rating": 5}, timestamp=DAY1)
    assert submit_signed_review(db, scope_id=NORMAL_SCOPE, envelope_dict=unk_env, clock_fn=lambda: DAY1)["reason_code"] == "UNKNOWN_SENDER"

    # 5. Forged signature.
    forg_env = build_signed_envelope(ks, signing_agent_id=outsider["id"], claimed_sender_id=rhea_id, recipient_id=aria_id, task_id=task_id, kind="review", payload={"subject_id": aria_id, "contribution_id": aria_contrib, "rating": 5}, timestamp=DAY1)
    assert submit_signed_review(db, scope_id=NORMAL_SCOPE, envelope_dict=forg_env, clock_fn=lambda: DAY1)["reason_code"] == "INVALID_SIGNATURE"

    # 6. Outsider (NOT_PARTICIPANT).
    r_out = _send_rev(outsider["id"], aria_id, task_id, aria_contrib, 5)
    assert r_out["accepted"] is False and r_out["reason_code"] == "NOT_PARTICIPANT"

    # 7. Fabricated task reference (TASK_UNKNOWN).
    r_unk = _send_rev(rhea_id, aria_id, str(uuid.uuid4()), aria_contrib, 5)
    assert r_unk["accepted"] is False and r_unk["reason_code"] == "TASK_UNKNOWN"

    # 8. Wrong contribution owner.
    r_wown = _send_rev(rhea_id, aria_id, task_id, victor_contrib, 5)
    assert r_wown["accepted"] is False and r_wown["reason_code"] == "WRONG_CONTRIBUTION_OWNER"

    # 9. Unfinished task (TASK_INCOMPLETE).
    inc_task = create_task_record(db, env["settings"], scope_id=NORMAL_SCOPE, operator_id="t", dataset_id="quotes-balanced-v1", description="Pending task.", weights={"cost": 40, "quality": 35, "speed": 25})
    r_inc = _send_rev(rhea_id, aria_id, inc_task["id"], aria_contrib, 5)
    assert r_inc["accepted"] is False and r_inc["reason_code"] == "TASK_INCOMPLETE"

    # 10. Same-owner collaboration check (isolated scope).
    s2 = "same-owner-scope"
    with db.write_tx() as session:
        ensure_owner(session, owner_id="so-shared", display_name="Shared Owner", scope_id=s2)
        ensure_owner(session, owner_id="so-third", display_name="Third Owner", scope_id=s2)
    so_a = register_agent(db, ks, scope_id=s2, owner_id="so-shared", role_template="analyst", name="SO-A", description="")
    so_v = register_agent(db, ks, scope_id=s2, owner_id="so-shared", role_template="verifier", name="SO-V", description="")
    _so_r = register_agent(db, ks, scope_id=s2, owner_id="so-third", role_template="reporter", name="SO-R", description="")
    tid2 = _run_completed_task(env, scope_id=s2)
    with db.read_session() as session:
        cid2 = session.execute(select(TaskParticipant.contribution_ref).where(TaskParticipant.task_id == tid2, TaskParticipant.agent_id == so_a["id"])).scalar_one()
    r_so = submit_signed_review(
        db, scope_id=s2,
        envelope_dict=build_signed_envelope(ks, signing_agent_id=so_v["id"], recipient_id=so_a["id"], task_id=tid2, kind="review", payload={"subject_id": so_a["id"], "contribution_id": cid2, "rating": 5}, timestamp=DAY1),
        clock_fn=lambda: DAY1,
    )
    assert r_so["accepted"] is False and r_so["reason_code"] == "SAME_OWNER"


def test_v17_duplicate_concurrency_task_cap_daily_cap_and_midnight_reset(phase4_env):
    env = phase4_env
    db: Database = env["db"]
    ks: KeyStore = env["ks"]

    aria_id = seed_agent_id("aria-analyst")
    victor_id = seed_agent_id("victor-verifier")
    rhea_id = seed_agent_id("rhea-reporter")

    # Four completed tasks on DAY1 (+5 each -> Aria = 70 before reviews).
    tids = [_run_completed_task(env) for _ in range(4)]
    cids = []
    with db.read_session() as session:
        for tid in tids:
            cids.append(
                session.execute(select(TaskParticipant.contribution_ref).where(TaskParticipant.task_id == tid, TaskParticipant.agent_id == aria_id)).scalar_one()
            )

    def _rev(signer, tid, cid, dt):
        return submit_signed_review(
            db, scope_id=NORMAL_SCOPE,
            envelope_dict=build_signed_envelope(ks, signing_agent_id=signer, recipient_id=aria_id, task_id=tid, kind="review", payload={"subject_id": aria_id, "contribution_id": cid, "rating": 5}, timestamp=dt),
            clock_fn=lambda: dt,
        )

    # Concurrent valid duplicate reviews on task 0 -> exactly 1 admitted!
    barrier = threading.Barrier(2)
    out = []

    def _go():
        barrier.wait()
        out.append(_rev(victor_id, tids[0], cids[0], DAY1))

    th1 = threading.Thread(target=_go)
    th2 = threading.Thread(target=_go)
    th1.start()
    th2.start()
    th1.join()
    th2.join()
    assert sum(1 for x in out if x["accepted"]) == 1
    assert sum(1 for x in out if not x["accepted"] and x["reason_code"] == "DUPLICATE_REVIEW") == 1

    # Second reviewer (Rhea) on same task 0 -> accepted with 0 (TASK_CAP_REACHED, max +2 per subject/task)!
    r_cap_task = _rev(rhea_id, tids[0], cids[0], DAY1)
    assert r_cap_task["accepted"] is True
    assert r_cap_task["award_applied"] == 0
    assert r_cap_task["award_reason"] == "TASK_CAP_REACHED"

    # Tasks 1 & 2 award +2 each -> total daily review award = 6.
    assert _rev(victor_id, tids[1], cids[1], DAY1)["award_applied"] == 2
    assert _rev(victor_id, tids[2], cids[2], DAY1)["award_applied"] == 2

    # Task 3 on same UTC day -> DAILY_CAP_REACHED (0 award).
    r_cap_day = _rev(victor_id, tids[3], cids[3], DAY1)
    assert r_cap_day["accepted"] is True
    assert r_cap_day["award_applied"] == 0
    assert r_cap_day["award_reason"] == "DAILY_CAP_REACHED"

    # Task 4 on DAY2 (after UTC midnight) -> +2 award works again!
    env["clock_box"]["now"] = DAY2
    tid5 = _run_completed_task(env)
    with db.read_session() as session:
        cid5 = session.execute(select(TaskParticipant.contribution_ref).where(TaskParticipant.task_id == tid5, TaskParticipant.agent_id == aria_id)).scalar_one()
    r_day2 = _rev(victor_id, tid5, cid5, DAY2)
    assert r_day2["accepted"] is True and r_day2["award_applied"] == 2

    # Ledger reconstruction matches exact score: 50 + 5*5 (+25) + 2*4 (+8) = 83!
    with db.read_session() as session:
        rebuilt = rebuild_reputation_from_ledger(session, aria_id)
        assert rebuilt["matches"] is True
        assert rebuilt["stored_score"] == 83
