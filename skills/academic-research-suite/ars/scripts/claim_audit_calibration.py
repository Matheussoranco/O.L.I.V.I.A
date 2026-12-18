from __future__ import annotations

import os
import re
import sys
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _claim_audit_constants import is_true_partial_breakdown  # noqa: E402

_RE_MNC_ID = re.compile(r"^MNC-[0-9]+$")
_RE_NC_ID = re.compile(r"^NC-C[0-9]{3,}-[0-9]+$")

DEFAULT_FNR_THRESHOLD = 0.15
DEFAULT_FPR_THRESHOLD = 0.10

ALIGNMENT_JUDGMENTS = frozenset(
    {"SUPPORTED", "UNSUPPORTED", "AMBIGUOUS", "RETRIEVAL_FAILED"}
)
CONSTRAINT_JUDGMENTS = frozenset({"VIOLATED", "NOT_VIOLATED"})
TUPLE_KINDS = frozenset({"alignment", "constraint"})

PER_CLASS_KEYS = ("SUPPORTED", "UNSUPPORTED", "AMBIGUOUS", "violated_constraint")

_CONSTRAINT_REQUIRED_EITHER = ("constraint_under_test_rule_text", "manifest_fixture_path")
_ALIGNMENT_FORBIDDEN = (
    "constraint_under_test_id",
    "constraint_under_test_rule_text",
    "manifest_fixture_path",
)


class GoldSetValidationError(ValueError):
    pass


def validate_gold_set(tuples: list[dict[str, Any]]) -> None:
    not_violated_constraint_count = 0
    for idx, tup in enumerate(tuples):
        kind = tup.get("tuple_kind")
        if kind not in TUPLE_KINDS:
            raise GoldSetValidationError(
                f"tuple {idx}: invalid tuple_kind {kind!r} "
                f"(rule (a); must be one of {sorted(TUPLE_KINDS)})"
            )
        expected = tup.get("expected_judgment")
        if kind == "alignment":
            if expected not in ALIGNMENT_JUDGMENTS:
                raise GoldSetValidationError(
                    f"tuple {idx}: alignment tuple has invalid "
                    f"expected_judgment {expected!r} "
                    f"(rule (b); must be one of {sorted(ALIGNMENT_JUDGMENTS)})"
                )
            for forbidden in _ALIGNMENT_FORBIDDEN:
                if forbidden in tup:
                    raise GoldSetValidationError(
                        f"tuple {idx}: alignment tuple must not carry "
                        f"constraint field {forbidden!r} (rule (b))"
                    )
            if tup.get("expected_prompt_verdict") == "PARTIAL" and not tup.get("expected_sub_claims"):
                raise GoldSetValidationError(
                    f"tuple {idx}: PARTIAL fixture must declare non-empty "
                    f"expected_sub_claims (rule (e); else the atomic-decomposition "
                    f"subset metric is silently skipped)"
                )
        else:
            if expected not in CONSTRAINT_JUDGMENTS:
                raise GoldSetValidationError(
                    f"tuple {idx}: constraint tuple has invalid "
                    f"expected_judgment {expected!r} "
                    f"(rule (c); must be one of {sorted(CONSTRAINT_JUDGMENTS)})"
                )
            if "constraint_under_test_id" not in tup:
                raise GoldSetValidationError(
                    f"tuple {idx}: constraint tuple missing "
                    f"constraint_under_test_id (rule (c))"
                )
            if not any(tup.get(field) for field in _CONSTRAINT_REQUIRED_EITHER):
                raise GoldSetValidationError(
                    f"tuple {idx}: constraint tuple missing both "
                    f"constraint_under_test_rule_text and manifest_fixture_path "
                    f"(rule (c); at least one required so the judge has a rule to evaluate)"
                )
            if expected == "NOT_VIOLATED":
                not_violated_constraint_count += 1
    if not_violated_constraint_count < 3:
        raise GoldSetValidationError(
            f"gold set has only {not_violated_constraint_count} NOT_VIOLATED "
            f"constraint tuple(s); rule (d) requires ≥3 so constraint FPR is "
            f"measurable and T-C1 can fail-on-threshold for the constraint line"
        )


def _resolve_constraint_rule_text(tup: dict[str, Any]) -> str:
    inline_rule = tup.get("constraint_under_test_rule_text")
    if inline_rule:
        return inline_rule
    manifest_path = tup.get("manifest_fixture_path")
    if manifest_path:
        raise NotImplementedError(
            f"constraint tuple references manifest_fixture_path={manifest_path!r} "
            "but the v3.8.0 calibration runner does not yet resolve manifest "
            "fixtures into rule text. Author the tuple with an inline "
            "constraint_under_test_rule_text, or wait for the manifest resolver "
            "(post-v3.8). validate_gold_set accepts both forms per spec §7.7 "
            "rule (c), but the runner only supports the inline form today."
        )
    raise GoldSetValidationError(
        f"constraint tuple {tup.get('constraint_under_test_id')!r} reached "
        "run_calibration with neither inline rule_text nor manifest_fixture_path; "
        "validate_gold_set should have rejected this at ingestion (rule (c))"
    )


def _derive_constraint_scope(constraint_id: str) -> str:
    if not isinstance(constraint_id, str):
        raise GoldSetValidationError(
            f"constraint_under_test_id must be str; got {type(constraint_id).__name__}"
        )
    if _RE_MNC_ID.match(constraint_id):
        return "MNC"
    if _RE_NC_ID.match(constraint_id):
        return "NC"
    raise GoldSetValidationError(
        f"constraint_under_test_id {constraint_id!r} does not match "
        f"expected shape (MNC-N or NC-CN-M per spec §3.2)"
    )


def _breakdown_covers_expected(
    breakdown: Any, expected_sub_claims: Any
) -> bool:
    if not expected_sub_claims:
        return True
    if not isinstance(breakdown, list):
        return False
    items = [it for it in breakdown if isinstance(it, dict)]
    if not all(isinstance(e, dict) for e in expected_sub_claims):
        return False

    def _item_text(item: dict[str, Any]) -> str:
        text = item.get("sub_claim_text")
        return text.lower() if isinstance(text, str) else ""

    def _has_tokens(text_l: str, tokens: Any) -> bool:
        return bool(tokens) and all(
            isinstance(t, str) and t.lower() in text_l for t in (tokens or [])
        )

    def _matches(exp_idx: int, item: dict[str, Any]) -> bool:
        expected = expected_sub_claims[exp_idx]
        text_l = _item_text(item)
        if not _has_tokens(text_l, expected.get("key_tokens")):
            return False
        exp_verdict = expected.get("sub_verdict")
        if exp_verdict is not None and item.get("sub_verdict") != exp_verdict:
            return False
        for other_idx, other in enumerate(expected_sub_claims):
            if other_idx == exp_idx:
                continue
            if _has_tokens(text_l, other.get("key_tokens")):
                return False
        return True

    used: set[int] = set()
    for exp_idx in range(len(expected_sub_claims)):
        match_idx = next(
            (i for i, item in enumerate(items) if i not in used and _matches(exp_idx, item)),
            None,
        )
        if match_idx is None:
            return False
        used.add(match_idx)
    return True


def _zero_division_safe(numerator: int, denominator: int) -> float:
    if denominator == 0:
        return 0.0
    return numerator / denominator


def run_calibration(
    gold_set: list[dict[str, Any]],
    *,
    judge_fn: Callable[..., dict[str, Any]],
    thresholds: dict[str, float] | None = None,
) -> dict[str, Any]:
    validate_gold_set(gold_set)
    if thresholds is None:
        thresholds = {"FNR": DEFAULT_FNR_THRESHOLD, "FPR": DEFAULT_FPR_THRESHOLD}

    per_class_stats: dict[str, dict[str, int]] = {
        cls: {"FN": 0, "FP": 0, "n_positive": 0, "n_negative": 0}
        for cls in PER_CLASS_KEYS
    }
    aggregate_FN = 0
    aggregate_FP = 0
    aggregate_n_positive = 0
    aggregate_n_negative = 0

    n_alignment = 0
    n_constraint = 0

    n_partial = 0
    partial_misses = 0

    for tup in gold_set:
        kind = tup["tuple_kind"]
        expected = tup["expected_judgment"]
        if kind == "alignment":
            n_alignment += 1
            response = judge_fn(
                claim_text=tup["claim_text"],
                retrieved_excerpt=tup.get("ref_text_excerpt"),
                anchor_kind=tup.get("anchor", {}).get("kind"),
                anchor_value=tup.get("anchor", {}).get("value"),
                active_constraints=[],
                judge_model="calibration-stub",
            )
            actual = response["judgment"]
            if tup.get("expected_prompt_verdict") == "PARTIAL":
                n_partial += 1
                breakdown = response.get("sub_claim_breakdown")
                hit = (
                    actual == "UNSUPPORTED"
                    and is_true_partial_breakdown(breakdown)
                    and _breakdown_covers_expected(breakdown, tup.get("expected_sub_claims"))
                )
                if not hit:
                    partial_misses += 1
            for cls in ("SUPPORTED", "UNSUPPORTED", "AMBIGUOUS"):
                _accumulate_one_vs_rest(
                    per_class_stats[cls],
                    positive_class=cls,
                    expected_label=expected,
                    actual_label=actual,
                )
            if expected != actual:
                aggregate_FN += 1
                aggregate_FP += 1
            aggregate_n_positive += 1
            aggregate_n_negative += 1
        else:
            n_constraint += 1
            constraint_id = tup["constraint_under_test_id"]
            scope = _derive_constraint_scope(constraint_id)
            rule_text = _resolve_constraint_rule_text(tup)
            response = judge_fn(
                claim_text=tup["claim_text"],
                retrieved_excerpt=tup.get("ref_text_excerpt"),
                anchor_kind=tup.get("anchor", {}).get("kind"),
                anchor_value=tup.get("anchor", {}).get("value"),
                active_constraints=[
                    {
                        "constraint_id": constraint_id,
                        "rule": rule_text,
                        "scope": scope,
                    }
                ],
                judge_model="calibration-stub",
            )
            actual = response["judgment"]
            _accumulate_one_vs_rest(
                per_class_stats["violated_constraint"],
                positive_class="VIOLATED",
                expected_label=expected,
                actual_label=actual,
            )
            if expected == "VIOLATED":
                aggregate_n_positive += 1
                if actual != "VIOLATED":
                    aggregate_FN += 1
            else:
                aggregate_n_negative += 1
                if actual == "VIOLATED":
                    aggregate_FP += 1

    per_class_report: dict[str, dict[str, float | int]] = {}
    for cls, stats in per_class_stats.items():
        per_class_report[cls] = {
            "FNR": _zero_division_safe(stats["FN"], stats["n_positive"]),
            "FPR": _zero_division_safe(stats["FP"], stats["n_negative"]),
            "n_positive": stats["n_positive"],
            "n_negative": stats["n_negative"],
        }

    return {
        "FNR": _zero_division_safe(aggregate_FN, aggregate_n_positive),
        "FPR": _zero_division_safe(aggregate_FP, aggregate_n_negative),
        "per_class": per_class_report,
        "partial_support": {
            "miss_rate": _zero_division_safe(partial_misses, n_partial),
            "n_partial": n_partial,
        },
        "thresholds": thresholds,
        "n_total": len(gold_set),
        "n_alignment": n_alignment,
        "n_constraint": n_constraint,
    }


def _accumulate_one_vs_rest(
    stats: dict[str, int],
    *,
    positive_class: str,
    expected_label: str,
    actual_label: str,
) -> None:
    is_positive_truth = expected_label == positive_class
    is_positive_pred = actual_label == positive_class
    if is_positive_truth:
        stats["n_positive"] += 1
        if not is_positive_pred:
            stats["FN"] += 1
    else:
        stats["n_negative"] += 1
        if is_positive_pred:
            stats["FP"] += 1


__all__ = [
    "DEFAULT_FNR_THRESHOLD",
    "DEFAULT_FPR_THRESHOLD",
    "GoldSetValidationError",
    "run_calibration",
    "validate_gold_set",
]
