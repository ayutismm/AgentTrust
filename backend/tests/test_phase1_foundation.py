"""Phase 1 tests: V01 (schema, idempotent seed, registration), V02 (names/IDs/keys/permissions), V31 (initial redaction)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.errors import AppError
from app.identity import KeyStore
from app.main import create_app
from app.registry import agent_has_operation, register_agent, sync_key_availability
from app.seed import NORMAL_SCOPE, seed_agent_id, seed_database


@pytest.fixture()
def phase1_env(tmp_path: Path):
    db_file = tmp_path / "test.db"
    key_dir = tmp_path / "keys"
    op_code = "test-op-code-987654"
    sentinel_secret = "SENTINEL_SECRET_DO_NOT_LEAK_42"
    settings = Settings(
        app_mode="mock",
        database_url=f"sqlite:///{db_file.as_posix()}",
        agent_key_dir=str(key_dir),
        llm_api_key=sentinel_secret,
        operator_access_code=op_code,
    )
    app = create_app(settings=settings, announce_code=False)
    seed_database(app.state.db, app.state.keystore)
    with TestClient(app) as client:
        yield {
            "app": app,
            "client": client,
            "settings": settings,
            "db_file": db_file,
            "key_dir": key_dir,
            "op_code": op_code,
            "sentinel": sentinel_secret,
        }


def _login(client: TestClient, code: str) -> str:
    res = client.post("/api/v1/session", json={"code": code, "operator_label": "tester"})
    assert res.status_code == 200
    return res.json()["csrf_token"]


def test_v01_schema_seed_idempotency_and_registration(phase1_env):
    app = phase1_env["app"]
    client: TestClient = phase1_env["client"]
    csrf = _login(client, phase1_env["op_code"])

    # Repeat schema init and seed -> IDs, scores, and fingerprints stay identical.
    first_agents = client.get("/api/v1/agents").json()["items"]
    by_id_first = {a["id"]: (a["key_fingerprint"], a["reputation"]) for a in first_agents}
    assert len(first_agents) == 5

    # Primary three legitimate roles and owners are distinct.
    aria = next(a for a in first_agents if a["name"] == "Aria Analyst")
    victor = next(a for a in first_agents if a["name"] == "Victor Verifier")
    rhea = next(a for a in first_agents if a["name"] == "Rhea Reporter")
    assert len({aria["owner_id"], victor["owner_id"], rhea["owner_id"]}) == 3
    assert aria["reputation"] == 50
    assert victor["reputation"] == 50
    assert rhea["reputation"] == 50

    # Re-run init + seed.
    app.state.db.init_schema()
    seed_res = seed_database(app.state.db, app.state.keystore)
    assert seed_res["created_count"] == 0
    assert seed_res["preserved_count"] == 5

    second_agents = client.get("/api/v1/agents").json()["items"]
    by_id_second = {a["id"]: (a["key_fingerprint"], a["reputation"]) for a in second_agents}
    assert by_id_first == by_id_second

    # Register a new agent -> neutral 50, complete fields, no inherited history.
    reg_res = client.post(
        "/api/v1/agents",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "reg-001"},
        json={
            "owner_id": "owner-northwind",
            "role_template": "analyst",
            "name": "Nova Analyst",
            "description": "Fresh test analyst.",
        },
    )
    assert reg_res.status_code == 201
    nova = reg_res.json()
    assert nova["reputation"] == 50
    assert nova["verification_state"] == "verified"
    assert nova["status"] == "active"
    assert nova["successes"] == 0
    assert nova["failures"] == 0

    # Idempotent retry returns identical profile without creating a duplicate.
    reg_retry = client.post(
        "/api/v1/agents",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "reg-001"},
        json={
            "owner_id": "owner-northwind",
            "role_template": "analyst",
            "name": "Nova Analyst",
            "description": "Fresh test analyst.",
        },
    )
    assert reg_retry.status_code == 201
    assert reg_retry.json()["id"] == nova["id"]

    # Conflicting idempotency key payload fails with 409.
    reg_conflict = client.post(
        "/api/v1/agents",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "reg-001"},
        json={
            "owner_id": "owner-northwind",
            "role_template": "analyst",
            "name": "Different Name",
            "description": "Changed body.",
        },
    )
    assert reg_conflict.status_code == 409
    assert reg_conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

    # Foreign key constraint rejects invalid owner ID in raw SQLite.
    conn = sqlite3.connect(str(phase1_env["db_file"]))
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO agents (id, scope_id, owner_id, name, description, role_template, public_key, "
                "key_fingerprint, verification_state, status, availability, reputation, successes, failures, "
                "registered_at, version) VALUES (?, 'normal', 'nonexistent-owner', 'Bad', '', 'analyst', 'pk1', "
                "'fp1', 'verified', 'active', 'available', 50, 0, 0, '2026-12-27T00:00:00Z', 1)",
                ("bad-fk-agent",),
            )
    finally:
        conn.close()

    # Restart app on same DB and keystore -> same fingerprints survive.
    restarted_app = create_app(settings=phase1_env["settings"], announce_code=False)
    with TestClient(restarted_app) as restarted_client:
        restarted_csrf = _login(restarted_client, phase1_env["op_code"])
        assert restarted_csrf
        detail = restarted_client.get(f"/api/v1/agents/{nova['id']}").json()
        assert detail["key_fingerprint"] == nova["key_fingerprint"]
        assert detail["reputation"] == 50
        assert detail["reputation_history"] == []


def test_v02_duplicate_names_id_substitution_key_loss_and_permissions(phase1_env):
    client: TestClient = phase1_env["client"]
    csrf = _login(client, phase1_env["op_code"])
    db: Database = phase1_env["app"].state.db
    ks: KeyStore = phase1_env["app"].state.keystore

    # Names may repeat with distinct server-issued IDs and keys.
    dup_res = client.post(
        "/api/v1/agents",
        headers={"X-CSRF-Token": csrf},
        json={
            "owner_id": "owner-veritas",
            "role_template": "analyst",
            "name": "Aria Analyst",
            "description": "Same display name, different identity.",
        },
    )
    assert dup_res.status_code == 201
    dup = dup_res.json()
    aria_id = seed_agent_id("aria-analyst")
    assert dup["id"] != aria_id

    # Supplying caller-chosen ID or reputation field is rejected by extra='forbid'.
    for bad_field in [{"id": "custom-id"}, {"reputation": 99}, {"public_key": "fake"}]:
        body = {
            "owner_id": "owner-veritas",
            "role_template": "analyst",
            "name": "Injected",
            "description": "",
            **bad_field,
        }
        res = client.post("/api/v1/agents", headers={"X-CSRF-Token": csrf}, json=body)
        assert res.status_code == 422

    # Unauthorized operation grant (e.g., Analyst requesting 'decide') is denied.
    esc_res = client.post(
        "/api/v1/agents",
        headers={"X-CSRF-Token": csrf},
        json={
            "owner_id": "owner-northwind",
            "role_template": "analyst",
            "name": "Greedy Analyst",
            "allowed_operations": ["read_input", "decide"],
        },
    )
    assert esc_res.status_code == 403
    assert esc_res.json()["code"] == "PERMISSION_DENIED"

    # Vera Limited explicitly lacks 'decide'.
    vera_id = seed_agent_id("vera-limited")
    with db.read_session() as session:
        assert agent_has_operation(session, vera_id, "recompute") is True
        assert agent_has_operation(session, vera_id, "decide") is False

    # Fixed duplicate ID overwrite fails.
    with pytest.raises(AppError) as exc_info:
        register_agent(
            db,
            ks,
            scope_id=NORMAL_SCOPE,
            owner_id="owner-northwind",
            role_template="analyst",
            name="Overwrite Attempt",
            description="",
            fixed_agent_id=aria_id,
        )
    assert exc_info.value.status_code == 409

    # Missing private key marks the affected identity unavailable instead of regenerating a key.
    sam_id = seed_agent_id("sam-standby")
    sam_before = client.get(f"/api/v1/agents/{sam_id}").json()
    assert ks.delete_private_key(sam_id) is True
    marked = sync_key_availability(db, ks, scope_id=NORMAL_SCOPE)
    assert sam_id in marked
    sam_after = client.get(f"/api/v1/agents/{sam_id}").json()
    assert sam_after["status"] == "unavailable"
    assert sam_after["key_fingerprint"] == sam_before["key_fingerprint"]


def test_v31_initial_no_secret_leak(phase1_env):
    client: TestClient = phase1_env["client"]
    op_code = phase1_env["op_code"]
    sentinel = phase1_env["sentinel"]

    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert sentinel not in health.text
    assert op_code not in health.text

    # Unauthenticated agent list is rejected.
    unauth = client.get("/api/v1/agents")
    assert unauth.status_code == 401

    csrf = _login(client, op_code)
    assert csrf
    agents_resp = client.get("/api/v1/agents")
    audit_resp = client.get("/api/v1/audit")
    for text in [agents_resp.text, audit_resp.text]:
        assert "PRIVATE KEY" not in text
        assert "private_key" not in text
        assert sentinel not in text
        assert op_code not in text
    # Verify private keys are NOT stored inside SQLite file.
    raw_db = phase1_env["db_file"].read_bytes()
    assert b"BEGIN PRIVATE KEY" not in raw_db
