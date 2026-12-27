"""Idempotent fixture seeding for the normal AgentTrust demonstration scope."""

from __future__ import annotations

import uuid

from app.config import Settings
from app.db import Database
from app.identity import KeyStore
from app.models import Agent
from app.registry import ensure_owner, register_agent, sync_key_availability

SEED_NAMESPACE = uuid.UUID("8f53f4e2-0b4c-4c3e-9a4a-0d52b6380001")

NORMAL_SCOPE = "normal"


def seed_agent_id(slug: str) -> str:
    return str(uuid.uuid5(SEED_NAMESPACE, slug))


SEED_OWNERS = [
    ("owner-northwind", "Northwind Labs"),
    ("owner-veritas", "Veritas QA Group"),
    ("owner-quill", "Quill Comms Studio"),
    ("owner-apex", "Apex Audit Collective"),
    ("owner-beacon", "Beacon Standby Ops"),
]

SEED_AGENTS = [
    {
        "slug": "aria-analyst",
        "owner_id": "owner-northwind",
        "role_template": "analyst",
        "name": "Aria Analyst",
        "description": "Primary supplier evaluation analyst using exact rational calculations.",
        "capabilities": ["data_analysis", "numerical_reasoning", "task_decomposition"],
        "allowed_operations": ["read_input", "compute", "discover_verifier", "submit_analysis", "submit_review"],
        "denied_operations": [],
        "baseline": None,
    },
    {
        "slug": "victor-verifier",
        "owner_id": "owner-veritas",
        "role_template": "verifier",
        "name": "Victor Verifier",
        "description": "Primary independent mathematical validator with full preferred coverage.",
        "capabilities": ["mathematical_validation", "quality_assurance", "fact_verification"],
        "allowed_operations": [
            "read_input",
            "inspect_analysis",
            "recompute",
            "decide",
            "discover_reporter",
            "submit_verified",
            "submit_review",
        ],
        "denied_operations": [],
        "baseline": None,
    },
    {
        "slug": "rhea-reporter",
        "owner_id": "owner-quill",
        "role_template": "reporter",
        "name": "Rhea Reporter",
        "description": "Verified report composer that consumes only approved snapshots.",
        "capabilities": ["report_generation", "summarization", "structured_communication"],
        "allowed_operations": ["read_verified", "compose_report", "submit_report", "submit_review"],
        "denied_operations": [],
        "baseline": None,
    },
    {
        "slug": "vera-limited",
        "owner_id": "owner-apex",
        "role_template": "verifier",
        "name": "Vera Limited",
        "description": "High-reputation synthetic verifier missing the 'decide' permission (demonstrates hard gating).",
        "capabilities": ["mathematical_validation", "quality_assurance", "fact_verification"],
        "allowed_operations": [
            "read_input",
            "inspect_analysis",
            "recompute",
            "discover_reporter",
            "submit_verified",
            "submit_review",
        ],
        "denied_operations": ["decide"],
        "baseline": [
            (f"seed:vera:hist:{i}", 5, f"Synthetic historical baseline task #{i} (pre-demo fixture).")
            for i in range(1, 9)
        ],
    },
    {
        "slug": "sam-standby",
        "owner_id": "owner-beacon",
        "role_template": "verifier",
        "name": "Sam Standby",
        "description": "Qualified standby verifier with partial preferred coverage (50%) for fallback demonstration.",
        "capabilities": ["mathematical_validation", "quality_assurance"],
        "allowed_operations": [
            "read_input",
            "inspect_analysis",
            "recompute",
            "decide",
            "discover_reporter",
            "submit_verified",
            "submit_review",
        ],
        "denied_operations": [],
        "baseline": [
            (f"seed:sam:hist:{i}", 5, f"Synthetic historical baseline task #{i} (pre-demo fixture).")
            for i in range(1, 3)
        ],
    },
]


def seed_database(db: Database, keystore: KeyStore) -> dict[str, object]:
    """Idempotently seed normal owners and agents without overwriting existing IDs, scores, or keys."""
    created: list[str] = []
    preserved: list[str] = []

    with db.write_tx() as session:
        for owner_id, display_name in SEED_OWNERS:
            ensure_owner(session, owner_id=owner_id, display_name=display_name, scope_id=NORMAL_SCOPE)

    for spec in SEED_AGENTS:
        agent_id = seed_agent_id(spec["slug"])
        with db.read_session() as session:
            exists = session.get(Agent, agent_id) is not None
        if exists:
            preserved.append(agent_id)
            continue

        register_agent(
            db,
            keystore,
            scope_id=NORMAL_SCOPE,
            owner_id=spec["owner_id"],
            role_template=spec["role_template"],
            name=spec["name"],
            description=spec["description"],
            capabilities=spec["capabilities"],
            allowed_operations=spec["allowed_operations"],
            denied_operations=spec["denied_operations"],
            fixed_agent_id=agent_id,
            actor_kind="system",
            actor_id="seed",
            initial_baseline_deltas=spec["baseline"],
        )
        created.append(agent_id)

    missing_keys = sync_key_availability(db, keystore, scope_id=NORMAL_SCOPE)
    return {
        "created_count": len(created),
        "preserved_count": len(preserved),
        "created_ids": created,
        "preserved_ids": preserved,
        "missing_key_ids": missing_keys,
    }


def main() -> None:
    settings = Settings()
    db = Database(settings.resolved_database_url)
    db.init_schema()
    keystore = KeyStore(settings.resolved_key_dir)
    result = seed_database(db, keystore)
    print(
        f"Seed complete: created={result['created_count']} "
        f"preserved={result['preserved_count']} "
        f"missing_keys={len(result['missing_key_ids'])}"
    )
    db.dispose()


if __name__ == "__main__":
    main()
