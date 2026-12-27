"""Standalone CLI entry point for running AgentTrust Security Lab attack simulations.

Usage (from backend/):
    .venv\\Scripts\\python.exe -m app.attacks --scenario all
    .venv\\Scripts\\python.exe -m app.attacks --scenario impersonation
    .venv\\Scripts\\python.exe -m app.attacks --scenario fake-reviews
    .venv\\Scripts\\python.exe -m app.attacks --scenario bad-work

Exit codes:
    0 -> all executed scenarios contained
    1 -> at least one scenario escaped containment
    2 -> setup or evidence error (inconclusive) without an observed escape
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from app.config import PROJECT_ROOT, Settings
from app.db import Database
from app.identity import KeyStore
from app.lab import SUPPORTED_SCENARIOS, create_lab_run_record, execute_lab_scenario


async def run_scenarios_isolated(
    scenarios: list[str],
    *,
    evidence_dir: Path | None = None,
) -> tuple[int, list[dict]]:
    """Run requested scenarios against a fresh temporary SQLite database and keystore."""
    results: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="agenttrust-lab-") as tmp:
        tmp_path = Path(tmp)
        db_file = tmp_path / "lab.db"
        key_dir = tmp_path / "keys"
        cfg = Settings(
            app_mode="mock",
            database_url=f"sqlite:///{db_file.as_posix()}",
            agent_key_dir=str(key_dir),
            mock_delay_ms=0,
        )
        db = Database(cfg.resolved_database_url)
        db.init_schema()
        ks = KeyStore(cfg.resolved_key_dir)

        try:
            for sc in scenarios:
                try:
                    meta = create_lab_run_record(db, sc)
                    run_data = await execute_lab_scenario(
                        db,
                        ks,
                        cfg,
                        run_id=meta["run_id"],
                        scope_id=meta["scope_id"],
                        scenario=sc,
                    )
                    results.append(run_data)
                except Exception as exc:
                    results.append(
                        {
                            "scenario": sc,
                            "execution_state": "failed",
                            "verdict": "inconclusive",
                            "error_message": str(exc),
                            "checks": [],
                            "before_after": {},
                            "reputation_changes": [],
                            "evidence_refs": [],
                        }
                    )
        finally:
            db.dispose()

    saved_path: Path | None = None
    if evidence_dir is not None:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        label = "all" if len(scenarios) > 1 else scenarios[0]
        saved_path = evidence_dir / f"lab-{label}-{stamp}.json"
        saved_path.write_text(json.dumps({"generated_at": stamp, "runs": results}, indent=2), encoding="utf-8")

    has_escape = any(r.get("verdict") == "escaped" for r in results)
    has_inconclusive = any(r.get("verdict") != "contained" for r in results)
    exit_code = 1 if has_escape else (2 if has_inconclusive else 0)

    for r in results:
        passed_cnt = sum(1 for c in r.get("checks", []) if c.get("passed") is True)
        total_cnt = len(r.get("checks", []))
        print(f"\n=== Scenario: {r.get('scenario')} | Scope: {r.get('scope_id', '-')} ===")
        print(f"Execution: {r.get('execution_state')} | Verdict: {str(r.get('verdict')).upper()} ({passed_cnt}/{total_cnt} checks passed)")
        if r.get("error_message"):
            print(f"Error: {r['error_message']}")
        for chk in r.get("checks", []):
            mark = "PASS" if chk["passed"] is True else ("FAIL" if chk["passed"] is False else "INCONC")
            print(f"  [{mark}] {chk['label']} (expected={chk['expected']!r}, observed={chk['observed']!r})")
        if r.get("before_after"):
            print("  Reputation before -> after:")
            for aid, info in r["before_after"].items():
                delta = info["after"] - info["before"]
                print(f"    - {info['name']} [{aid[:8]}]: {info['before']} -> {info['after']} ({delta:+d})")
        print(f"  Evidence refs ({len(r.get('evidence_refs', []))}): {', '.join(ref[:12] for ref in r.get('evidence_refs', [])[:6])}")

    if saved_path is not None:
        print(f"\nSaved redacted evidence: {saved_path}")
    return exit_code, results


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AgentTrust Security Lab attack simulations.")
    parser.add_argument(
        "--scenario",
        choices=["all", *SUPPORTED_SCENARIOS],
        default="all",
        help="Scenario to run in a fresh isolated DB/keystore.",
    )
    parser.add_argument(
        "--evidence-dir",
        type=str,
        default=str(PROJECT_ROOT / "evidence"),
        help="Directory for redacted JSON evidence output (pass empty string to skip writing).",
    )
    args = parser.parse_args()
    selected = list(SUPPORTED_SCENARIOS) if args.scenario == "all" else [args.scenario]
    ev_dir = Path(args.evidence_dir) if args.evidence_dir else None
    code, _ = asyncio.run(run_scenarios_isolated(selected, evidence_dir=ev_dir))
    sys.exit(code)


if __name__ == "__main__":
    main()
