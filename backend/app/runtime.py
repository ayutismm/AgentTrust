"""Per-role runtime helpers binding tool allowlists and agent signing keys."""

from __future__ import annotations

import json
from typing import Any

from app.errors import AppError
from app.identity import KeyStore
from app.messages import build_signed_envelope
from app.models import Task
from app.reporter import compose_grounded_report
from app.suppliers import evaluate_suppliers_rational
from app.verifier import verify_analysis_contribution, verify_report_grounding

ROLE_TOOL_ALLOWLIST: dict[str, set[str]] = {
    "analyst": {"read_input", "compute", "discover_verifier", "submit_analysis"},
    "verifier": {"read_input", "inspect_analysis", "recompute", "decide", "discover_reporter", "submit_verified"},
    "reporter": {"read_verified", "compose_report", "submit_report"},
}


def assert_runtime_tool_allowed(role: str, tool_name: str) -> None:
    """Block any tool invocation outside the role's explicit allowlist."""
    allowed = ROLE_TOOL_ALLOWLIST.get(role, set())
    if tool_name not in allowed:
        raise AppError(
            "PERMISSION_DENIED",
            f"Runtime tool '{tool_name}' is forbidden for role '{role}'.",
            status_code=403,
        )


def analyst_compute_from_task(task: Task) -> dict[str, Any]:
    """Execute Analyst's permitted exact-rational computation on frozen task input."""
    assert_runtime_tool_allowed("analyst", "read_input")
    assert_runtime_tool_allowed("analyst", "compute")
    frozen = json.loads(task.frozen_dataset_json)
    weights = json.loads(task.weights_json)
    return evaluate_suppliers_rational(
        frozen_dataset=frozen,
        weights=weights,
        quality_floor=task.quality_floor,
        input_digest=task.input_digest,
        policy_version=task.policy_version,
    )


def verifier_check_contribution(task: Task, contribution_id: str, submitted_payload: dict[str, Any]) -> dict[str, Any]:
    """Execute Verifier's independent pure-integer recomputation directly from frozen input."""
    assert_runtime_tool_allowed("verifier", "read_input")
    assert_runtime_tool_allowed("verifier", "inspect_analysis")
    assert_runtime_tool_allowed("verifier", "recompute")
    assert_runtime_tool_allowed("verifier", "decide")
    frozen = json.loads(task.frozen_dataset_json)
    weights = json.loads(task.weights_json)
    return verify_analysis_contribution(
        task_id=task.id,
        contribution_id=contribution_id,
        frozen_dataset=frozen,
        weights=weights,
        quality_floor=task.quality_floor,
        expected_input_digest=task.input_digest,
        policy_version=task.policy_version,
        submitted_payload=submitted_payload,
    )


def reporter_assemble_from_snapshot(
    *,
    approved_snapshot: dict[str, Any],
    approved_snapshot_digest: str,
    approved_snapshot_ref: str,
    task_description: str,
    narrative_summary: str,
    cited_fact_refs: list[str],
    mode: str,
) -> dict[str, Any]:
    """Execute Reporter's grounded assembly using ONLY the verified approved snapshot."""
    assert_runtime_tool_allowed("reporter", "read_verified")
    assert_runtime_tool_allowed("reporter", "compose_report")
    report = compose_grounded_report(
        approved_snapshot=approved_snapshot,
        approved_snapshot_digest=approved_snapshot_digest,
        approved_snapshot_ref=approved_snapshot_ref,
        task_description=task_description,
        narrative_summary=narrative_summary,
        cited_fact_refs=cited_fact_refs,
        mode=mode,
    )
    ok, issues = verify_report_grounding(
        approved_snapshot=approved_snapshot,
        approved_snapshot_digest=approved_snapshot_digest,
        report_payload=report,
    )
    if not ok:
        raise AppError(
            "DIGEST_MISMATCH",
            f"Report failed grounding validation before publication: {issues}",
            status_code=409,
        )
    return report


def sign_runtime_handoff(
    keystore: KeyStore,
    *,
    sender_id: str,
    recipient_id: str,
    task_id: str,
    kind: str,
    payload: dict[str, Any],
    clock_fn,
) -> dict[str, Any]:
    return build_signed_envelope(
        keystore,
        signing_agent_id=sender_id,
        recipient_id=recipient_id,
        task_id=task_id,
        kind=kind,
        payload=payload,
        timestamp=clock_fn(),
    )
