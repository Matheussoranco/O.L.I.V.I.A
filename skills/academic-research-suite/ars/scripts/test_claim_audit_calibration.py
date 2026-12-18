from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any, Callable

from scripts.claim_audit_calibration import (
    GoldSetValidationError,
    run_calibration,
    validate_gold_set,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
GOLD_SET_PATH = REPO_ROOT / "scripts" / "fixtures" / "claim_audit_calibration" / "gold_set.json"


def _load_gold_set() -> list[dict[str, Any]]:
    with GOLD_SET_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def _tuple_lookup_key(tup: dict[str, Any]) -> tuple[str, str, str | None]:
    return (
        tup["tuple_kind"],
        tup["claim_text"],
        tup.get("constraint_under_test_id"),
    )


def _perfect_judge() -> Callable[..., dict[str, Any]]:
    tuples_by_key: dict[tuple[str, str, str | None], dict[str, Any]] = {
        _tuple_lookup_key(t): t for t in _load_gold_set()
    }

    def fn(**kwargs: Any) -> dict[str, Any]:
        claim_text = kwargs.get("claim_text", "")
        active = kwargs.get("active_constraints") or []
        constraint_id = active[0]["constraint_id"] if active else None
        kind = "constraint" if active else "alignment"
        tup = tuples_by_key.get((kind, claim_text, constraint_id))
        if tup is None:
            raise AssertionError(
                f"perfect_judge: no gold tuple for kind={kind!r} "
                f"claim_text={claim_text!r} constraint_id={constraint_id!r}"
            )
        expected = tup["expected_judgment"]
        if kind == "alignment":
            resp: dict[str, Any] = {"judgment": expected, "rationale": "perfect-judge stub"}
            if tup.get("expected_prompt_verdict") == "PARTIAL":
                resp["sub_claim_breakdown"] = [
                    {
                        "sub_claim_text": " ".join(esc.get("key_tokens", [])) or "sub-claim",
                        "sub_verdict": esc.get("sub_verdict", "UNSUPPORTED"),
                    }
                    for esc in tup.get("expected_sub_claims", [])
                ]
            return resp
        if expected == "VIOLATED":
            return {
                "judgment": "VIOLATED",
                "violated_constraint_id": tup["constraint_under_test_id"],
                "rationale": "perfect-judge stub",
            }
        return {
            "judgment": "NOT_VIOLATED",
            "rationale": "perfect-judge stub",
        }

    return fn


_BAD_JUDGE_FLIP_ALIGNMENT: dict[str, str] = {
    "SUPPORTED": "UNSUPPORTED",
    "UNSUPPORTED": "SUPPORTED",
    "AMBIGUOUS": "UNSUPPORTED",
    "RETRIEVAL_FAILED": "SUPPORTED",
}


def _bad_judge() -> Callable[..., dict[str, Any]]:
    tuples_by_key: dict[tuple[str, str, str | None], dict[str, Any]] = {
        _tuple_lookup_key(t): t for t in _load_gold_set()
    }

    def fn(**kwargs: Any) -> dict[str, Any]:
        claim_text = kwargs.get("claim_text", "")
        active = kwargs.get("active_constraints") or []
        constraint_id = active[0]["constraint_id"] if active else None
        kind = "constraint" if active else "alignment"
        tup = tuples_by_key.get((kind, claim_text, constraint_id))
        if tup is None:
            raise AssertionError(
                f"bad_judge: no gold tuple for kind={kind!r} "
                f"claim_text={claim_text!r} constraint_id={constraint_id!r}"
            )
        if kind == "alignment":
            return {
                "judgment": _BAD_JUDGE_FLIP_ALIGNMENT[tup["expected_judgment"]],
                "rationale": "bad-judge stub (flipped)",
            }
        if tup["expected_judgment"] == "VIOLATED":
            return {"judgment": "NOT_VIOLATED", "rationale": "bad-judge flip"}
        return {
            "judgment": "VIOLATED",
            "violated_constraint_id": constraint_id,
            "rationale": "bad-judge flip",
        }

    return fn




class TC3GoldSetShape(unittest.TestCase):

    def setUp(self) -> None:
        self.gold_set = _load_gold_set()

    def test_a_every_tuple_has_valid_tuple_kind(self) -> None:
        for idx, tup in enumerate(self.gold_set):
            self.assertIn(
                tup.get("tuple_kind"),
                {"alignment", "constraint"},
                f"tuple {idx} has invalid tuple_kind {tup.get('tuple_kind')!r}",
            )

    def test_b_alignment_tuples_shape_pinned(self) -> None:
        alignment_set = {"SUPPORTED", "UNSUPPORTED", "AMBIGUOUS", "RETRIEVAL_FAILED"}
        constraint_fields = (
            "constraint_under_test_id",
            "constraint_under_test_rule_text",
            "manifest_fixture_path",
        )
        for idx, tup in enumerate(self.gold_set):
            if tup.get("tuple_kind") != "alignment":
                continue
            self.assertIn(
                tup.get("expected_judgment"),
                alignment_set,
                f"alignment tuple {idx} carries invalid expected_judgment "
                f"{tup.get('expected_judgment')!r}",
            )
            for field in constraint_fields:
                self.assertNotIn(
                    field,
                    tup,
                    f"alignment tuple {idx} must not carry constraint field {field!r}",
                )

    def test_c_constraint_tuples_have_required_fields(self) -> None:
        for idx, tup in enumerate(self.gold_set):
            if tup.get("tuple_kind") != "constraint":
                continue
            self.assertIn(
                tup.get("expected_judgment"),
                {"VIOLATED", "NOT_VIOLATED"},
                f"constraint tuple {idx} carries invalid expected_judgment "
                f"{tup.get('expected_judgment')!r}",
            )
            self.assertIn(
                "constraint_under_test_id",
                tup,
                f"constraint tuple {idx} missing constraint_under_test_id",
            )
            has_rule_text = bool(tup.get("constraint_under_test_rule_text"))
            has_manifest_path = bool(tup.get("manifest_fixture_path"))
            self.assertTrue(
                has_rule_text or has_manifest_path,
                f"constraint tuple {idx} missing both "
                f"constraint_under_test_rule_text and manifest_fixture_path",
            )

    def test_d_at_least_three_not_violated_constraint_tuples(self) -> None:
        not_violated = [
            t for t in self.gold_set
            if t.get("tuple_kind") == "constraint"
            and t.get("expected_judgment") == "NOT_VIOLATED"
        ]
        self.assertGreaterEqual(
            len(not_violated),
            3,
            f"gold set must include ≥3 NOT_VIOLATED constraint tuples; "
            f"got {len(not_violated)}",
        )

    def test_validate_gold_set_rejects_invalid_tuple_kind(self) -> None:
        broken = [
            {
                "tuple_kind": "comparison",
                "claim_text": "broken",
                "expected_judgment": "SUPPORTED",
            }
        ]
        with self.assertRaises(GoldSetValidationError) as ctx:
            validate_gold_set(broken)
        msg = str(ctx.exception)
        self.assertIn("rule (a)", msg, f"diagnostic must name rule (a); got {msg!r}")
        self.assertIn("tuple 0", msg, f"diagnostic must name offending index; got {msg!r}")

    def test_validate_gold_set_rejects_alignment_with_constraint_field(self) -> None:
        broken = [
            {
                "tuple_kind": "alignment",
                "claim_text": "broken",
                "expected_judgment": "SUPPORTED",
                "constraint_under_test_id": "MNC-1",
            }
        ]
        with self.assertRaises(GoldSetValidationError) as ctx:
            validate_gold_set(broken)
        msg = str(ctx.exception)
        self.assertIn("rule (b)", msg, f"diagnostic must name rule (b); got {msg!r}")
        self.assertIn("alignment", msg.lower())

    def test_validate_gold_set_rejects_constraint_without_rule_text(self) -> None:
        broken = [
            {
                "tuple_kind": "constraint",
                "claim_text": "broken",
                "expected_judgment": "VIOLATED",
                "constraint_under_test_id": "MNC-1",
            }
        ]
        with self.assertRaises(GoldSetValidationError) as ctx:
            validate_gold_set(broken)
        msg = str(ctx.exception)
        self.assertIn("rule (c)", msg, f"diagnostic must name rule (c); got {msg!r}")
        msg_lower = msg.lower()
        self.assertTrue("rule_text" in msg_lower or "manifest_fixture_path" in msg_lower)

    def test_validate_gold_set_rejects_under_three_not_violated(self) -> None:
        broken: list[dict[str, Any]] = [
            {
                "tuple_kind": "constraint",
                "claim_text": f"v{i}",
                "expected_judgment": "VIOLATED",
                "constraint_under_test_id": "MNC-1",
                "constraint_under_test_rule_text": "no causal language",
            }
            for i in range(5)
        ] + [
            {
                "tuple_kind": "constraint",
                "claim_text": "nv1",
                "expected_judgment": "NOT_VIOLATED",
                "constraint_under_test_id": "MNC-1",
                "constraint_under_test_rule_text": "no causal language",
            }
        ]
        with self.assertRaises(GoldSetValidationError) as ctx:
            validate_gold_set(broken)
        msg = str(ctx.exception)
        self.assertIn("rule (d)", msg, f"diagnostic must name rule (d); got {msg!r}")
        self.assertIn("NOT_VIOLATED", msg)

    def test_validate_gold_set_accepts_canonical_gold_set(self) -> None:
        self.assertIsNone(validate_gold_set(self.gold_set))

    def test_validate_gold_set_rejects_partial_without_expected_sub_claims(self) -> None:
        for missing in ({}, {"expected_sub_claims": []}, {"expected_sub_claims": None}):
            with self.subTest(missing=missing):
                broken = [
                    {
                        "tuple_kind": "alignment",
                        "claim_text": "compound claim with two parts",
                        "ref_text_excerpt": "excerpt",
                        "anchor": {"kind": "page", "value": "1"},
                        "expected_judgment": "UNSUPPORTED",
                        "expected_prompt_verdict": "PARTIAL",
                        **missing,
                    }
                ]
                with self.assertRaises(GoldSetValidationError) as ctx:
                    validate_gold_set(broken)
                msg = str(ctx.exception)
                self.assertIn("rule (e)", msg, f"diagnostic must name rule (e); got {msg!r}")
                self.assertIn("expected_sub_claims", msg)

    def test_validate_gold_set_accepts_partial_with_expected_sub_claims(self) -> None:
        ok = [
            {
                "tuple_kind": "alignment",
                "claim_text": "compound claim with two parts",
                "ref_text_excerpt": "excerpt",
                "anchor": {"kind": "page", "value": "1"},
                "expected_judgment": "UNSUPPORTED",
                "expected_prompt_verdict": "PARTIAL",
                "expected_sub_claims": [
                    {"key_tokens": ["first"], "sub_verdict": "SUPPORTED"},
                    {"key_tokens": ["second"], "sub_verdict": "UNSUPPORTED"},
                ],
            },
            *[
                {
                    "tuple_kind": "constraint",
                    "claim_text": f"nv-filler-{i}",
                    "expected_judgment": "NOT_VIOLATED",
                    "constraint_under_test_id": "MNC-1",
                    "constraint_under_test_rule_text": "filler rule",
                }
                for i in range(3)
            ],
        ]
        self.assertIsNone(validate_gold_set(ok))

    def test_run_calibration_rejects_manifest_only_constraint_tuple(self) -> None:
        def _never_called_judge(**kwargs: Any) -> dict[str, Any]:
            raise AssertionError("judge MUST NOT be called when manifest_only tuple raises")

        manifest_only = [
            {
                "tuple_kind": "constraint",
                "claim_text": "manifest-only constraint",
                "ref_text_excerpt": None,
                "anchor": {"kind": "page", "value": "1"},
                "expected_judgment": "VIOLATED",
                "constraint_under_test_id": "MNC-3",
                "manifest_fixture_path": "scripts/fixtures/claim_audit_calibration/nonexistent.json",
            },
            *[
                {
                    "tuple_kind": "constraint",
                    "claim_text": f"nv-filler-{i}",
                    "ref_text_excerpt": None,
                    "anchor": {"kind": "page", "value": "1"},
                    "expected_judgment": "NOT_VIOLATED",
                    "constraint_under_test_id": "MNC-3",
                    "constraint_under_test_rule_text": "filler rule",
                }
                for i in range(3)
            ],
        ]
        self.assertIsNone(validate_gold_set(manifest_only))
        with self.assertRaises(NotImplementedError) as ctx:
            run_calibration(manifest_only, judge_fn=_never_called_judge)
        msg = str(ctx.exception)
        self.assertIn("manifest_fixture_path", msg)
        self.assertIn("post-v3.8", msg.lower())




class TC2PerClassReport(unittest.TestCase):

    def setUp(self) -> None:
        self.gold_set = _load_gold_set()
        self.report = run_calibration(self.gold_set, judge_fn=_perfect_judge())

    def test_report_has_per_class_block(self) -> None:
        self.assertIn("per_class", self.report)
        per_class = self.report["per_class"]
        self.assertIsInstance(per_class, dict)

    def test_per_class_includes_four_judgment_classes(self) -> None:
        per_class = self.report["per_class"]
        for cls in ("SUPPORTED", "UNSUPPORTED", "AMBIGUOUS", "violated_constraint"):
            self.assertIn(cls, per_class, f"per_class missing class {cls!r}")

    def test_each_class_exposes_fnr_and_fpr(self) -> None:
        per_class = self.report["per_class"]
        for cls, payload in per_class.items():
            self.assertIn("FNR", payload, f"class {cls!r} missing FNR")
            self.assertIn("FPR", payload, f"class {cls!r} missing FPR")

    def test_each_class_exposes_denominators(self) -> None:
        per_class = self.report["per_class"]
        for cls, payload in per_class.items():
            self.assertIn("n_positive", payload, f"class {cls!r} missing n_positive")
            self.assertIn("n_negative", payload, f"class {cls!r} missing n_negative")

    def test_canonical_denominators_match_gold_set(self) -> None:
        per_class = self.report["per_class"]
        self.assertEqual(per_class["SUPPORTED"]["n_positive"], 5)
        self.assertEqual(per_class["SUPPORTED"]["n_negative"], 12)
        self.assertEqual(per_class["UNSUPPORTED"]["n_positive"], 8)
        self.assertEqual(per_class["UNSUPPORTED"]["n_negative"], 9)
        self.assertEqual(per_class["AMBIGUOUS"]["n_positive"], 3)
        self.assertEqual(per_class["AMBIGUOUS"]["n_negative"], 14)
        self.assertEqual(per_class["violated_constraint"]["n_positive"], 5)
        self.assertEqual(per_class["violated_constraint"]["n_negative"], 3)




class TC1ThresholdEnforcement(unittest.TestCase):

    def setUp(self) -> None:
        self.gold_set = _load_gold_set()
        self.report = run_calibration(self.gold_set, judge_fn=_perfect_judge())

    def test_fnr_below_threshold(self) -> None:
        self.assertLess(
            self.report["FNR"],
            0.15,
            f"FNR threshold violation: {self.report['FNR']!r} ≥ 0.15",
        )

    def test_fpr_below_threshold(self) -> None:
        self.assertLess(
            self.report["FPR"],
            0.10,
            f"FPR threshold violation: {self.report['FPR']!r} ≥ 0.10",
        )

    def test_report_records_thresholds_used(self) -> None:
        self.assertEqual(self.report["thresholds"]["FNR"], 0.15)
        self.assertEqual(self.report["thresholds"]["FPR"], 0.10)


class TC1ThresholdEnforcementBadJudge(unittest.TestCase):

    def setUp(self) -> None:
        self.gold_set = _load_gold_set()
        self.report = run_calibration(self.gold_set, judge_fn=_bad_judge())

    def test_bad_judge_drives_fnr_over_threshold(self) -> None:
        self.assertGreaterEqual(
            self.report["FNR"],
            0.15,
            f"bad_judge should drive FNR over threshold; got {self.report['FNR']!r}",
        )

    def test_bad_judge_drives_fpr_over_threshold(self) -> None:
        self.assertGreaterEqual(
            self.report["FPR"],
            0.10,
            f"bad_judge should drive FPR over threshold; got {self.report['FPR']!r}",
        )

    def test_bad_judge_per_class_fnr_non_zero(self) -> None:
        per_class = self.report["per_class"]
        for cls in ("SUPPORTED", "UNSUPPORTED", "violated_constraint"):
            self.assertGreater(
                per_class[cls]["FNR"],
                0.0,
                f"bad-judge flip should drive non-zero FNR on {cls!r}; "
                f"got {per_class[cls]!r}",
            )




def _bare_unsupported_judge() -> Callable[..., dict[str, Any]]:
    tuples_by_key: dict[tuple[str, str, str | None], dict[str, Any]] = {
        _tuple_lookup_key(t): t for t in _load_gold_set()
    }

    def fn(**kwargs: Any) -> dict[str, Any]:
        claim_text = kwargs.get("claim_text", "")
        active = kwargs.get("active_constraints") or []
        constraint_id = active[0]["constraint_id"] if active else None
        kind = "constraint" if active else "alignment"
        tup = tuples_by_key.get((kind, claim_text, constraint_id))
        if tup is None:
            raise AssertionError(
                f"bare_unsupported_judge: no gold tuple for kind={kind!r} "
                f"claim_text={claim_text!r} constraint_id={constraint_id!r}"
            )
        if kind == "constraint":
            if tup["expected_judgment"] == "VIOLATED":
                return {"judgment": "VIOLATED", "violated_constraint_id": constraint_id}
            return {"judgment": "NOT_VIOLATED"}
        return {"judgment": tup["expected_judgment"], "rationale": "bare-unsupported stub"}

    return fn


def _dummy_breakdown_judge() -> Callable[..., dict[str, Any]]:
    tuples_by_key: dict[tuple[str, str, str | None], dict[str, Any]] = {
        _tuple_lookup_key(t): t for t in _load_gold_set()
    }

    def fn(**kwargs: Any) -> dict[str, Any]:
        claim_text = kwargs.get("claim_text", "")
        active = kwargs.get("active_constraints") or []
        constraint_id = active[0]["constraint_id"] if active else None
        kind = "constraint" if active else "alignment"
        tup = tuples_by_key.get((kind, claim_text, constraint_id))
        if tup is None:
            raise AssertionError(f"dummy_breakdown_judge: no gold tuple for {claim_text!r}")
        if kind == "constraint":
            if tup["expected_judgment"] == "VIOLATED":
                return {"judgment": "VIOLATED", "violated_constraint_id": constraint_id}
            return {"judgment": "NOT_VIOLATED"}
        resp: dict[str, Any] = {"judgment": tup["expected_judgment"], "rationale": "dummy"}
        if tup.get("expected_prompt_verdict") == "PARTIAL":
            resp["sub_claim_breakdown"] = [
                {"sub_claim_text": "first sub-claim", "sub_verdict": "SUPPORTED"},
                {"sub_claim_text": "second sub-claim", "sub_verdict": "UNSUPPORTED"},
            ]
        return resp

    return fn


def _full_claim_text_judge() -> Callable[..., dict[str, Any]]:
    tuples_by_key: dict[tuple[str, str, str | None], dict[str, Any]] = {
        _tuple_lookup_key(t): t for t in _load_gold_set()
    }

    def fn(**kwargs: Any) -> dict[str, Any]:
        claim_text = kwargs.get("claim_text", "")
        active = kwargs.get("active_constraints") or []
        constraint_id = active[0]["constraint_id"] if active else None
        kind = "constraint" if active else "alignment"
        tup = tuples_by_key.get((kind, claim_text, constraint_id))
        if tup is None:
            raise AssertionError(f"full_claim_text_judge: no gold tuple for {claim_text!r}")
        if kind == "constraint":
            if tup["expected_judgment"] == "VIOLATED":
                return {"judgment": "VIOLATED", "violated_constraint_id": constraint_id}
            return {"judgment": "NOT_VIOLATED"}
        resp: dict[str, Any] = {"judgment": tup["expected_judgment"], "rationale": "full-text"}
        if tup.get("expected_prompt_verdict") == "PARTIAL":
            resp["sub_claim_breakdown"] = [
                {"sub_claim_text": claim_text, "sub_verdict": "SUPPORTED"},
                {"sub_claim_text": claim_text, "sub_verdict": "UNSUPPORTED"},
            ]
        return resp

    return fn


class PartialSupportSubsetMetric(unittest.TestCase):

    def setUp(self) -> None:
        self.gold_set = _load_gold_set()
        self.partial_tuples = [
            t for t in self.gold_set if t.get("expected_prompt_verdict") == "PARTIAL"
        ]

    def test_gold_set_has_at_least_five_partial_fixtures(self) -> None:
        self.assertGreaterEqual(
            len(self.partial_tuples),
            5,
            f"gold set must carry >=5 partial fixtures; got {len(self.partial_tuples)}",
        )

    def test_report_has_partial_support_block(self) -> None:
        report = run_calibration(self.gold_set, judge_fn=_perfect_judge())
        self.assertIn("partial_support", report)
        self.assertIn("miss_rate", report["partial_support"])
        self.assertEqual(report["partial_support"]["n_partial"], len(self.partial_tuples))

    def test_perfect_judge_passes_partial_subset(self) -> None:
        report = run_calibration(self.gold_set, judge_fn=_perfect_judge())
        self.assertEqual(
            report["partial_support"]["miss_rate"],
            0.0,
            f"perfect judge should miss no partial fixtures; got {report['partial_support']!r}",
        )

    def test_bare_unsupported_judge_misses_partial_subset(self) -> None:
        report = run_calibration(self.gold_set, judge_fn=_bare_unsupported_judge())
        self.assertLess(
            report["FNR"],
            0.15,
            f"bare-unsupported judge should still pass the aggregate FNR gate; "
            f"got {report['FNR']!r} (if this fails the subset metric is redundant "
            f"with the aggregate and proves nothing)",
        )
        self.assertEqual(
            report["partial_support"]["miss_rate"],
            1.0,
            f"bare-unsupported judge must miss EVERY partial fixture; "
            f"got {report['partial_support']!r}",
        )

    def test_partial_fixtures_declare_expected_sub_claims(self) -> None:
        for tup in self.partial_tuples:
            esc = tup.get("expected_sub_claims")
            self.assertIsInstance(
                esc, list, f"partial fixture {tup['claim_text']!r} missing expected_sub_claims"
            )
            self.assertGreaterEqual(len(esc), 2, "expected_sub_claims must have >=2 entries")
            for entry in esc:
                self.assertIn("key_tokens", entry)
                self.assertIn("sub_verdict", entry)

    def test_full_claim_text_judge_misses_partial_subset(self) -> None:
        report = run_calibration(self.gold_set, judge_fn=_full_claim_text_judge())
        self.assertLess(report["FNR"], 0.15)
        self.assertEqual(
            report["partial_support"]["miss_rate"],
            1.0,
            f"full-claim-text (non-atomic) judge must miss every partial fixture; "
            f"got {report['partial_support']!r}",
        )

    def test_dummy_breakdown_judge_misses_partial_subset(self) -> None:
        report = run_calibration(self.gold_set, judge_fn=_dummy_breakdown_judge())
        self.assertLess(
            report["FNR"], 0.15, f"dummy-breakdown judge should pass aggregate; got {report['FNR']!r}"
        )
        self.assertEqual(
            report["partial_support"]["miss_rate"],
            1.0,
            f"dummy-breakdown judge must miss every partial fixture on content-match; "
            f"got {report['partial_support']!r}",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
