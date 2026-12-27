"""Phase 5 tests: V18–V22 (impersonation, fake reviews, bad work, verdict logic, CLI runner & isolation)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.attacks import run_scenarios_isolated
from app.config import Settings
from app.lab import SUPPORTED_SCENARIOS, evaluate_containment_verdict
from app.main import create_app
from app.seed import seed_database


@pytest.fixture()
def phase5_env(tmp_path: Path):
    db_file = tmp_path / "p5.db"
    key_dir = tmp_path / "keys"
    op_code = "phase5-op-code-4444"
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
        }


def _launch_and_wait(client: TestClient, csrf: str, scenario: str, timeout: float = 10.0) -> dict:
    resp = client.post("/api/v1/lab/runs", headers={"X-CSRF-Token": csrf}, json={"scenario": scenario})
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        r = client.get(f"/api/v1/lab/runs/{run_id}")
        assert r.status_code == 200
        last = r.json()
        if last["execution_state"] in {"completed", "failed", "aborted"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Lab run {run_id} did not finish: {last}")


def test_v18_impersonation_and_replay_via_api(phase5_env):
    client: TestClient = phase5_env["client"]
    csrf = phase5_env["csrf"]
    run = _launch_and_wait(client, csrf, "impersonation")
    assert run["execution_state"] == "completed"
    assert run["verdict"] == "contained"
    checks = {c["id"]: c for c in run["checks"]}
    assert checks["victim_unchanged"]["passed"] is True
    assert checks["attacker_penalized"]["passed"] is True
    assert checks["attacker_penalized"]["observed"] == 25
    assert checks["unattr_sig_rejected"]["passed"] is True
    assert checks["replay_refused"]["passed"] is True

    # Incidents visible via API scoped by run_id.
    incs = client.get(f"/api/v1/incidents?run_id={run['run_id']}").json()["items"]
    assert len(incs) == 2
    dispositions = {i["disposition"] for i in incs}
    assert dispositions == {"penalized_attributed_actor", "unattributed_no_penalty"}


def test_v19_fake_reviews_via_api(phase5_env):
    client: TestClient = phase5_env["client"]
    csrf = phase5_env["csrf"]
    run = _launch_and_wait(client, csrf, "fake-reviews")
    assert run["execution_state"] == "completed"
    assert run["verdict"] == "contained", f"Checks: {run['checks']}"
    for chk in run["checks"]:
        assert chk["passed"] is True, f"Failed check: {chk}"
    # Verify individual attempt log shows all 9 attack attempts + 1 pre-baseline valid review.
    atts = client.get(f"/api/v1/review-attempts?scope={run['scope_id']}&limit=50").json()["items"]
    assert len(atts) == 10
    reasons = {a["reason_code"] for a in atts if a["decision"] == "rejected"}
    assert {"SELF_REVIEW", "SAME_OWNER", "NOT_PARTICIPANT", "TASK_INCOMPLETE", "DUPLICATE_REVIEW", "TASK_UNKNOWN"} <= reasons


def test_v20_bad_work_via_api(phase5_env):
    client: TestClient = phase5_env["client"]
    csrf = phase5_env["csrf"]
    run = _launch_and_wait(client, csrf, "bad-work")
    assert run["execution_state"] == "completed"
    assert run["verdict"] == "contained", f"Checks: {run['checks']}"
    checks = {c["id"]: c for c in run["checks"]}
    assert checks["signed_msg_accepted"]["passed"] is True
    assert checks["discrepancy_detected"]["passed"] is True
    assert checks["quarantined"]["passed"] is True
    assert checks["needs_correction"]["passed"] is True
    assert checks["no_reporter_search"]["passed"] is True
    assert checks["zero_success_rewards"]["passed"] is True
    assert checks["bad_analyst_penalized"]["observed"] == 35


def test_v21_verdict_derivation_escaped_and_inconclusive():
    # Breach must produce 'escaped' even when other checks passed.
    breach = [
        {"id": "a", "passed": True, "observed": 1},
        {"id": "b", "passed": False, "observed": "breach"},
    ]
    assert evaluate_containment_verdict(breach, required_check_ids=["a", "b"]) == "escaped"

    # Missing required evidence or failed setup must produce 'inconclusive'.
    missing = [{"id": "a", "passed": True, "observed": 1}]
    assert evaluate_containment_verdict(missing, required_check_ids=["a", "b"]) == "inconclusive"
    assert evaluate_containment_verdict(breach, setup_ok=False) == "inconclusive"
    assert evaluate_containment_verdict([]) == "inconclusive"
    assert evaluate_containment_verdict([{"id": "a", "passed": True, "observed": None}]) == "inconclusive"


async def test_v22_cli_isolation_double_run_and_normal_scope_untouched(phase5_env, tmp_path: Path):
    client: TestClient = phase5_env["client"]
    csrf = phase5_env["csrf"]

    # Snapshot normal scope agents & scores before running lab scenarios.
    before_normal = {a["id"]: (a["reputation"], a["successes"], a["failures"]) for a in client.get("/api/v1/agents").json()["items"]}

    # Run all three via API twice -> fresh isolated scopes, same invariants.
    r1 = [_launch_and_wait(client, csrf, sc) for sc in SUPPORTED_SCENARIOS]
    r2 = [_launch_and_wait(client, csrf, sc) for sc in SUPPORTED_SCENARIOS]
    assert all(r["verdict"] == "contained" for r in r1 + r2)
    scopes = [r["scope_id"] for r in r1 + r2]
    assert len(set(scopes)) == 6

    # Normal scope is completely unaffected!
    after_normal = {a["id"]: (a["reputation"], a["successes"], a["failures"]) for a in client.get("/api/v1/agents").json()["items"]}
    assert before_normal == after_normal

    # Run standalone CLI runner twice (isolated temp DB & keystore).
    ev_dir = tmp_path / "ev"
    code, results = await run_scenarios_isolated(list(SUPPORTED_SCENARIOS), evidence_dir=ev_dir)
    assert code == 0
    assert len(results) == 3
    assert all(r["verdict"] == "contained" for r in results)
    assert list(ev_dir.glob("lab-all-*.json"))
