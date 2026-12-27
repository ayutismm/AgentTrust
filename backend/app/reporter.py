"""Reporter role: builds grounded structured deliverables strictly from approved snapshots."""

from __future__ import annotations

from typing import Any

from app.errors import AppError
from app.identity import sha256_digest


def _fmt_inr(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    rupees, rem = divmod(abs(paise), 100)
    return f"{sign}₹{rupees}" if rem == 0 else f"{sign}₹{rupees}.{rem:02d}"


def _fmt_score(hundredths: int) -> str:
    w, f = divmod(hundredths, 100)
    return f"{w}.{f:02d}"


def compose_grounded_report(
    *,
    approved_snapshot: dict[str, Any],
    approved_snapshot_digest: str,
    approved_snapshot_ref: str,
    task_description: str,
    narrative_summary: str,
    cited_fact_refs: list[str],
    mode: str,
) -> dict[str, Any]:
    """Assemble final structured report strictly from verified snapshot fields."""
    # Never trust an unhashed or tampered snapshot.
    if sha256_digest(approved_snapshot) != approved_snapshot_digest:
        raise AppError("DIGEST_MISMATCH", "Approved snapshot failed integrity recheck before report assembly.", status_code=409)

    rows = list(approved_snapshot["rows"])
    excluded = list(approved_snapshot["excluded"])
    winner_id = approved_snapshot["winner_id"]
    runner_up_id = approved_snapshot["runner_up_id"]
    deltas = approved_snapshot["comparison_deltas"]
    weights = approved_snapshot["weights"]

    source_facts = [
        {
            "quote_id": r["quote_id"],
            "supplier_name": r["supplier_name"],
            "price_paise": r["price_paise"],
            "price_display": _fmt_inr(r["price_paise"]),
            "quality": r["quality"],
            "delivery_days": r["delivery_days"],
            "status": "eligible",
        }
        for r in rows
    ] + [
        {
            "quote_id": ex["quote_id"],
            "supplier_name": ex["supplier_name"],
            "quality": ex["quality"],
            "quality_floor": ex["quality_floor"],
            "reason_code": ex["reason_code"],
            "status": "excluded",
        }
        for ex in excluded
    ]

    comparison_table = [
        {
            "rank": r["rank"],
            "quote_id": r["quote_id"],
            "supplier_name": r["supplier_name"],
            "price_paise": r["price_paise"],
            "price_display": _fmt_inr(r["price_paise"]),
            "quality": r["quality"],
            "delivery_days": r["delivery_days"],
            "cost_points": f"{r['cost_points_num']}/{r['cost_points_den']}",
            "speed_points": f"{r['speed_points_num']}/{r['speed_points_den']}",
            "score_hundredths": r["score_hundredths"],
            "score_display": _fmt_score(r["score_hundredths"]),
            "tie_break_reason": r["tie_break_reason"],
        }
        for r in rows
    ]

    if approved_snapshot["no_eligible_quotes"]:
        headline = "No supplier recommendation: zero quotes met the quality floor."
        runner_up_reason = (
            f"All {len(excluded)} quote(s) were excluded below quality floor {approved_snapshot['quality_floor']}."
        )
        recommendation = {
            "winner_id": None,
            "winner_name": None,
            "winner_score_display": None,
            "headline": headline,
            "runner_up_loss_reason": runner_up_reason,
            "limited_comparison": False,
            "no_eligible_quotes": True,
        }
    else:
        winner = next(r for r in rows if r["quote_id"] == winner_id)
        if deltas and runner_up_id:
            runner_up = next(r for r in rows if r["quote_id"] == runner_up_id)
            score_gap = _fmt_score(deltas["score_diff_hundredths"])
            price_diff = deltas["price_diff_paise"]
            days_diff = deltas["days_diff"]
            qual_diff = deltas["quality_diff"]
            price_phrase = (
                f"{_fmt_inr(abs(price_diff))} higher" if price_diff > 0
                else (f"{_fmt_inr(abs(price_diff))} lower" if price_diff < 0 else "identical in price")
            )
            days_phrase = (
                f"{abs(days_diff)} day(s) faster" if days_diff < 0
                else (f"{abs(days_diff)} day(s) slower" if days_diff > 0 else "identical in delivery time")
            )
            qual_phrase = (
                f"{abs(qual_diff)} point(s) higher quality" if qual_diff > 0
                else (f"{abs(qual_diff)} point(s) lower quality" if qual_diff < 0 else "identical quality")
            )
            runner_up_reason = (
                f"{runner_up['supplier_name']} ({runner_up_id}) scored {_fmt_score(runner_up['score_hundredths'])}, "
                f"trailing {winner['supplier_name']} ({winner_id}, {_fmt_score(winner['score_hundredths'])}) by {score_gap} points. "
                f"The winner is {price_phrase}, {days_phrase}, with {qual_phrase} "
                f"under weights {weights['cost']}% cost / {weights['quality']}% quality / {weights['speed']}% speed."
            )
            headline = f"Recommended supplier: {winner['supplier_name']} ({winner_id}) with score {_fmt_score(winner['score_hundredths'])}."
        else:
            runner_up_reason = (
                f"Only one quote ({winner_id}) met the quality floor of {approved_snapshot['quality_floor']}; comparison is limited."
            )
            headline = f"Limited recommendation: {winner['supplier_name']} ({winner_id}) is the sole eligible supplier ({_fmt_score(winner['score_hundredths'])})."

        recommendation = {
            "winner_id": winner["quote_id"],
            "winner_name": winner["supplier_name"],
            "winner_score_hundredths": winner["score_hundredths"],
            "winner_score_display": _fmt_score(winner["score_hundredths"]),
            "headline": headline,
            "runner_up_loss_reason": runner_up_reason,
            "limited_comparison": approved_snapshot["limited_comparison"],
            "no_eligible_quotes": False,
        }

    # Filter cited facts strictly to those present in the approved snapshot (grounding gate also rejects extras).
    permitted = set(approved_snapshot["fact_refs"])
    safe_cited = [r for r in cited_fact_refs if r in permitted]
    if not safe_cited:
        safe_cited = list(approved_snapshot["fact_refs"][:12])

    return {
        "task_id": approved_snapshot["task_id"],
        "task_description": task_description,
        "approved_snapshot_ref": approved_snapshot_ref,
        "approved_snapshot_digest": approved_snapshot_digest,
        "input_digest": approved_snapshot["input_digest"],
        "policy_version": approved_snapshot["policy_version"],
        "mode": mode,
        "weights": weights,
        "quality_floor": approved_snapshot["quality_floor"],
        "winner_id": winner_id,
        "source_facts": source_facts,
        "comparison_table": comparison_table,
        "excluded": excluded,
        "recommendation": recommendation,
        "narrative": narrative_summary.strip()[:1500],
        "cited_fact_refs": safe_cited,
        "caveats_and_limitations": [
            "Synthetic demonstration data only; no real procurement or external vendor verification occurred.",
            "Results are sensitive to the selected candidate set, quality floor, and cost/quality/speed weights.",
            "Mathematical verification confirms arithmetic consistency against frozen input, not source quote truthfulness or optimal business priorities.",
            "Qualitative prose explanation may still be less thorough than quantitative table checks.",
        ],
    }
