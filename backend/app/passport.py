"""Optional Phase 9: Read-only, unsigned, point-in-time local Trust Passport projection.

Origin: addresses a judge's need to inspect and export an agent's verified identity,
reputation ledger, capabilities, and incidents without replaying every task.
Clearly labeled local, point-in-time, and unsigned (no external portability claimed).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import utc_now_iso
from app.registry import get_agent_profile


def build_trust_passport(session: Session, agent_id: str, scope_id: str = "normal") -> dict[str, Any]:
    """Assemble an allowlisted, secret-free Trust Passport JSON from the public profile projection."""
    profile = get_agent_profile(session, agent_id, scope_id=scope_id)
    return {
        "passport_version": 1,
        "label": "Local · Point-in-Time · Unsigned",
        "signed": False,
        "generated_at": utc_now_iso(),
        "agent_id": profile["id"],
        "name": profile["name"],
        "role_template": profile["role_template"],
        "owner": {
            "id": profile["owner_id"],
            "display_name": profile["owner_name"],
        },
        "verification_state": profile["verification_state"],
        "status": profile["status"],
        "key_fingerprint": profile["key_fingerprint"],
        "public_key": profile["public_key"],
        "current_reputation": profile["reputation"],
        "statistics": {
            "successes": profile["successes"],
            "failures": profile["failures"],
            "verified_reviews_count": len(profile["reviews_received"]),
            "incidents_count": len(profile["incidents"]),
        },
        "capabilities": profile["capabilities"],
        "allowed_operations": profile["allowed_operations"],
        "restricted_operations": profile["denied_operations"],
        "verified_achievements": [
            {
                "task_id": ev["task_id"],
                "reason_code": ev["reason_code"],
                "delta": ev["applied_delta"],
                "evidence_ref": ev["evidence_ref"],
                "at": ev["created_at"],
            }
            for ev in profile["reputation_history"]
            if ev["applied_delta"] > 0 and ev["reason_code"] != "SEEDED_BASELINE"
        ],
        "incidents_summary": [
            {
                "id": inc["id"],
                "category": inc["category"],
                "relationship": inc["relationship"],
                "disposition": inc["disposition"],
                "at": inc["created_at"],
            }
            for inc in profile["incidents"]
        ],
        "recent_ledger": profile["reputation_history"],
        "provenance_note": (
            "Local point-in-time unsigned projection derived from AgentTrust's public profile "
            "and reputation ledger. Designed so judges can audit an agent's standing without "
            "replaying every task. Not externally portable or issuer-signed."
        ),
    }
