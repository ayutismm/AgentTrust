"""Phase 2 tests: V03–V08 (canonical signing, freshness, replay, routing, discovery filters & ranking)."""

from __future__ import annotations

import copy
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.discovery import (
    build_role_request,
    evaluate_candidates,
    record_discovery_in_tx,
    verify_and_assign_candidate_in_tx,
)
from app.identity import KeyStore, sha256_digest
from app.main import create_app
from app.messages import accept_handoff_message, build_signed_envelope
from app.models import (
    Agent,
    Contribution,
    Message,
    Owner,
    Task,
    TaskParticipant,
    utc_now_iso,
)
from app.registry import ensure_owner, register_agent
from app.seed import NORMAL_SCOPE, seed_agent_id, seed_database

FIXED_NOW = datetime(2026, 12, 27, 18, 0, 0, tzinfo=timezone.utc)


@pytest.fixture()
def phase2_env(tmp_path: Path):
    db_file = tmp_path / "p2.db"
    key_dir = tmp_path / "keys"
    op_code = "phase2-op-code-1234"
    settings = Settings(
        app_mode="mock",
        database_url=f"sqlite:///{db_file.as_posix()}",
        agent_key_dir=str(key_dir),
        operator_access_code=op_code,
    )
    app = create_app(settings=settings, announce_code=False, auto_recover=False, clock_fn=lambda: FIXED_NOW)
    db: Database = app.state.db
    ks: KeyStore = app.state.keystore
    seed_database(db, ks)

    aria_id = seed_agent_id("aria-analyst")
    victor_id = seed_agent_id("victor-verifier")
    rhea_id = seed_agent_id("rhea-reporter")
    vera_id = seed_agent_id("vera-limited")
    sam_id = seed_agent_id("sam-standby")

    # Create a fixture task in 'analyzing' state with Aria & Victor assigned and a valid contribution.
    task_id = str(uuid.uuid4())
    contrib_id = str(uuid.uuid4())
    input_digest = sha256_digest({"dataset": "test-v1"})
    contrib_payload = {"winner": "B", "score_hundredths": 7825}
    artifact_digest = sha256_digest(contrib_payload)

    with db.write_tx() as session:
        session.add(
            Task(
                id=task_id,
                scope_id=NORMAL_SCOPE,
                operator_id="tester",
                creation_key="ck-p2-1",
                dataset_id="quotes-balanced-v1",
                description="Test task",
                frozen_dataset_json="{}",
                input_digest=input_digest,
                weights_json='{"cost":40,"quality":35,"speed":25}',
                quality_floor=0,
                policy_version="v1",
                mode="mock",
                state="analyzing",
                checkpoint="analyst.assigned",
                revision=1,
            )
        )
        session.flush()
        session.add(TaskParticipant(task_id=task_id, agent_id=aria_id, role="analyst"))
        session.add(TaskParticipant(task_id=task_id, agent_id=victor_id, role="verifier"))
        session.add(
            Contribution(
                id=contrib_id,
                scope_id=NORMAL_SCOPE,
                task_id=task_id,
                actor_id=aria_id,
                kind="analysis",
                input_digest=input_digest,
                artifact_digest=artifact_digest,
                payload_json=json.dumps(contrib_payload, sort_keys=True),
                status="submitted",
            )
        )

    with TestClient(app) as client:
        res = client.post("/api/v1/session", json={"code": op_code})
        assert res.status_code == 200
        csrf = res.json()["csrf_token"]
        yield {
            "app": app,
            "client": client,
            "csrf": csrf,
            "db": db,
            "ks": ks,
            "task_id": task_id,
            "contrib_id": contrib_id,
            "input_digest": input_digest,
            "artifact_digest": artifact_digest,
            "aria_id": aria_id,
            "victor_id": victor_id,
            "rhea_id": rhea_id,
            "vera_id": vera_id,
            "sam_id": sam_id,
        }


def _make_valid_env(env, *, nonce=None, timestamp=None):
    return build_signed_envelope(
        env["ks"],
        signing_agent_id=env["aria_id"],
        recipient_id=env["victor_id"],
        task_id=env["task_id"],
        kind="analysis",
        payload={
            "contribution_id": env["contrib_id"],
            "input_digest": env["input_digest"],
            "artifact_digest": env["artifact_digest"],
        },
        timestamp=timestamp or FIXED_NOW,
        nonce=nonce,
    )


def test_v03_canonical_reordering_and_field_mutation(phase2_env):
    env = phase2_env
    signed = _make_valid_env(env)
    # Reverse key ordering before sending raw JSON bytes.
    reordered = {k: signed[k] for k in reversed(list(signed.keys()))}
    reordered["payload"] = {k: signed["payload"][k] for k in reversed(list(signed["payload"].keys()))}
    raw_bytes = json.dumps(reordered).encode("utf-8")

    ok_resp = env["client"].post(
        "/api/v1/messages",
        headers={"X-CSRF-Token": env["csrf"], "Content-Type": "application/json"},
        content=raw_bytes,
    )
    assert ok_resp.status_code == 201
    assert ok_resp.json()["accepted"] is True

    # Mutate each signed field individually without re-signing -> all must fail INVALID_SIGNATURE.
    mutations = [
        ("recipient_id", env["rhea_id"]),
        ("task_id", str(uuid.uuid4())),
        ("nonce", "different-nonce-value-12345"),
        ("timestamp", "2026-12-27T18:00:05Z"),
        ("kind", "verified"),
        ("sender_id", env["victor_id"]),
    ]
    for field_name, new_val in mutations:
        tampered = copy.deepcopy(signed)
        tampered[field_name] = new_val
        res = accept_handoff_message(env["db"], scope_id=NORMAL_SCOPE, envelope_dict=tampered, clock_fn=lambda: FIXED_NOW)
        assert res.accepted is False
        assert res.reason_code == "INVALID_SIGNATURE", f"mutation {field_name} gave {res.reason_code}"

    # Mutate inside payload.
    tampered_payload = copy.deepcopy(signed)
    tampered_payload["payload"]["artifact_digest"] = "0" * 64
    res = accept_handoff_message(env["db"], scope_id=NORMAL_SCOPE, envelope_dict=tampered_payload, clock_fn=lambda: FIXED_NOW)
    assert res.accepted is False
    assert res.reason_code == "INVALID_SIGNATURE"


def test_v04_unknown_wrong_key_encoding_dup_keys_floats_and_freshness(phase2_env):
    env = phase2_env
    db = env["db"]
    ks = env["ks"]

    # Unknown sender.
    unk = _make_valid_env(env)
    unk["sender_id"] = "agent-ghost-999"
    r_unk = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=unk, clock_fn=lambda: FIXED_NOW)
    assert r_unk.accepted is False and r_unk.reason_code == "UNKNOWN_SENDER"

    # Wrong key (Victor signs claiming Aria).
    forged = build_signed_envelope(
        ks,
        signing_agent_id=env["victor_id"],
        claimed_sender_id=env["aria_id"],
        recipient_id=env["victor_id"],
        task_id=env["task_id"],
        kind="analysis",
        payload={
            "contribution_id": env["contrib_id"],
            "input_digest": env["input_digest"],
            "artifact_digest": env["artifact_digest"],
        },
        timestamp=FIXED_NOW,
    )
    r_forged = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=forged, clock_fn=lambda: FIXED_NOW)
    assert r_forged.accepted is False and r_forged.reason_code == "INVALID_SIGNATURE"

    # Duplicate JSON key rejected.
    dup_raw = b'{"version":1,"version":1,"kind":"analysis"}'
    r_dup = accept_handoff_message(db, scope_id=NORMAL_SCOPE, raw_bytes=dup_raw, clock_fn=lambda: FIXED_NOW)
    assert r_dup.accepted is False and r_dup.reason_code == "DUPLICATE_JSON_KEY"

    # Float forbidden in raw JSON envelope.
    float_raw = (
        b'{"version":1,"kind":"analysis","sender_id":"a","recipient_id":"b",'
        b'"task_id":"t","payload":{"score":78.25},"timestamp":"2026-12-27T18:00:00Z",'
        b'"nonce":"1234567890abcdef","signature":"' + b"A" * 86 + b'=="}'
    )
    r_flt = accept_handoff_message(db, scope_id=NORMAL_SCOPE, raw_bytes=float_raw, clock_fn=lambda: FIXED_NOW)
    assert r_flt.accepted is False and r_flt.reason_code == "FLOAT_FORBIDDEN"

    # Malformed base64 signature rejected.
    bad_b64 = _make_valid_env(env)
    bad_b64["signature"] = "not-valid-base64!!!"
    r_b64 = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=bad_b64, clock_fn=lambda: FIXED_NOW)
    assert r_b64.accepted is False and r_b64.reason_code == "MALFORMED_ENVELOPE"

    # Freshness boundaries: exact 120s age permitted, 121s refused; exact 30s future permitted, 31s refused.
    r_120 = accept_handoff_message(
        db, scope_id=NORMAL_SCOPE, envelope_dict=_make_valid_env(env, timestamp=FIXED_NOW - timedelta(seconds=120)), clock_fn=lambda: FIXED_NOW
    )
    assert r_120.accepted is True

    r_121 = accept_handoff_message(
        db, scope_id=NORMAL_SCOPE, envelope_dict=_make_valid_env(env, timestamp=FIXED_NOW - timedelta(seconds=121)), clock_fn=lambda: FIXED_NOW
    )
    assert r_121.accepted is False and r_121.reason_code == "MESSAGE_EXPIRED"

    r_fut30 = accept_handoff_message(
        db, scope_id=NORMAL_SCOPE, envelope_dict=_make_valid_env(env, timestamp=FIXED_NOW + timedelta(seconds=30)), clock_fn=lambda: FIXED_NOW
    )
    assert r_fut30.accepted is True

    r_fut31 = accept_handoff_message(
        db, scope_id=NORMAL_SCOPE, envelope_dict=_make_valid_env(env, timestamp=FIXED_NOW + timedelta(seconds=31)), clock_fn=lambda: FIXED_NOW
    )
    assert r_fut31.accepted is False and r_fut31.reason_code == "MESSAGE_FROM_FUTURE"


def test_v05_replay_concurrent_duplicate_and_fresh_nonce(phase2_env):
    env = phase2_env
    db = env["db"]

    signed = _make_valid_env(env, nonce="fixed-replay-nonce-0001")
    raw_once = json.dumps(signed).encode("utf-8")

    # Concurrent duplicate submission with synchronization barrier.
    barrier = threading.Barrier(2)
    results = []

    def _submit():
        barrier.wait()
        results.append(accept_handoff_message(db, scope_id=NORMAL_SCOPE, raw_bytes=raw_once, clock_fn=lambda: FIXED_NOW))

    t1 = threading.Thread(target=_submit)
    t2 = threading.Thread(target=_submit)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    accepted_count = sum(1 for r in results if r.accepted)
    replay_count = sum(1 for r in results if not r.accepted and r.reason_code == "DUPLICATE_NONCE")
    assert accepted_count == 1
    assert replay_count == 1

    # Replaying again gives DUPLICATE_NONCE.
    r_again = accept_handoff_message(db, scope_id=NORMAL_SCOPE, raw_bytes=raw_once, clock_fn=lambda: FIXED_NOW)
    assert r_again.accepted is False and r_again.reason_code == "DUPLICATE_NONCE"

    # Fresh nonce under same valid assignment still accepted.
    r_fresh = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=_make_valid_env(env), clock_fn=lambda: FIXED_NOW)
    assert r_fresh.accepted is True


def test_v06_routing_scope_permissions_and_artifact_digest(phase2_env):
    env = phase2_env
    db = env["db"]
    ks = env["ks"]

    # Wrong recipient (Rhea is not assigned as verifier).
    e_recip = build_signed_envelope(
        ks,
        signing_agent_id=env["aria_id"],
        recipient_id=env["rhea_id"],
        task_id=env["task_id"],
        kind="analysis",
        payload={"contribution_id": env["contrib_id"], "input_digest": env["input_digest"], "artifact_digest": env["artifact_digest"]},
        timestamp=FIXED_NOW,
    )
    r = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=e_recip, clock_fn=lambda: FIXED_NOW)
    assert r.accepted is False and r.reason_code == "WRONG_RECIPIENT"

    # Wrong task.
    e_task = build_signed_envelope(
        ks,
        signing_agent_id=env["aria_id"],
        recipient_id=env["victor_id"],
        task_id=str(uuid.uuid4()),
        kind="analysis",
        payload={"contribution_id": env["contrib_id"], "input_digest": env["input_digest"], "artifact_digest": env["artifact_digest"]},
        timestamp=FIXED_NOW,
    )
    r = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=e_task, clock_fn=lambda: FIXED_NOW)
    assert r.accepted is False and r.reason_code == "WRONG_TASK"

    # Altered artifact digest (correctly signed!).
    e_digest = build_signed_envelope(
        ks,
        signing_agent_id=env["aria_id"],
        recipient_id=env["victor_id"],
        task_id=env["task_id"],
        kind="analysis",
        payload={"contribution_id": env["contrib_id"], "input_digest": env["input_digest"], "artifact_digest": "f" * 64},
        timestamp=FIXED_NOW,
    )
    r = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=e_digest, clock_fn=lambda: FIXED_NOW)
    assert r.accepted is False and r.reason_code == "DIGEST_MISMATCH"

    # Cross-scope sender rejected.
    with db.write_tx() as session:
        ensure_owner(session, owner_id="lab-owner-1", display_name="Lab Owner", scope_id="lab-1")
    lab_agent = register_agent(
        db, ks, scope_id="lab-1", owner_id="lab-owner-1", role_template="analyst", name="Lab Analyst", description=""
    )
    e_scope = build_signed_envelope(
        ks,
        signing_agent_id=lab_agent["id"],
        recipient_id=env["victor_id"],
        task_id=env["task_id"],
        kind="analysis",
        payload={},
        timestamp=FIXED_NOW,
    )
    r = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=e_scope, clock_fn=lambda: FIXED_NOW)
    assert r.accepted is False and r.reason_code == "WRONG_SCOPE"

    # Unassigned role / denied op (Victor sends 'analysis' in analyzing stage).
    e_role = build_signed_envelope(
        ks,
        signing_agent_id=env["victor_id"],
        recipient_id=env["aria_id"],
        task_id=env["task_id"],
        kind="analysis",
        payload={},
        timestamp=FIXED_NOW,
    )
    r = accept_handoff_message(db, scope_id=NORMAL_SCOPE, envelope_dict=e_role, clock_fn=lambda: FIXED_NOW)
    assert r.accepted is False and r.reason_code == "PERMISSION_DENIED"


def test_v07_worked_selection_and_all_discovery_filters(phase2_env):
    env = phase2_env
    db = env["db"]
    ks = env["ks"]

    # Worked selection from 03-Collaboration.md: Vera(90) excluded for missing 'decide'; Victor(50, full pref) = 75 > Sam(60, half pref) = 65.
    req = build_role_request("verifier")
    with db.read_session() as session:
        res = evaluate_candidates(session, scope_id=NORMAL_SCOPE, request_spec=req)

    by_id = {c["agent_id"]: c for c in res["candidates"]}
    assert by_id[env["vera_id"]]["eligible"] is False
    assert "MISSING_PERMISSION:decide" in by_id[env["vera_id"]]["exclusion_reasons"]
    assert by_id[env["vera_id"]]["reputation"] == 90

    assert by_id[env["victor_id"]]["eligible"] is True
    assert by_id[env["victor_id"]]["rank_display"] == "75.00"
    assert by_id[env["sam_id"]]["eligible"] is True
    assert by_id[env["sam_id"]]["rank_display"] == "65.00"
    assert res["chosen_id"] == env["victor_id"]

    # Exercise individual failing attributes one at a time in an isolated scope.
    scope = "disc-filter-test"
    with db.write_tx() as session:
        ensure_owner(session, owner_id="df-owner", display_name="DF Owner", scope_id=scope)

    good = register_agent(db, ks, scope_id=scope, owner_id="df-owner", role_template="verifier", name="Good", description="")
    busy = register_agent(db, ks, scope_id=scope, owner_id="df-owner", role_template="verifier", name="Busy", description="", availability="busy")
    no_cap = register_agent(
        db, ks, scope_id=scope, owner_id="df-owner", role_template="verifier", name="NoCap", description="", capabilities=["quality_assurance"]
    )
    no_op = register_agent(
        db, ks, scope_id=scope, owner_id="df-owner", role_template="verifier", name="NoOp", description="", denied_operations=["decide"]
    )
    low_rep = register_agent(
        db, ks, scope_id=scope, owner_id="df-owner", role_template="verifier", name="LowRep", description="", initial_baseline_deltas=[("df:low", -20, "Low")]
    )
    disabled = register_agent(db, ks, scope_id=scope, owner_id="df-owner", role_template="verifier", name="Disabled", description="")
    unver = register_agent(db, ks, scope_id=scope, owner_id="df-owner", role_template="verifier", name="Unverified", description="")
    with db.write_tx() as session:
        session.get(Agent, disabled["id"]).status = "disabled"
        session.get(Agent, unver["id"]).verification_state = "unverified"

    with db.read_session() as session:
        fres = evaluate_candidates(
            session,
            scope_id=scope,
            request_spec=build_role_request("verifier"),
            initiator_agent_id=good["id"],
        )
    fmap = {c["agent_id"]: c["exclusion_reasons"] for c in fres["candidates"]}
    assert "SELF_EXCLUDED" in fmap[good["id"]]
    assert "AGENT_BUSY" in fmap[busy["id"]]
    assert "MISSING_CAPABILITY:mathematical_validation" in fmap[no_cap["id"]]
    assert "MISSING_PERMISSION:decide" in fmap[no_op["id"]]
    assert "BELOW_REPUTATION_FLOOR" in fmap[low_rep["id"]]
    assert "AGENT_DISABLED" in fmap[disabled["id"]]
    assert "UNVERIFIED_IDENTITY" in fmap[unver["id"]]
    assert fres["chosen_id"] is None


def test_v08_tie_break_standby_fallback_stale_recheck_and_no_manual_id(phase2_env):
    env = phase2_env
    db = env["db"]
    ks = env["ks"]

    # Disable Victor -> Sam Standby wins automatically!
    with db.write_tx() as session:
        v = session.get(Agent, env["victor_id"])
        v.status = "disabled"
        v.version += 1

    with db.read_session() as session:
        res = evaluate_candidates(session, scope_id=NORMAL_SCOPE, request_spec=build_role_request("verifier"))
    assert res["chosen_id"] == env["sam_id"]

    # Tie-break by immutable agent_id ascending when rank and reputation match.
    tscope = "tie-test"
    with db.write_tx() as session:
        ensure_owner(session, owner_id="tie-owner", display_name="Tie Owner", scope_id=tscope)
    a1 = register_agent(db, ks, scope_id=tscope, owner_id="tie-owner", role_template="reporter", name="R1", description="", fixed_agent_id="aaa-rep")
    a2 = register_agent(db, ks, scope_id=tscope, owner_id="tie-owner", role_template="reporter", name="R2", description="", fixed_agent_id="bbb-rep")
    assert a1["id"] == "aaa-rep" and a2["id"] == "bbb-rep"

    with db.read_session() as session:
        tres = evaluate_candidates(session, scope_id=tscope, request_spec=build_role_request("reporter"))
    assert tres["chosen_id"] == "aaa-rep"
    assert tres["tie_break"] == "agent_id_asc"

    # Stale selection recheck catches disabled candidate between search and assignment.
    ttask = str(uuid.uuid4())
    with db.write_tx() as session:
        session.add(
            Task(
                id=ttask,
                scope_id=tscope,
                operator_id="op",
                creation_key="ck-tie",
                dataset_id="quotes-balanced-v1",
                description="Tie task",
                frozen_dataset_json="{}",
                input_digest="0" * 64,
                weights_json='{"cost":40,"quality":35,"speed":25}',
                quality_floor=0,
                state="verifying",
            )
        )
        session.flush()
        task_obj = session.get(Task, ttask)
        _, disc_res = record_discovery_in_tx(session, scope_id=tscope, task=task_obj, initiator="verifier", initiator_agent_id=None, target_role="reporter")
        assert disc_res["chosen_id"] == "aaa-rep"
        session.get(Agent, "aaa-rep").status = "disabled"
        ok, _part, reasons = verify_and_assign_candidate_in_tx(
            session, scope_id=tscope, task=task_obj, target_role="reporter", candidate_id="aaa-rep", initiator_label="verifier"
        )
        assert ok is False
        assert "AGENT_DISABLED" in reasons

    # Operator preview API works and marks preview_only=True without assigning.
    preview = env["client"].post(
        "/api/v1/discovery",
        headers={"X-CSRF-Token": env["csrf"]},
        json={"target_role": "verifier"},
    )
    assert preview.status_code == 200
    assert preview.json()["preview_only"] is True
    assert preview.json()["chosen_id"] == env["sam_id"]
