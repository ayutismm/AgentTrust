"""Phase 9 test: V37 (optional Trust Passport projection, download headers, zero secret fields)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.seed import seed_agent_id, seed_database


def test_v37_trust_passport_matches_profile_and_has_no_secrets(tmp_path: Path):
    op_code = "passport-op-code-9999"
    sentinel = "PASSPORT_SENTINEL_SECRET_77"
    settings = Settings(
        app_mode="mock",
        database_url=f"sqlite:///{(tmp_path / 'pp.db').as_posix()}",
        agent_key_dir=str(tmp_path / "keys"),
        llm_api_key=sentinel,
        operator_access_code=op_code,
    )
    app = create_app(settings=settings, announce_code=False)
    seed_database(app.state.db, app.state.keystore)
    with TestClient(app) as client:
        csrf = client.post("/api/v1/session", json={"code": op_code}).json()["csrf_token"]
        assert csrf
        aria_id = seed_agent_id("aria-analyst")
        profile = client.get(f"/api/v1/agents/{aria_id}").json()
        pp_resp = client.get(f"/api/v1/agents/{aria_id}/passport?download=true")
        assert pp_resp.status_code == 200
        assert "attachment;" in pp_resp.headers.get("content-disposition", "")
        pp = pp_resp.json()

        assert pp["signed"] is False
        assert "Unsigned" in pp["label"]
        assert pp["agent_id"] == profile["id"]
        assert pp["key_fingerprint"] == profile["key_fingerprint"]
        assert pp["public_key"] == profile["public_key"]
        assert pp["current_reputation"] == profile["reputation"]
        assert pp["capabilities"] == profile["capabilities"]
        assert pp["allowed_operations"] == profile["allowed_operations"]
        assert pp["restricted_operations"] == profile["denied_operations"]
        assert pp["owner"]["id"] == profile["owner_id"]

        raw = pp_resp.text
        assert "PRIVATE KEY" not in raw
        assert "private_key" not in raw
        assert sentinel not in raw
        assert op_code not in raw
