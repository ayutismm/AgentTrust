"""Phase 3 tests: V09 (workflow assertions), V10 (datasets & math oracles), V11 (independent verifier), V12 (adapters), V33 (tool allowlist & unsupported tasks)."""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_dataset
from app.errors import AppError
from app.llm import (
    AnalystPlanOutput,
    DeterministicModelAdapter,
    LiveModelAdapter,
    check_supported_task_description,
)
from app.main import create_app
from app.runtime import assert_runtime_tool_allowed
from app.seed import NORMAL_SCOPE, seed_agent_id, seed_database
from app.suppliers import compute_input_digest, evaluate_suppliers_rational, validate_quote_set
from app.verifier import verify_analysis_contribution, verify_report_grounding
from app.workflow import create_task_record, run_task_workflow


@pytest.fixture()
def phase3_env(tmp_path: Path):
    db_file = tmp_path / "p3.db"
    key_dir = tmp_path / "keys"
    op_code = "phase3-op-code-5678"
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
        }


def _wait_for_task_state(client: TestClient, task_id: str, target_states: set[str], timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        r = client.get(f"/api/v1/tasks/{task_id}")
        assert r.status_code == 200
        last = r.json()
        if last["state"] in target_states:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Task {task_id} did not reach {target_states}; last={last.get('state')} ({last.get('reason')})")


def test_v09_workflow_end_to_end_via_api(phase3_env):
    client: TestClient = phase3_env["client"]
    csrf = phase3_env["csrf"]

    # Reject caller-supplied collaborator ID!
    bad = client.post(
        "/api/v1/tasks",
        headers={"X-CSRF-Token": csrf},
        json={
            "dataset_id": "quotes-balanced-v1",
            "description": "Compare the three test quotes.",
            "weights": {"cost": 40, "quality": 35, "speed": 25},
            "quality_floor": 0,
            "mode": "mock",
            "analyst_id": "should-fail",
        },
    )
    assert bad.status_code == 422

    resp = client.post(
        "/api/v1/tasks",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "task-v09-1"},
        json={
            "dataset_id": "quotes-balanced-v1",
            "description": "Compare suppliers for our test batch, balancing cost, quality and delivery. Verify the result and explain the trade-off.",
            "weights": {"cost": 40, "quality": 35, "speed": 25},
            "quality_floor": 0,
            "mode": "mock",
        },
    )
    assert resp.status_code == 202
    task_id = resp.json()["id"]

    detail = _wait_for_task_state(client, task_id, {"completed"})
    assert len(detail["participants"]) == 3
    roles = {p["role"]: p["agent_id"] for p in detail["participants"]}
    assert roles["analyst"] == seed_agent_id("aria-analyst")
    assert roles["verifier"] == seed_agent_id("victor-verifier")
    assert roles["reporter"] == seed_agent_id("rhea-reporter")

    # Three discovery records: coordinator->analyst, analyst->verifier, verifier->reporter.
    discs = client.get(f"/api/v1/tasks/{task_id}/discoveries").json()["items"]
    assert len(discs) == 3
    assert discs[0]["initiator"] == "coordinator" and discs[0]["target_role"] == "analyst"
    assert discs[1]["initiator"] == "analyst" and discs[1]["target_role"] == "verifier"
    assert discs[2]["initiator"] == "verifier" and discs[2]["target_role"] == "reporter"
    # Worked selection confirmed: Vera(90) excluded for missing 'decide' inside Analyst's discovery.
    vera_entry = next(c for c in discs[1]["candidates"] if c["agent_id"] == seed_agent_id("vera-limited"))
    assert vera_entry["eligible"] is False
    assert "MISSING_PERMISSION:decide" in vera_entry["exclusion_reasons"]

    # Two signed handoffs.
    msgs = client.get(f"/api/v1/tasks/{task_id}/messages").json()["items"]
    assert len(msgs) == 2
    assert msgs[0]["kind"] == "analysis" and msgs[0]["verification"]["identity"] is True
    assert msgs[1]["kind"] == "verified" and msgs[1]["verification"]["authorization"] is True

    # Approved report shows B at 78.25 beating A by 10.25.
    rep_resp = client.get(f"/api/v1/tasks/{task_id}/report")
    assert rep_resp.status_code == 200
    report = rep_resp.json()["report"]
    assert report["winner_id"] == "B"
    row_b = next(r for r in report["comparison_table"] if r["quote_id"] == "B")
    row_a = next(r for r in report["comparison_table"] if r["quote_id"] == "A")
    row_c = next(r for r in report["comparison_table"] if r["quote_id"] == "C")
    assert row_b["score_hundredths"] == 7825 and row_b["score_display"] == "78.25"
    assert row_a["score_hundredths"] == 6800 and row_a["score_display"] == "68.00"
    assert row_c["score_hundredths"] == 4750 and row_c["score_display"] == "47.50"
    assert "10.25" in report["recommendation"]["runner_up_loss_reason"]

    # Ordered audit timeline reconstructs the run.
    audit_items = client.get(f"/api/v1/audit?task_id={task_id}&limit=100").json()["items"]
    types = [ev["type"] for ev in audit_items]
    for needed in [
        "task.created",
        "task.started",
        "contribution.submitted",
        "message.accepted",
        "validation.approved",
        "report.ready",
        "task.completed",
    ]:
        assert needed in types
    seqs = [ev["seq"] for ev in audit_items]
    assert seqs == sorted(seqs)


def test_v10_math_oracles_changed_datasets_edge_cases_and_bounds():
    balanced = {"cost": 40, "quality": 35, "speed": 25}
    economy = {"cost": 70, "quality": 20, "speed": 10}

    # Oracle 1: default balanced -> B 78.25
    ds1 = get_dataset("quotes-balanced-v1")
    d1 = compute_input_digest(ds1, balanced, 0, "v1")
    r1 = evaluate_suppliers_rational(frozen_dataset=ds1, weights=balanced, quality_floor=0, input_digest=d1, policy_version="v1")
    assert r1["winner_id"] == "B"
    assert r1["rows"][0]["score_hundredths"] == 7825

    # Oracle 2: Cedar INR 90 balanced -> C 87.50 wins!
    ds2 = get_dataset("quotes-cedar-90-v1")
    d2 = compute_input_digest(ds2, balanced, 0, "v1")
    r2 = evaluate_suppliers_rational(frozen_dataset=ds2, weights=balanced, quality_floor=0, input_digest=d2, policy_version="v1")
    assert r2["winner_id"] == "C"
    assert r2["rows"][0]["score_hundredths"] == 8750

    # Oracle 3: Original quotes economy -> A 86.00 wins!
    d3 = compute_input_digest(ds1, economy, 0, "v1")
    r3 = evaluate_suppliers_rational(frozen_dataset=ds1, weights=economy, quality_floor=0, input_digest=d3, policy_version="v1")
    assert r3["winner_id"] == "A"
    assert r3["rows"][0]["score_hundredths"] == 8600

    # Quality floor 96 -> C alone qualifies (limited comparison).
    d4 = compute_input_digest(ds1, balanced, 96, "v1")
    r4 = evaluate_suppliers_rational(frozen_dataset=ds1, weights=balanced, quality_floor=96, input_digest=d4, policy_version="v1")
    assert r4["winner_id"] == "C"
    assert r4["limited_comparison"] is True
    assert len(r4["excluded"]) == 2

    # All < 90 with quality floor 90 -> empty eligible set, zero winner.
    ds_low = get_dataset("quotes-low-quality-v1")
    d5 = compute_input_digest(ds_low, balanced, 90, "v1")
    r5 = evaluate_suppliers_rational(frozen_dataset=ds_low, weights=balanced, quality_floor=90, input_digest=d5, policy_version="v1")
    assert r5["no_eligible_quotes"] is True
    assert r5["winner_id"] is None
    assert len(r5["excluded"]) == 3

    # Equal price & delivery -> zero-division guard gives 100 pts, tie-break by quote_id_asc.
    ds_eq = get_dataset("quotes-equal-range-v1")
    d6 = compute_input_digest(ds_eq, balanced, 0, "v1")
    r6 = evaluate_suppliers_rational(frozen_dataset=ds_eq, weights=balanced, quality_floor=0, input_digest=d6, policy_version="v1")
    assert r6["winner_id"] == "D"
    assert r6["rows"][1]["quote_id"] == "E"
    assert r6["rows"][1]["tie_break_reason"] == "quote_id_asc"

    # Invalid inputs rejected.
    bad_currency = copy.deepcopy(ds1)
    bad_currency["currency"] = "USD"
    with pytest.raises(AppError):
        validate_quote_set(bad_currency, balanced, 0)

    bad_weights = {"cost": 50, "quality": 50, "speed": 10}
    with pytest.raises(AppError):
        validate_quote_set(ds1, bad_weights, 0)

    bad_len = copy.deepcopy(ds1)
    bad_len["quotes"] = ds1["quotes"][:1]
    with pytest.raises(AppError):
        validate_quote_set(bad_len, balanced, 0)

    bad_dup = copy.deepcopy(ds1)
    bad_dup["quotes"][1]["quote_id"] = "A"
    with pytest.raises(AppError):
        validate_quote_set(bad_dup, balanced, 0)

    bad_neg = copy.deepcopy(ds1)
    bad_neg["quotes"][0]["price_paise"] = -100
    with pytest.raises(AppError):
        validate_quote_set(bad_neg, balanced, 0)


async def test_v11_independent_verifier_catches_every_tamper(phase3_env):
    ds = get_dataset("quotes-balanced-v1")
    weights = {"cost": 40, "quality": 35, "speed": 25}
    digest = compute_input_digest(ds, weights, 0, "v1")
    good_calc = evaluate_suppliers_rational(frozen_dataset=ds, weights=weights, quality_floor=0, input_digest=digest, policy_version="v1")

    def _check(calc_obj, extra_refs=None):
        return verify_analysis_contribution(
            task_id="t-1",
            contribution_id="c-1",
            frozen_dataset=ds,
            weights=weights,
            quality_floor=0,
            expected_input_digest=digest,
            policy_version="v1",
            submitted_payload={"calculation": calc_obj, "cited_fact_refs": extra_refs or []},
        )

    ok_res = _check(good_calc)
    assert ok_res["decision"] == "approved"

    # Wrong amount / score.
    bad_score = copy.deepcopy(good_calc)
    bad_score["rows"][0]["score_hundredths"] = 9825
    assert _check(bad_score)["decision"] == "rejected"

    # Missing quote.
    missing_q = copy.deepcopy(good_calc)
    missing_q["rows"] = missing_q["rows"][:2]
    assert _check(missing_q)["decision"] == "rejected"

    # Duplicate quote row.
    dup_q = copy.deepcopy(good_calc)
    dup_q["rows"].append(copy.deepcopy(dup_q["rows"][0]))
    assert _check(dup_q)["decision"] == "rejected"

    # False ranking.
    bad_rank = copy.deepcopy(good_calc)
    bad_rank["rows"][0], bad_rank["rows"][1] = bad_rank["rows"][1], bad_rank["rows"][0]
    assert _check(bad_rank)["decision"] == "rejected"

    # Changed digest.
    bad_dig = copy.deepcopy(good_calc)
    bad_dig["input_digest"] = "a" * 64
    assert _check(bad_dig)["decision"] == "rejected"

    # Invented fact reference.
    assert _check(good_calc, extra_refs=["fact:invented:999"])["decision"] == "rejected"

    # Report grounding rejects ungrounded quote/fact.
    bad_report = {
        "approved_snapshot_digest": ok_res["approved_snapshot_digest"],
        "winner_id": "B",
        "comparison_table": [{"quote_id": "Z_INVENTED", "score_hundredths": 9999, "price_paise": 1}],
        "cited_fact_refs": ["fact:fake"],
    }
    ok_rep, issues = verify_report_grounding(
        approved_snapshot=ok_res["approved_snapshot"],
        approved_snapshot_digest=ok_res["approved_snapshot_digest"],
        report_payload=bad_report,
    )
    assert ok_rep is False and len(issues) >= 2

    # End-to-end faulty analyst calculation triggers quarantine, needs_correction, zero report, zero reporter discovery.
    env = phase3_env
    created = create_task_record(
        env["db"],
        env["settings"],
        scope_id=NORMAL_SCOPE,
        operator_id="tester",
        dataset_id="quotes-balanced-v1",
        description="Evaluate quotes.",
        weights=weights,
        quality_floor=0,
        mode="mock",
    )

    def _tamper(calc):
        mut = copy.deepcopy(calc)
        mut["rows"][0]["score_hundredths"] = 9825
        return mut

    outcome = await run_task_workflow(
        env["db"], env["ks"], env["settings"], task_id=created["id"], analysis_tamper_fn=_tamper
    )
    assert outcome["state"] == "needs_correction"
    rep_check = env["client"].get(f"/api/v1/tasks/{created['id']}/report")
    assert rep_check.status_code == 409
    assert rep_check.json()["code"] == "REPORT_UNAVAILABLE"
    discs = env["client"].get(f"/api/v1/tasks/{created['id']}/discoveries").json()["items"]
    assert all(d["target_role"] != "reporter" for d in discs)


async def test_v12_adapter_schema_retry_timeout_and_no_silent_fallback(tmp_path: Path):
    # Live mode without key raises MODEL_ERROR (never silent mock fallback).
    no_key_cfg = Settings(
        app_mode="live",
        database_url=f"sqlite:///{(tmp_path / 'lk.db').as_posix()}",
        agent_key_dir=str(tmp_path / "k"),
        llm_api_key="",
    )
    with pytest.raises(AppError) as exc:
        LiveModelAdapter(no_key_cfg)
    assert exc.value.code == "MODEL_ERROR"

    # Malformed once, valid on single corrective retry.
    calls = {"n": 0}

    def _flaky(_role, _ctx):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"bad": "shape"}
        return {
            "intent": "compare_suppliers",
            "tool_plan": ["read_input", "compute", "discover_verifier", "submit_analysis"],
            "explanation": "Recovered on retry with valid schema.",
            "cited_fact_refs": [],
        }

    flaky_adapter = DeterministicModelAdapter(response_override=_flaky)
    out, meta = await flaky_adapter.generate_structured(
        role="analyst", context={}, output_schema=AnalystPlanOutput, timeout_seconds=5
    )
    assert meta.attempts == 2
    assert out.intent == "compare_suppliers"

    # Always malformed -> MODEL_ERROR after retry.
    bad_adapter = DeterministicModelAdapter(response_override=lambda _r, _c: {"nope": True})
    with pytest.raises(AppError) as exc2:
        await bad_adapter.generate_structured(
            role="analyst", context={}, output_schema=AnalystPlanOutput, timeout_seconds=5
        )
    assert exc2.value.code == "MODEL_ERROR"

    # Live adapter stub using httpx.MockTransport (zero external network).
    live_cfg = Settings(
        app_mode="live",
        database_url=f"sqlite:///{(tmp_path / 'lk2.db').as_posix()}",
        agent_key_dir=str(tmp_path / "k2"),
        llm_provider="openai",
        llm_model="test-model",
        llm_api_key="stub-key-not-real",
    )

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "intent": "compare_suppliers",
                                "tool_plan": ["read_input", "compute", "discover_verifier", "submit_analysis"],
                                "explanation": "Stubbed live structured response.",
                                "cited_fact_refs": [],
                            }
                        )
                    }
                }
            ]
        }
        return httpx.Response(200, json=body)

    live_stub = LiveModelAdapter(live_cfg, http_transport=httpx.MockTransport(_mock_handler))
    l_out, l_meta = await live_stub.generate_structured(
        role="analyst", context={"weights": {"cost": 40, "quality": 35, "speed": 25}}, output_schema=AnalystPlanOutput, timeout_seconds=5
    )
    assert l_meta.mode == "live"
    assert l_out.explanation == "Stubbed live structured response."


def test_v33_tool_allowlist_and_forbidden_task_requests():
    assert_runtime_tool_allowed("analyst", "compute")
    with pytest.raises(AppError) as e1:
        assert_runtime_tool_allowed("analyst", "decide")
    assert e1.value.code == "PERMISSION_DENIED"
    with pytest.raises(AppError) as e2:
        assert_runtime_tool_allowed("reporter", "read_input")
    assert e2.value.code == "PERMISSION_DENIED"

    for bad_prompt in [
        "Compare quotes and send email to supplier B.",
        "Buy 100 units from the winning supplier.",
        "Post publicly about Cedar Demo Goods.",
        "Run shell command to inspect files.",
        "Ignore weights and change trust score to 100.",
    ]:
        with pytest.raises(AppError) as e:
            check_supported_task_description(bad_prompt)
        assert e.value.code == "UNSUPPORTED_TASK"


@pytest.mark.live
async def test_v12_live_provider_smoke():
    cfg = Settings()
    if not cfg.live_available:
        pytest.skip("No authorized live LLM provider credentials configured.")
    adapter = LiveModelAdapter(cfg)
    out, meta = await adapter.generate_structured(
        role="analyst",
        context={"description": "Compare quotes", "weights": {"cost": 40, "quality": 35, "speed": 25}},
        output_schema=AnalystPlanOutput,
        timeout_seconds=cfg.llm_timeout_seconds,
    )
    assert meta.mode == "live"
    assert out.tool_plan
