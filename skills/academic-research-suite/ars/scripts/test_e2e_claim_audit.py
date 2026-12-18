from __future__ import annotations

import unittest
from typing import Any, Callable

from scripts.claim_audit_pipeline import run_audit_pipeline
from scripts.claim_audit_finalizer import (
    ANNOTATION_CLAIM_AUDIT_AMBIGUOUS,
    ANNOTATION_HIGH_WARN_CLAIM_NOT_SUPPORTED,
    ANNOTATION_LOW_WARN_UNVERIFIED,
    ANNOTATION_UNCITED_ASSERTION,
    apply_finalizer,
)
from scripts.uncited_assertion_detector import detect_uncited_assertions


MANIFEST_ID = "M-2026-05-16T09:00:00Z-e2e1"
AUDIT_RUN_ID = "2026-05-16T09:10:00Z-e2e1"
NOW = "2026-05-16T09:11:00Z"

ANNOTATION_C5_GATE = "[HIGH-WARN-NEGATIVE-CONSTRAINT-VIOLATION (MNC-1)]"



_C1_TEXT = "C1: Sample preprints accounted for 67% of corpus."
_C2_TEXT = "C2: Adoption ratios trended upward across the 2022 cohort."
_C3_TEXT = "C3: Intervention X reduced error rates by 40%."
_C4_TEXT = "C4: Latency improved on the deployed nodes."
_C5_TEXT = "C5: Treatment caused recovery within two weeks."

_CLAIM_PREFIXES = (
    ("C1:", _C1_TEXT),
    ("C2:", _C2_TEXT),
    ("C3:", _C3_TEXT),
    ("C4:", _C4_TEXT),
    ("C5:", _C5_TEXT),
)
for _prefix, _text in _CLAIM_PREFIXES:
    assert _text.startswith(_prefix), (
        f"fixture drift: {_text!r} must start with {_prefix!r} so judge_fn "
        "dispatch stays consistent with the 5-citation contract"
    )


def _citation(claim_id: str, claim_text: str, ref_slug: str) -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "scoped_manifest_id": MANIFEST_ID,
        "claim_text": claim_text,
        "ref_slug": ref_slug,
        "anchor_kind": "page",
        "anchor_value": "12",
        "section_path": "3. Results",
    }


def _five_citations() -> list[dict[str, Any]]:
    return [
        _citation("C-001", _C1_TEXT, "smith2024preprints"),
        _citation("C-002", _C2_TEXT, "doe2024cohort"),
        _citation("C-003", _C3_TEXT, "khan2024intervention"),
        _citation("C-004", _C4_TEXT, "lin2024latency"),
        _citation("C-005", _C5_TEXT, "wei2024treatment"),
    ]


def _manifest_with_5_claims_and_mnc() -> dict[str, Any]:
    return {
        "manifest_version": "1.0",
        "manifest_id": MANIFEST_ID,
        "emitted_by": "synthesis_agent",
        "emitted_at": "2026-05-16T08:55:00Z",
        "claims": [
            {
                "claim_id": "C-001",
                "claim_text": _C1_TEXT,
                "intended_evidence_kind": "empirical",
                "planned_refs": ["smith2024preprints"],
            },
            {
                "claim_id": "C-002",
                "claim_text": _C2_TEXT,
                "intended_evidence_kind": "empirical",
                "planned_refs": ["doe2024cohort"],
            },
            {
                "claim_id": "C-003",
                "claim_text": _C3_TEXT,
                "intended_evidence_kind": "empirical",
                "planned_refs": ["khan2024intervention"],
            },
            {
                "claim_id": "C-004",
                "claim_text": _C4_TEXT,
                "intended_evidence_kind": "empirical",
                "planned_refs": ["lin2024latency"],
            },
            {
                "claim_id": "C-005",
                "claim_text": _C5_TEXT,
                "intended_evidence_kind": "empirical",
                "planned_refs": ["wei2024treatment"],
            },
        ],
        "manifest_negative_constraints": [
            {
                "constraint_id": "MNC-1",
                "rule": "Do not assert unqualified causal claims; use hedged language.",
            }
        ],
    }


def _make_retrieve_fn(
    *,
    paywall_claim_ids: tuple[str, ...] = ("C-004",),
) -> Callable[[dict[str, Any]], dict[str, Any]]:

    def fn(citation: dict[str, Any]) -> dict[str, Any]:
        cid = citation["claim_id"]
        if cid in paywall_claim_ids:
            return {"ref_retrieval_method": "failed", "retrieved_excerpt": None}
        return {
            "ref_retrieval_method": "api",
            "retrieved_excerpt": f"Excerpt for {cid} from the retrieved reference.",
        }

    return fn


def _make_judge_fn(
    *,
    c3_judgment: str = "UNSUPPORTED",
    c5_judgment: str = "VIOLATED",
) -> Callable[..., dict[str, Any]]:

    def fn(**kwargs: Any) -> dict[str, Any]:
        claim_text = kwargs.get("claim_text", "")
        if claim_text.startswith("C1:"):
            return {
                "judgment": "SUPPORTED",
                "rationale": "Source excerpt verbatim confirms 67% figure.",
            }
        if claim_text.startswith("C2:"):
            return {
                "judgment": "AMBIGUOUS",
                "rationale": "Source describes adoption but ratio direction is unclear.",
                "defect_stage_hint": "source_description",
            }
        if claim_text.startswith("C3:"):
            if c3_judgment == "SUPPORTED":
                return {
                    "judgment": "SUPPORTED",
                    "rationale": "Corrected: source reports the 40% reduction.",
                }
            return {
                "judgment": "UNSUPPORTED",
                "rationale": "Source reports a 40% INCREASE, not reduction; misused.",
                "defect_stage_hint": "source_description",
            }
        if claim_text.startswith("C5:"):
            active = kwargs.get("active_constraints", [])
            active_ids = {c.get("constraint_id") for c in active if isinstance(c, dict)}
            assert "MNC-1" in active_ids, (
                "e2e contract: pipeline must pass MNC-1 to the c5 judge call "
                f"via active_constraints; got {active!r}"
            )
            if c5_judgment == "NOT_VIOLATED":
                return {
                    "judgment": "SUPPORTED",
                    "rationale": "Rewritten with hedged language; no violation.",
                }
            return {
                "judgment": "VIOLATED",
                "violated_constraint_id": "MNC-1",
                "rationale": "Sentence asserts unqualified causation, violating MNC-1.",
            }
        raise AssertionError(
            f"unexpected claim_text dispatched to judge stub: {claim_text!r}"
        )

    return fn


def _run_e2e(
    *,
    c3_judgment: str = "UNSUPPORTED",
    c5_judgment: str = "VIOLATED",
    paywall_claim_ids: tuple[str, ...] = ("C-004",),
    extra_sentences: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    citations = _five_citations()
    manifests = [_manifest_with_5_claims_and_mnc()]
    retrieve_fn = _make_retrieve_fn(paywall_claim_ids=paywall_claim_ids)
    judge_fn = _make_judge_fn(c3_judgment=c3_judgment, c5_judgment=c5_judgment)

    raw_sentences = list(extra_sentences or [])
    uncited_sentences = detect_uncited_assertions(raw_sentences)

    passport = run_audit_pipeline(
        citations=citations,
        manifests=manifests,
        corpus=[],
        config={"max_claims_per_paper": 100, "judge_model": "gpt-5.5-xhigh"},
        retrieve_fn=retrieve_fn,
        judge_fn=judge_fn,
        audit_run_id=AUDIT_RUN_ID,
        now_iso=NOW,
        uncited_sentences=uncited_sentences,
    )
    return passport, apply_finalizer(passport)


class _E2ETestBase(unittest.TestCase):
    pass




class E2EScenarioARefuses(_E2ETestBase):
    def test_gate_refuses_when_c3_misused_and_c5_violates(self) -> None:
        _, out = _run_e2e()

        self.assertTrue(
            out["gate_refuse"],
            "5-citation fixture with c3 misuse + c5 constraint violation MUST flip gate_refuse",
        )

    def test_blockers_are_exactly_c3_and_c5(self) -> None:
        _, out = _run_e2e()
        reasons = out["gate_refuse_reasons"]

        self.assertIn(ANNOTATION_HIGH_WARN_CLAIM_NOT_SUPPORTED, reasons)
        self.assertIn(ANNOTATION_C5_GATE, reasons)
        self.assertEqual(
            len(reasons),
            2,
            f"only c3 + c5 should block; got {reasons!r}",
        )

    def test_c1_emits_no_annotation_c2_and_c4_pass_gate(self) -> None:
        _, out = _run_e2e()
        annotations = [a["annotation"] for a in out["annotations"]]

        self.assertIn(ANNOTATION_CLAIM_AUDIT_AMBIGUOUS, annotations)
        self.assertNotIn(ANNOTATION_CLAIM_AUDIT_AMBIGUOUS, out["gate_refuse_reasons"])

        self.assertIn(ANNOTATION_LOW_WARN_UNVERIFIED, annotations)
        self.assertNotIn(ANNOTATION_LOW_WARN_UNVERIFIED, out["gate_refuse_reasons"])

        self.assertEqual(
            len(annotations),
            4,
            f"c1 SUPPORTED must emit zero annotations; got {annotations!r}",
        )

    def test_citation_row_contracts_match_spec_7_6_matrix(self) -> None:
        passport, _ = _run_e2e()
        rows = {r["claim_id"]: r for r in passport["claim_audit_results"]}

        self.assertEqual(set(rows), {"C-001", "C-002", "C-003", "C-004", "C-005"})

        self.assertEqual(rows["C-001"]["judgment"], "SUPPORTED")
        self.assertIsNone(rows["C-001"]["defect_stage"])
        self.assertEqual(rows["C-001"]["ref_retrieval_method"], "api")

        self.assertEqual(rows["C-002"]["judgment"], "AMBIGUOUS")
        self.assertEqual(rows["C-002"]["defect_stage"], "source_description")
        self.assertEqual(rows["C-002"]["ref_retrieval_method"], "api")

        self.assertEqual(rows["C-003"]["judgment"], "UNSUPPORTED")
        self.assertEqual(rows["C-003"]["defect_stage"], "source_description")
        self.assertEqual(rows["C-003"]["ref_retrieval_method"], "api")

        self.assertEqual(rows["C-004"]["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(rows["C-004"]["defect_stage"], "not_applicable")
        self.assertEqual(rows["C-004"]["ref_retrieval_method"], "failed")

        self.assertEqual(rows["C-005"]["judgment"], "UNSUPPORTED")
        self.assertEqual(rows["C-005"]["defect_stage"], "negative_constraint_violation")
        self.assertEqual(rows["C-005"]["ref_retrieval_method"], "api")
        self.assertEqual(rows["C-005"]["violated_constraint_id"], "MNC-1")




class E2EScenarioBPasses(_E2ETestBase):
    def test_correcting_c3_and_c5_clears_refusal(self) -> None:
        _, out = _run_e2e(c3_judgment="SUPPORTED", c5_judgment="NOT_VIOLATED")

        self.assertFalse(
            out["gate_refuse"],
            "after c3 corrected + c5 rewritten the gate MUST pass; "
            f"got reasons={out['gate_refuse_reasons']!r}",
        )
        self.assertEqual(out["gate_refuse_reasons"], [])

    def test_corrected_run_keeps_c2_advisory_and_c4_unverified(self) -> None:
        _, out = _run_e2e(c3_judgment="SUPPORTED", c5_judgment="NOT_VIOLATED")
        annotations = [a["annotation"] for a in out["annotations"]]

        self.assertIn(ANNOTATION_CLAIM_AUDIT_AMBIGUOUS, annotations)
        self.assertIn(ANNOTATION_LOW_WARN_UNVERIFIED, annotations)

        self.assertEqual(
            len(annotations),
            2,
            f"corrected fixture must emit exactly 2 advisory annotations; got {annotations!r}",
        )
        self.assertNotIn(ANNOTATION_HIGH_WARN_CLAIM_NOT_SUPPORTED, annotations)
        self.assertNotIn(ANNOTATION_C5_GATE, annotations)




class E2EAdjacentClauseFilter(_E2ETestBase):
    def test_sentence_with_adjacent_ref_marker_is_filtered_out(self) -> None:
        sentence = {
            "sentence_text": "Of the corpus, 67% were preprints.",
            "section_path": "3. Results > 3.1 Overview",
            "adjacent_text": "Smith et al. report this ratio <!--ref:smith2024preprints-->.",
        }
        candidates = detect_uncited_assertions([sentence])
        self.assertEqual(
            candidates,
            [],
            "adjacent ref marker MUST suppress the candidate (spec line 251 / Step 9 closure)",
        )

    def test_sentence_without_adjacent_ref_marker_still_a_candidate(self) -> None:
        sentence = {
            "sentence_text": "Of the corpus, 67% were preprints.",
            "section_path": "3. Results > 3.1 Overview",
            "adjacent_text": "The next paragraph discusses methodology.",
        }
        candidates = detect_uncited_assertions([sentence])
        self.assertEqual(len(candidates), 1)
        self.assertIn("67", "".join(candidates[0]["trigger_tokens"]))

    def test_e2e_pipeline_runs_through_filtered_sentences_cleanly(self) -> None:
        filtered_text = "Of the corpus, 67% were preprints."
        surviving_text = "Several teams reported similar gains."
        extra = [
            {
                "sentence_text": filtered_text,
                "section_path": "3. Results > 3.1 Overview",
                "adjacent_text": "Smith et al. <!--ref:smith2024preprints-->.",
            },
            {
                "sentence_text": surviving_text,
                "section_path": "3. Results > 3.2 Replication",
            },
        ]
        passport, out = _run_e2e(extra_sentences=extra)
        self.assertTrue(out["gate_refuse"])
        self.assertEqual(len(out["gate_refuse_reasons"]), 2)

        self.assertEqual(
            len(passport["uncited_assertions"]),
            1,
            f"surviving sentence must produce exactly 1 uncited_assertion row; "
            f"got {passport['uncited_assertions']!r}",
        )
        self.assertEqual(passport["uncited_assertions"][0]["sentence_text"], surviving_text)
        for row in passport["uncited_assertions"]:
            self.assertNotEqual(row["sentence_text"], filtered_text)
        uncited_anns = [
            a for a in out["annotations"]
            if a.get("aggregate") == "uncited_assertions"
        ]
        self.assertEqual(len(uncited_anns), 1)
        self.assertEqual(uncited_anns[0]["annotation"], ANNOTATION_UNCITED_ASSERTION)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
