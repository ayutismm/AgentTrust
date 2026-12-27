"""Analyst primary supplier evaluation using exact Python Fraction rational arithmetic.

NOTE: This module belongs solely to the Analyst role. The Verifier role in
`verifier.py` implements an independent integer numerator/denominator engine
and must NOT import any scoring function from here.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from app.config import get_policy_version, load_datasets
from app.errors import AppError
from app.identity import sha256_digest


def validate_quote_set(raw_dataset: dict[str, Any], weights: dict[str, int], quality_floor: int) -> dict[str, Any]:
    """Validate synthetic quote inputs, bounds, units, unique IDs, and weights."""
    bounds = load_datasets()["bounds"]
    min_q = int(bounds["min_quotes"])
    max_q = int(bounds["max_quotes"])
    max_text = int(bounds["max_text_length"])

    if not isinstance(raw_dataset, dict):
        raise AppError("VALIDATION_ERROR", "Dataset must be an object.", status_code=422)

    currency = raw_dataset.get("currency")
    if currency != "INR":
        raise AppError(
            "VALIDATION_ERROR",
            f"Only currency 'INR' is supported (got '{currency}').",
            status_code=422,
            field_errors={"currency": "Must be INR."},
        )

    quotes = raw_dataset.get("quotes")
    if not isinstance(quotes, list) or len(quotes) < min_q or len(quotes) > max_q:
        raise AppError(
            "VALIDATION_ERROR",
            f"Quote set must contain between {min_q} and {max_q} rows.",
            status_code=422,
            field_errors={"quotes": f"Expected {min_q}-{max_q} quotes."},
        )

    seen_ids: set[str] = set()
    clean_quotes: list[dict[str, Any]] = []
    for idx, q in enumerate(quotes):
        if not isinstance(q, dict):
            raise AppError("VALIDATION_ERROR", f"Quote at index {idx} must be an object.", status_code=422)
        qid = q.get("quote_id")
        if not isinstance(qid, str) or not qid.strip() or len(qid) > 32:
            raise AppError("VALIDATION_ERROR", f"Quote {idx} missing valid quote_id.", status_code=422)
        if qid in seen_ids:
            raise AppError("VALIDATION_ERROR", f"Duplicate quote_id '{qid}'.", status_code=422)
        seen_ids.add(qid)

        supplier = q.get("supplier_name")
        product = q.get("product")
        if not isinstance(supplier, str) or not supplier.strip() or len(supplier) > max_text:
            raise AppError("VALIDATION_ERROR", f"Quote '{qid}' has invalid supplier_name.", status_code=422)
        if not isinstance(product, str) or not product.strip() or len(product) > max_text:
            raise AppError("VALIDATION_ERROR", f"Quote '{qid}' has invalid product.", status_code=422)

        for field_name, min_val, max_val in (
            ("quantity", 1, 10_000_000),
            ("price_paise", 1, 1_000_000_000),
            ("delivery_days", 1, 3650),
            ("quality", 0, 100),
        ):
            val = q.get(field_name)
            if not isinstance(val, int) or isinstance(val, bool) or val < min_val or val > max_val:
                raise AppError(
                    "VALIDATION_ERROR",
                    f"Quote '{qid}' field '{field_name}' must be an integer in [{min_val}, {max_val}].",
                    status_code=422,
                    field_errors={field_name: f"Integer in [{min_val}, {max_val}] required."},
                )

        clean_quotes.append(
            {
                "quote_id": qid.strip(),
                "supplier_name": supplier.strip(),
                "product": product.strip(),
                "quantity": q["quantity"],
                "price_paise": q["price_paise"],
                "quality": q["quality"],
                "delivery_days": q["delivery_days"],
            }
        )

    if not isinstance(quality_floor, int) or isinstance(quality_floor, bool) or not (0 <= quality_floor <= 100):
        raise AppError("VALIDATION_ERROR", "quality_floor must be an integer in [0, 100].", status_code=422)

    for wk in ("cost", "quality", "speed"):
        wv = weights.get(wk)
        if not isinstance(wv, int) or isinstance(wv, bool) or wv < 0 or wv > 100:
            raise AppError("VALIDATION_ERROR", f"Weight '{wk}' must be an integer in [0, 100].", status_code=422)
    if weights["cost"] + weights["quality"] + weights["speed"] != 100:
        raise AppError("VALIDATION_ERROR", "Weights must sum to 100.", status_code=422)

    return {
        "id": str(raw_dataset.get("id", "custom-synthetic")),
        "title": str(raw_dataset.get("title", "Synthetic Quote Set"))[:max_text],
        "description": str(raw_dataset.get("description", ""))[:400],
        "product": str(raw_dataset.get("product", clean_quotes[0]["product"]))[:max_text],
        "quantity": int(raw_dataset.get("quantity", clean_quotes[0]["quantity"])),
        "currency": "INR",
        "synthetic": True,
        "quotes": clean_quotes,
    }


def compute_input_digest(frozen_dataset: dict[str, Any], weights: dict[str, int], quality_floor: int, policy_version: str | None = None) -> str:
    """Compute canonical SHA-256 digest binding frozen quotes, weights, floor, and policy version."""
    return sha256_digest(
        {
            "currency": frozen_dataset["currency"],
            "quotes": frozen_dataset["quotes"],
            "weights": {
                "cost": int(weights["cost"]),
                "quality": int(weights["quality"]),
                "speed": int(weights["speed"]),
            },
            "quality_floor": int(quality_floor),
            "policy_version": policy_version or get_policy_version(),
        }
    )


def _round_half_up_hundredths(frac: Fraction) -> int:
    """Round an exact non-negative Fraction once to integer hundredths (round-half-up)."""
    scaled = frac * 100
    quotient, remainder = divmod(scaled.numerator, scaled.denominator)
    if remainder * 2 >= scaled.denominator:
        quotient += 1
    return quotient


def _format_hundredths(hundredths: int) -> str:
    whole, frac = divmod(hundredths, 100)
    return f"{whole}.{frac:02d}"


def format_paise_inr(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    rupees, rem = divmod(abs_p, 100)
    if rem == 0:
        return f"{sign}INR {rupees}"
    return f"{sign}INR {rupees}.{rem:02d}"


def evaluate_suppliers_rational(
    *,
    frozen_dataset: dict[str, Any],
    weights: dict[str, int],
    quality_floor: int,
    input_digest: str,
    policy_version: str,
) -> dict[str, Any]:
    """Analyst primary evaluation using exact Fraction arithmetic (zero float drift)."""
    quotes = list(frozen_dataset["quotes"])
    eligible: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for q in quotes:
        if q["quality"] < quality_floor:
            excluded.append(
                {
                    "quote_id": q["quote_id"],
                    "supplier_name": q["supplier_name"],
                    "quality": q["quality"],
                    "quality_floor": quality_floor,
                    "reason_code": "BELOW_QUALITY_FLOOR",
                }
            )
        else:
            eligible.append(q)

    eligible_ids = [q["quote_id"] for q in eligible]
    fact_refs: list[str] = []
    for ex in excluded:
        fact_refs.append(f"fact:excluded:{ex['quote_id']}")

    if not eligible:
        return {
            "policy_version": policy_version,
            "input_digest": input_digest,
            "currency": frozen_dataset["currency"],
            "weights": {"cost": weights["cost"], "quality": weights["quality"], "speed": weights["speed"]},
            "quality_floor": quality_floor,
            "eligible_ids": [],
            "excluded": excluded,
            "rows": [],
            "winner_id": None,
            "runner_up_id": None,
            "comparison_deltas": None,
            "limited_comparison": False,
            "no_eligible_quotes": True,
            "fact_refs": sorted(set(fact_refs)),
        }

    prices = [q["price_paise"] for q in eligible]
    days = [q["delivery_days"] for q in eligible]
    min_price, max_price = min(prices), max(prices)
    min_days, max_days = min(days), max(days)
    price_span = max_price - min_price
    days_span = max_days - min_days

    w_cost = Fraction(weights["cost"], 100)
    w_qual = Fraction(weights["quality"], 100)
    w_speed = Fraction(weights["speed"], 100)

    scored_rows: list[dict[str, Any]] = []
    for q in eligible:
        if price_span == 0:
            cost_pts = Fraction(100, 1)
        else:
            cost_pts = Fraction(100 * (max_price - q["price_paise"]), price_span)

        if days_span == 0:
            speed_pts = Fraction(100, 1)
        else:
            speed_pts = Fraction(100 * (max_days - q["delivery_days"]), days_span)

        qual_pts = Fraction(q["quality"], 1)
        exact_total = w_cost * cost_pts + w_qual * qual_pts + w_speed * speed_pts
        hundredths = _round_half_up_hundredths(exact_total)

        scored_rows.append(
            {
                "quote_id": q["quote_id"],
                "supplier_name": q["supplier_name"],
                "price_paise": q["price_paise"],
                "quality": q["quality"],
                "delivery_days": q["delivery_days"],
                "cost_points_num": cost_pts.numerator,
                "cost_points_den": cost_pts.denominator,
                "speed_points_num": speed_pts.numerator,
                "speed_points_den": speed_pts.denominator,
                "score_hundredths": hundredths,
                "score_display": _format_hundredths(hundredths),
                "rank": 0,
                "tie_break_reason": "none",
            }
        )

    # Sort on stored score_hundredths desc, lower price, fewer days, higher quality, quote_id asc.
    scored_rows.sort(
        key=lambda r: (
            -r["score_hundredths"],
            r["price_paise"],
            r["delivery_days"],
            -r["quality"],
            r["quote_id"],
        )
    )

    for idx, row in enumerate(scored_rows):
        row["rank"] = idx + 1
        if idx > 0:
            prev = scored_rows[idx - 1]
            if prev["score_hundredths"] == row["score_hundredths"]:
                if prev["price_paise"] != row["price_paise"]:
                    row["tie_break_reason"] = "lower_price"
                elif prev["delivery_days"] != row["delivery_days"]:
                    row["tie_break_reason"] = "fewer_days"
                elif prev["quality"] != row["quality"]:
                    row["tie_break_reason"] = "higher_quality"
                else:
                    row["tie_break_reason"] = "quote_id_asc"
        fact_refs.extend(
            [
                f"fact:quote:{row['quote_id']}:price_paise",
                f"fact:quote:{row['quote_id']}:quality",
                f"fact:quote:{row['quote_id']}:delivery_days",
                f"fact:quote:{row['quote_id']}:score_hundredths",
            ]
        )

    winner = scored_rows[0]
    runner_up = scored_rows[1] if len(scored_rows) > 1 else None
    deltas = None
    if runner_up is not None:
        deltas = {
            "winner_id": winner["quote_id"],
            "runner_up_id": runner_up["quote_id"],
            "score_diff_hundredths": winner["score_hundredths"] - runner_up["score_hundredths"],
            "price_diff_paise": winner["price_paise"] - runner_up["price_paise"],
            "days_diff": winner["delivery_days"] - runner_up["delivery_days"],
            "quality_diff": winner["quality"] - runner_up["quality"],
        }
        fact_refs.extend(
            [
                "fact:delta:winner_vs_runner_up:score_diff_hundredths",
                "fact:delta:winner_vs_runner_up:price_diff_paise",
                "fact:delta:winner_vs_runner_up:days_diff",
                "fact:delta:winner_vs_runner_up:quality_diff",
            ]
        )

    return {
        "policy_version": policy_version,
        "input_digest": input_digest,
        "currency": frozen_dataset["currency"],
        "weights": {"cost": weights["cost"], "quality": weights["quality"], "speed": weights["speed"]},
        "quality_floor": quality_floor,
        "eligible_ids": sorted(eligible_ids),
        "excluded": sorted(excluded, key=lambda e: e["quote_id"]),
        "rows": scored_rows,
        "winner_id": winner["quote_id"],
        "runner_up_id": runner_up["quote_id"] if runner_up else None,
        "comparison_deltas": deltas,
        "limited_comparison": len(scored_rows) == 1,
        "no_eligible_quotes": False,
        "fact_refs": sorted(set(fact_refs)),
    }
