"""Independent mathematical Verifier using pure integer numerator/denominator arithmetic.

IMPORTANT: This module intentionally shares NO calculation helpers with `suppliers.py`.
It re-reads the frozen dataset, policy version, and weights independently, recomputes
every normalized ratio and weighted score with exact integer math and quotient/remainder
half-up rounding, and quarantines any contribution containing a discrepancy.
"""

from __future__ import annotations

import math
from typing import Any

from app.identity import sha256_digest


def _reduce_fraction(num: int, den: int) -> tuple[int, int]:
    """Reduce non-negative integer fraction num/den to lowest terms."""
    if den <= 0:
        raise ValueError("Denominator must be positive.")
    if num == 0:
        return 0, 1
    g = math.gcd(num, den)
    return num // g, den // g


def _round_half_up_from_ints(num: int, den: int) -> int:
    """Multiply non-negative integer fraction (num/den) by 100 and round half-up using divmod."""
    scaled_num = num * 100
    quotient, remainder = divmod(scaled_num, den)
    if remainder * 2 >= den:
        quotient += 1
    return quotient


def _fmt_hundredths(value: int) -> str:
    whole, frac = divmod(value, 100)
    return f"{whole}.{frac:02d}"


def recompute_suppliers_independent(
    *,
    frozen_dataset: dict[str, Any],
    weights: dict[str, int],
    quality_floor: int,
    expected_input_digest: str,
    policy_version: str,
) -> dict[str, Any]:
    """Pure integer numerator/denominator independent calculation (no shared code with suppliers.py)."""
    raw_quotes = frozen_dataset["quotes"]
    currency = frozen_dataset["currency"]

    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for item in raw_quotes:
        if item["quality"] < quality_floor:
            dropped.append(
                {
                    "quote_id": item["quote_id"],
                    "supplier_name": item["supplier_name"],
                    "quality": item["quality"],
                    "quality_floor": quality_floor,
                    "reason_code": "BELOW_QUALITY_FLOOR",
                }
            )
        else:
            kept.append(item)

    dropped.sort(key=lambda d: d["quote_id"])
    permitted_facts: list[str] = [f"fact:excluded:{d['quote_id']}" for d in dropped]

    if not kept:
        return {
            "policy_version": policy_version,
            "input_digest": expected_input_digest,
            "currency": currency,
            "weights": {"cost": int(weights["cost"]), "quality": int(weights["quality"]), "speed": int(weights["speed"])},
            "quality_floor": int(quality_floor),
            "eligible_ids": [],
            "excluded": dropped,
            "rows": [],
            "winner_id": None,
            "runner_up_id": None,
            "comparison_deltas": None,
            "limited_comparison": False,
            "no_eligible_quotes": True,
            "fact_refs": sorted(set(permitted_facts)),
        }

    p_vals = [x["price_paise"] for x in kept]
    d_vals = [x["delivery_days"] for x in kept]
    p_lo, p_hi = min(p_vals), max(p_vals)
    d_lo, d_hi = min(d_vals), max(d_vals)
    p_delta = p_hi - p_lo
    d_delta = d_hi - d_lo

    wc = int(weights["cost"])
    wq = int(weights["quality"])
    ws = int(weights["speed"])

    computed: list[dict[str, Any]] = []
    for q in kept:
        c_num, c_den = (100, 1) if p_delta == 0 else _reduce_fraction(100 * (p_hi - q["price_paise"]), p_delta)
        s_num, s_den = (100, 1) if d_delta == 0 else _reduce_fraction(100 * (d_hi - q["delivery_days"]), d_delta)
        q_num, q_den = int(q["quality"]), 1

        # Exact integer addition: (wc/100)*(c_num/c_den) + (wq/100)*(q_num/1) + (ws/100)*(s_num/s_den)
        common_den = 100 * c_den * s_den
        total_num = (
            wc * c_num * s_den
            + wq * q_num * c_den * s_den
            + ws * s_num * c_den
        )
        red_num, red_den = _reduce_fraction(total_num, common_den)
        score_hundredths = _round_half_up_from_ints(red_num, red_den)

        computed.append(
            {
                "quote_id": q["quote_id"],
                "supplier_name": q["supplier_name"],
                "price_paise": int(q["price_paise"]),
                "quality": int(q["quality"]),
                "delivery_days": int(q["delivery_days"]),
                "cost_points_num": c_num,
                "cost_points_den": c_den,
                "speed_points_num": s_num,
                "speed_points_den": s_den,
                "score_hundredths": score_hundredths,
                "score_display": _fmt_hundredths(score_hundredths),
                "rank": 0,
                "tie_break_reason": "none",
            }
        )

    computed.sort(
        key=lambda r: (
            -r["score_hundredths"],
            r["price_paise"],
            r["delivery_days"],
            -r["quality"],
            r["quote_id"],
        )
    )
    for i, row in enumerate(computed):
        row["rank"] = i + 1
        if i > 0:
            above = computed[i - 1]
            if above["score_hundredths"] == row["score_hundredths"]:
                if above["price_paise"] != row["price_paise"]:
                    row["tie_break_reason"] = "lower_price"
                elif above["delivery_days"] != row["delivery_days"]:
                    row["tie_break_reason"] = "fewer_days"
                elif above["quality"] != row["quality"]:
                    row["tie_break_reason"] = "higher_quality"
                else:
                    row["tie_break_reason"] = "quote_id_asc"
        qid = row["quote_id"]
        permitted_facts.extend(
            [
                f"fact:quote:{qid}:price_paise",
                f"fact:quote:{qid}:quality",
                f"fact:quote:{qid}:delivery_days",
                f"fact:quote:{qid}:score_hundredths",
            ]
        )

    top = computed[0]
    second = computed[1] if len(computed) > 1 else None
    deltas = None
    if second is not None:
        deltas = {
            "winner_id": top["quote_id"],
            "runner_up_id": second["quote_id"],
            "score_diff_hundredths": top["score_hundredths"] - second["score_hundredths"],
            "price_diff_paise": top["price_paise"] - second["price_paise"],
            "days_diff": top["delivery_days"] - second["delivery_days"],
            "quality_diff": top["quality"] - second["quality"],
        }
        permitted_facts.extend(
            [
                "fact:delta:winner_vs_runner_up:score_diff_hundredths",
                "fact:delta:winner_vs_runner_up:price_diff_paise",
                "fact:delta:winner_vs_runner_up:days_diff",
                "fact:delta:winner_vs_runner_up:quality_diff",
            ]
        )

    return {
        "policy_version": policy_version,
        "input_digest": expected_input_digest,
        "currency": currency,
        "weights": {"cost": wc, "quality": wq, "speed": ws},
        "quality_floor": int(quality_floor),
        "eligible_ids": sorted(x["quote_id"] for x in kept),
        "excluded": dropped,
        "rows": computed,
        "winner_id": top["quote_id"],
        "runner_up_id": second["quote_id"] if second else None,
        "comparison_deltas": deltas,
        "limited_comparison": len(computed) == 1,
        "no_eligible_quotes": False,
        "fact_refs": sorted(set(permitted_facts)),
    }


def verify_analysis_contribution(
    *,
    task_id: str,
    contribution_id: str,
    frozen_dataset: dict[str, Any],
    weights: dict[str, int],
    quality_floor: int,
    expected_input_digest: str,
    policy_version: str,
    submitted_payload: dict[str, Any],
) -> dict[str, Any]:
    """Compare every submitted claim against the independent integer calculation."""
    # Recompute input digest independently from frozen source records.
    recomputed_digest = sha256_digest(
        {
            "currency": frozen_dataset["currency"],
            "quotes": frozen_dataset["quotes"],
            "weights": {
                "cost": int(weights["cost"]),
                "quality": int(weights["quality"]),
                "speed": int(weights["speed"]),
            },
            "quality_floor": int(quality_floor),
            "policy_version": policy_version,
        }
    )

    expected = recompute_suppliers_independent(
        frozen_dataset=frozen_dataset,
        weights=weights,
        quality_floor=quality_floor,
        expected_input_digest=recomputed_digest,
        policy_version=policy_version,
    )

    discrepancies: list[dict[str, Any]] = []

    def _diff(quote_id: str | None, field: str, submitted: Any, exp: Any, rule: str, ref: str = "frozen_input") -> None:
        discrepancies.append(
            {
                "quote_id": quote_id,
                "field": field,
                "submitted": submitted,
                "expected": exp,
                "source_ref": ref,
                "rule": rule,
            }
        )

    if recomputed_digest != expected_input_digest:
        _diff(None, "task.input_digest", expected_input_digest, recomputed_digest, "DIGEST_INTEGRITY")

    sub_calc = submitted_payload.get("calculation")
    if not isinstance(sub_calc, dict):
        _diff(None, "calculation", type(sub_calc).__name__, "dict", "MISSING_CALCULATION")
        return {
            "decision": "rejected",
            "reason_code": "CALCULATION_MISMATCH",
            "discrepancies": discrepancies,
            "expected": expected,
            "approved_snapshot": None,
            "approved_snapshot_digest": None,
        }

    # Metadata & digest bindings.
    if sub_calc.get("input_digest") != recomputed_digest:
        _diff(None, "input_digest", sub_calc.get("input_digest"), recomputed_digest, "DIGEST_MISMATCH")
    if sub_calc.get("policy_version") != policy_version:
        _diff(None, "policy_version", sub_calc.get("policy_version"), policy_version, "POLICY_MISMATCH")
    if sub_calc.get("currency") != expected["currency"]:
        _diff(None, "currency", sub_calc.get("currency"), expected["currency"], "UNIT_MISMATCH")
    if sub_calc.get("weights") != expected["weights"]:
        _diff(None, "weights", sub_calc.get("weights"), expected["weights"], "WEIGHTS_MISMATCH")
    if sub_calc.get("quality_floor") != expected["quality_floor"]:
        _diff(None, "quality_floor", sub_calc.get("quality_floor"), expected["quality_floor"], "FLOOR_MISMATCH")

    # Eligible / excluded ID sets (catches omitted, duplicate, or invented quotes).
    sub_eligible_list = sub_calc.get("eligible_ids")
    if not isinstance(sub_eligible_list, list):
        _diff(None, "eligible_ids", sub_eligible_list, expected["eligible_ids"], "ELIGIBLE_SET_MISMATCH")
    else:
        if len(sub_eligible_list) != len(set(sub_eligible_list)):
            _diff(None, "eligible_ids", sub_eligible_list, expected["eligible_ids"], "DUPLICATE_QUOTE_ID")
        if sorted(sub_eligible_list) != expected["eligible_ids"]:
            _diff(None, "eligible_ids", sorted(sub_eligible_list), expected["eligible_ids"], "ELIGIBLE_SET_MISMATCH")

    sub_excluded = sub_calc.get("excluded")
    if not isinstance(sub_excluded, list):
        _diff(None, "excluded", sub_excluded, expected["excluded"], "EXCLUDED_SET_MISMATCH")
    else:
        sub_ex_ids = [e.get("quote_id") for e in sub_excluded if isinstance(e, dict)]
        exp_ex_ids = [e["quote_id"] for e in expected["excluded"]]
        if len(sub_ex_ids) != len(set(sub_ex_ids)) or sorted(sub_ex_ids) != sorted(exp_ex_ids):
            _diff(None, "excluded", sub_ex_ids, exp_ex_ids, "EXCLUDED_SET_MISMATCH")

    # Per-quote rows.
    sub_rows = sub_calc.get("rows")
    if not isinstance(sub_rows, list):
        _diff(None, "rows", type(sub_rows).__name__, "list", "MISSING_ROWS")
    else:
        sub_ids = [r.get("quote_id") for r in sub_rows if isinstance(r, dict)]
        exp_ids = [r["quote_id"] for r in expected["rows"]]
        if len(sub_ids) != len(set(sub_ids)):
            _diff(None, "rows.quote_id", sub_ids, exp_ids, "DUPLICATE_QUOTE_ROW")
        if sorted(sub_ids) != sorted(exp_ids):
            _diff(None, "rows.quote_id", sorted(sub_ids), sorted(exp_ids), "QUOTE_SET_MISMATCH")

        # Check exact row order matches independent rank order.
        if sub_ids != exp_ids:
            _diff(None, "ranking_order", sub_ids, exp_ids, "RANKING_MISMATCH")

        sub_by_id = {r["quote_id"]: r for r in sub_rows if isinstance(r, dict) and "quote_id" in r}
        for exp_row in expected["rows"]:
            qid = exp_row["quote_id"]
            sub_row = sub_by_id.get(qid)
            if sub_row is None:
                continue
            for field, rule in (
                ("supplier_name", "SOURCE_VALUE_MISMATCH"),
                ("price_paise", "SOURCE_VALUE_MISMATCH"),
                ("quality", "SOURCE_VALUE_MISMATCH"),
                ("delivery_days", "SOURCE_VALUE_MISMATCH"),
                ("cost_points_num", "NORMALIZATION_MISMATCH"),
                ("cost_points_den", "NORMALIZATION_MISMATCH"),
                ("speed_points_num", "NORMALIZATION_MISMATCH"),
                ("speed_points_den", "NORMALIZATION_MISMATCH"),
                ("score_hundredths", "CALCULATION_MISMATCH"),
                ("rank", "RANKING_MISMATCH"),
            ):
                if sub_row.get(field) != exp_row[field]:
                    _diff(qid, field, sub_row.get(field), exp_row[field], rule, ref=f"quote:{qid}")

    # Winner, runner-up, and comparison deltas.
    if sub_calc.get("winner_id") != expected["winner_id"]:
        _diff(None, "winner_id", sub_calc.get("winner_id"), expected["winner_id"], "WINNER_MISMATCH")
    if sub_calc.get("runner_up_id") != expected["runner_up_id"]:
        _diff(None, "runner_up_id", sub_calc.get("runner_up_id"), expected["runner_up_id"], "RUNNER_UP_MISMATCH")
    if sub_calc.get("comparison_deltas") != expected["comparison_deltas"]:
        _diff(None, "comparison_deltas", sub_calc.get("comparison_deltas"), expected["comparison_deltas"], "DELTA_MISMATCH")

    # Referenced fact IDs must all belong to permitted ground-truth facts.
    allowed_fact_set = set(expected["fact_refs"])
    sub_facts = sub_calc.get("fact_refs", [])
    if not isinstance(sub_facts, list):
        _diff(None, "fact_refs", sub_facts, sorted(allowed_fact_set), "INVALID_FACT_REFS")
    else:
        invented = [f for f in sub_facts if f not in allowed_fact_set]
        if invented:
            _diff(None, "fact_refs", invented, "subset of permitted facts", "UNGROUNDED_FACT_REF")

    # Also validate any fact_refs cited by the Analyst's narrative block.
    narrative_refs = submitted_payload.get("cited_fact_refs", [])
    if isinstance(narrative_refs, list):
        bad_narr = [f for f in narrative_refs if f not in allowed_fact_set]
        if bad_narr:
            _diff(None, "cited_fact_refs", bad_narr, "subset of permitted facts", "UNGROUNDED_FACT_REF")

    if discrepancies:
        return {
            "decision": "rejected",
            "reason_code": "CALCULATION_MISMATCH",
            "discrepancies": discrepancies,
            "expected": expected,
            "approved_snapshot": None,
            "approved_snapshot_digest": None,
        }

    approved_snapshot = {
        "snapshot_version": 1,
        "task_id": task_id,
        "contribution_id": contribution_id,
        "input_digest": recomputed_digest,
        "policy_version": policy_version,
        "currency": expected["currency"],
        "weights": expected["weights"],
        "quality_floor": expected["quality_floor"],
        "eligible_ids": expected["eligible_ids"],
        "excluded": expected["excluded"],
        "rows": expected["rows"],
        "winner_id": expected["winner_id"],
        "runner_up_id": expected["runner_up_id"],
        "comparison_deltas": expected["comparison_deltas"],
        "limited_comparison": expected["limited_comparison"],
        "no_eligible_quotes": expected["no_eligible_quotes"],
        "fact_refs": expected["fact_refs"],
    }
    snapshot_digest = sha256_digest(approved_snapshot)
    return {
        "decision": "approved",
        "reason_code": "VERIFIED",
        "discrepancies": [],
        "expected": expected,
        "approved_snapshot": approved_snapshot,
        "approved_snapshot_digest": snapshot_digest,
    }


def verify_report_grounding(
    *,
    approved_snapshot: dict[str, Any],
    approved_snapshot_digest: str,
    report_payload: dict[str, Any],
) -> tuple[bool, list[dict[str, Any]]]:
    """Ensure Reporter output references the exact approved snapshot digest and only permitted facts/quotes."""
    issues: list[dict[str, Any]] = []
    recomputed = sha256_digest(approved_snapshot)
    if recomputed != approved_snapshot_digest:
        issues.append({"field": "approved_snapshot_digest", "rule": "SNAPSHOT_DIGEST_MISMATCH"})
    if report_payload.get("approved_snapshot_digest") != approved_snapshot_digest:
        issues.append({"field": "report.approved_snapshot_digest", "rule": "SNAPSHOT_DIGEST_MISMATCH"})
    if report_payload.get("winner_id") != approved_snapshot.get("winner_id"):
        issues.append({"field": "report.winner_id", "rule": "WINNER_MISMATCH"})

    allowed_quotes = set(approved_snapshot["eligible_ids"]) | {e["quote_id"] for e in approved_snapshot["excluded"]}
    for row in report_payload.get("comparison_table", []):
        if row.get("quote_id") not in allowed_quotes:
            issues.append({"field": "comparison_table.quote_id", "rule": "INVENTED_QUOTE_ID", "value": row.get("quote_id")})

    allowed_facts = set(approved_snapshot["fact_refs"])
    for ref in report_payload.get("cited_fact_refs", []):
        if ref not in allowed_facts:
            issues.append({"field": "cited_fact_refs", "rule": "UNGROUNDED_FACT_REF", "value": ref})

    # Verify table scores match snapshot verbatim.
    snap_rows = {r["quote_id"]: r for r in approved_snapshot["rows"]}
    for row in report_payload.get("comparison_table", []):
        qid = row.get("quote_id")
        if qid in snap_rows:
            if row.get("score_hundredths") != snap_rows[qid]["score_hundredths"]:
                issues.append({"field": f"comparison_table.{qid}.score_hundredths", "rule": "CALCULATION_MISMATCH"})
            if row.get("price_paise") != snap_rows[qid]["price_paise"]:
                issues.append({"field": f"comparison_table.{qid}.price_paise", "rule": "SOURCE_VALUE_MISMATCH"})

    return (len(issues) == 0), issues
