from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any, Callable
from unittest import mock

from tests.test_helpers import build_schema_validator, load_json_schema

try:
    from scripts.claim_audit_pipeline import run_audit_pipeline  # noqa: F401
    _MODULE_IMPORT_ERR: Exception | None = None
except Exception as exc:  # pragma: no cover — import-time error pathway is exercised in RED state
    _MODULE_IMPORT_ERR = exc

    def run_audit_pipeline(*args: Any, **kwargs: Any) -> Any:
        raise _MODULE_IMPORT_ERR  # type: ignore[misc]


_CAR_SCHEMA = load_json_schema(
    Path(__file__).resolve().parent.parent / "shared/contracts/passport/claim_audit_result.schema.json"
)
_CAR_VALIDATOR = build_schema_validator(_CAR_SCHEMA)

_CV_SCHEMA = load_json_schema(
    Path(__file__).resolve().parent.parent / "shared/contracts/passport/constraint_violation.schema.json"
)
_CV_VALIDATOR = build_schema_validator(_CV_SCHEMA)


MANIFEST_ID = "M-2026-05-15T10:00:00Z-a1b2"
MANIFEST_ID_OTHER = "M-2026-05-15T10:05:00Z-c3d4"
AUDIT_RUN_ID = "2026-05-15T10:10:00Z-9f8e"
NOW = "2026-05-15T10:11:00Z"


def _manifest(
    *,
    claims: list[dict[str, Any]] | None = None,
    mncs: list[dict[str, str]] | None = None,
    manifest_id: str = MANIFEST_ID,
) -> dict[str, Any]:
    return {
        "manifest_version": "1.0",
        "manifest_id": manifest_id,
        "emitted_by": "synthesis_agent",
        "emitted_at": "2026-05-15T09:55:00Z",
        "claims": claims
        if claims is not None
        else [
            {
                "claim_id": "C-001",
                "claim_text": "Sample preprints accounted for 67% of corpus.",
                "intended_evidence_kind": "empirical",
                "planned_refs": ["smith2024preprints"],
            }
        ],
        "manifest_negative_constraints": mncs or [],
    }


def _citation(
    *,
    claim_id: str = "C-001",
    claim_text: str = "Sample preprints accounted for 67% of corpus.",
    ref_slug: str = "smith2024preprints",
    anchor_kind: str = "page",
    anchor_value: str = "12",
    section_path: str = "3. Results > 3.1 Overview",
    scoped_manifest_id: str = MANIFEST_ID,
) -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "scoped_manifest_id": scoped_manifest_id,
        "claim_text": claim_text,
        "ref_slug": ref_slug,
        "anchor_kind": anchor_kind,
        "anchor_value": anchor_value,
        "section_path": section_path,
    }


def _config(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "max_claims_per_paper": 100,
        "judge_model": "gpt-5.5-xhigh",
        "gold_set_path": None,
        "cache_dir": None,
    }
    base.update(overrides)
    return base


def _retrieval_ok(
    *,
    excerpt: str = "The cited page reports the 67% figure verbatim.",
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def fn(citation: dict[str, Any]) -> dict[str, Any]:
        return {
            "ref_retrieval_method": "api",
            "retrieved_excerpt": excerpt,
        }

    return fn


def _judge_supported() -> Callable[..., dict[str, Any]]:
    def fn(**kwargs: Any) -> dict[str, Any]:
        return {
            "judgment": "SUPPORTED",
            "rationale": "Cited page contains the 67% figure verbatim.",
        }

    return fn


def _judge_unsupported(*, defect_stage: str = "source_description") -> Callable[..., dict[str, Any]]:
    def fn(**kwargs: Any) -> dict[str, Any]:
        return {
            "judgment": "UNSUPPORTED",
            "rationale": f"Source describes a different population than the claim asserts.",
            "defect_stage_hint": defect_stage,
        }

    return fn


def _judge_violated(*, violated_constraint_id: str) -> Callable[..., dict[str, Any]]:
    def fn(**kwargs: Any) -> dict[str, Any]:
        return {
            "judgment": "VIOLATED",
            "violated_constraint_id": violated_constraint_id,
            "rationale": "Constraint forbids unqualified causal language.",
        }

    return fn


def _judge_partial(
    *, breakdown: list[dict[str, Any]] | None = None
) -> Callable[..., dict[str, Any]]:
    def fn(**kwargs: Any) -> dict[str, Any]:
        return {
            "judgment": "PARTIAL",
            "rationale": "Reference supports the first sub-claim but not the second.",
            "sub_claim_breakdown": breakdown
            if breakdown is not None
            else [
                {"sub_claim_text": "preprints are 67%", "sub_verdict": "SUPPORTED", "evidence_pointer": "p.12"},
                {"sub_claim_text": "trend held across venues", "sub_verdict": "UNSUPPORTED", "evidence_pointer": None},
            ],
        }

    return fn


def _judge_partial_malformed(
    *, breakdown: Any
) -> Callable[..., dict[str, Any]]:
    def fn(**kwargs: Any) -> dict[str, Any]:
        return {"judgment": "PARTIAL", "rationale": "partial but malformed", "sub_claim_breakdown": breakdown}

    return fn


class _PipelineTestBase(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        if _MODULE_IMPORT_ERR is not None:
            raise unittest.SkipTest(
                f"scripts.claim_audit_pipeline not importable yet: {_MODULE_IMPORT_ERR!r} "
                "(expected during RED phase — implementation lands in spec §13 step 5)"
            )

    def run_pipeline(self, **kwargs: Any) -> dict[str, list[dict[str, Any]]]:
        defaults: dict[str, Any] = {
            "manifests": [_manifest()],
            "corpus": [],
            "config": _config(),
            "audit_run_id": AUDIT_RUN_ID,
            "now_iso": NOW,
            "retrieve_fn": _retrieval_ok(),
            "judge_fn": _judge_supported(),
        }
        defaults.update(kwargs)
        return run_audit_pipeline(**defaults)

    def _validate_passport(
        self, out: dict[str, Any], manifests: list[dict[str, Any]] | None = None
    ) -> list[Any]:
        from scripts.check_claim_audit_consistency import validate_passport

        body = {
            "claim_intent_manifests": manifests if manifests is not None else [_manifest()],
            "claim_audit_results": out["claim_audit_results"],
            "uncited_assertions": out.get("uncited_assertions", []),
            "claim_drifts": out.get("claim_drifts", []),
            "constraint_violations": out.get("constraint_violations", []),
            "audit_sampling_summaries": out.get("audit_sampling_summaries", []),
            "uncited_audit_failures": out.get("uncited_audit_failures", []),
        }
        return validate_passport(body)




class TP1AnchorNoneShortCircuit(_PipelineTestBase):

    def test_anchor_none_skips_judge(self) -> None:
        invocations: list[Any] = []

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            invocations.append(kwargs)
            return {"judgment": "SUPPORTED", "rationale": "should not be called"}

        out = self.run_pipeline(
            citations=[_citation(anchor_kind="none", anchor_value="")],
            judge_fn=judge_fn,
        )
        self.assertEqual(invocations, [], "judge MUST NOT be invoked for anchor=none rows")
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1)
        e = results[0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertEqual(e["defect_stage"], "not_applicable")
        self.assertEqual(e["ref_retrieval_method"], "not_attempted")
        self.assertTrue(
            e["rationale"].startswith("v3.7.3 R-L3-1-A violation"),
            f"rationale must start with INV-6 firm-rule prefix; got {e['rationale']!r}",
        )

    def test_anchor_none_pins_empty_sentinel_anchor_value(self) -> None:
        out = self.run_pipeline(
            citations=[_citation(anchor_kind="none", anchor_value="123")],
            judge_fn=lambda **_kw: {"judgment": "SUPPORTED", "rationale": "n/a"},
        )
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["anchor_value"],
            "",
            "anchor_kind=none rows must carry the empty sentinel anchor_value per INV-6",
        )




class TP2P3CacheBehavior(_PipelineTestBase):

    def test_p2_cache_hit_skips_judge(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            invocations.append(kwargs)
            return {"judgment": "SUPPORTED", "rationale": "judge ran"}

        self.run_pipeline(
            citations=[_citation()],
            judge_fn=judge_fn,
            cache=cache,
        )
        self.assertEqual(len(invocations), 1, "first run must invoke judge")

        self.run_pipeline(
            citations=[_citation()],
            judge_fn=judge_fn,
            cache=cache,
        )
        self.assertEqual(len(invocations), 1, "second run with identical inputs must NOT re-invoke judge")

    def test_p3_cache_miss_after_manual_pdf_uploaded(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            invocations.append(kwargs)
            return {"judgment": "SUPPORTED", "rationale": "judge ran"}

        self.run_pipeline(
            citations=[_citation()],
            judge_fn=judge_fn,
            retrieve_fn=_retrieval_ok(excerpt="api-served excerpt"),
            cache=cache,
        )

        def manual_pdf_retrieval(citation: dict[str, Any]) -> dict[str, Any]:
            return {
                "ref_retrieval_method": "manual_pdf",
                "retrieved_excerpt": "different excerpt from manual PDF upload",
            }

        self.run_pipeline(
            citations=[_citation()],
            judge_fn=judge_fn,
            retrieve_fn=manual_pdf_retrieval,
            cache=cache,
        )
        self.assertEqual(
            len(invocations),
            2,
            "manual PDF excerpt with different hash MUST force a fresh judge invocation",
        )




class TP361PromptVersionCacheKey(_PipelineTestBase):

    @staticmethod
    def _counting_judge(invocations: list[Any]) -> Callable[..., dict[str, Any]]:
        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            invocations.append(kwargs)
            return {"judgment": "SUPPORTED", "rationale": "judge ran"}

        return judge_fn

    def test_prompt_version_change_misses_cache(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []
        judge_fn = self._counting_judge(invocations)

        self.run_pipeline(
            citations=[_citation()],
            judge_fn=judge_fn,
            cache=cache,
            config=_config(judge_prompt_version="promptA"),
        )
        self.assertEqual(len(invocations), 1, "first run must invoke judge")

        self.run_pipeline(
            citations=[_citation()],
            judge_fn=judge_fn,
            cache=cache,
            config=_config(judge_prompt_version="promptB"),
        )
        self.assertEqual(
            len(invocations), 2,
            "a prompt-version change MUST invalidate the stale entry and re-invoke the judge",
        )

    def test_same_prompt_version_still_hits(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []
        judge_fn = self._counting_judge(invocations)

        for _ in range(2):
            self.run_pipeline(
                citations=[_citation()],
                judge_fn=judge_fn,
                cache=cache,
                config=_config(judge_prompt_version="promptA"),
            )
        self.assertEqual(
            len(invocations), 1,
            "two runs under the same prompt version must hit the cache (no dedup regression)",
        )

    def test_unknown_prompt_version_fails_closed(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []
        judge_fn = self._counting_judge(invocations)

        for run_id in ("2026-05-15T10:10:00Z-run1", "2026-05-15T10:20:00Z-run2"):
            self.run_pipeline(
                citations=[_citation()],
                judge_fn=judge_fn,
                cache=cache,
                config=_config(judge_prompt_version=None),
                audit_run_id=run_id,
            )
        self.assertEqual(
            len(invocations), 2,
            "an unknown prompt version must fail closed — no cross-run cache hit",
        )

    def test_unknown_prompt_version_dedups_within_a_run(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []
        judge_fn = self._counting_judge(invocations)

        self.run_pipeline(
            citations=[_citation(), _citation()],
            judge_fn=judge_fn,
            cache=cache,
            config=_config(judge_prompt_version=None),
        )
        self.assertEqual(
            len(invocations), 1,
            "two identical citations in one run must still dedup under the run-local key",
        )

    def test_default_prompt_version_hits_across_runs(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []
        judge_fn = self._counting_judge(invocations)

        for _ in range(2):
            self.run_pipeline(citations=[_citation()], judge_fn=judge_fn, cache=cache)
        self.assertEqual(
            len(invocations), 1,
            "absent an explicit version, the repo constant is a real version and dedup holds",
        )

    def test_default_tracks_prompt_hash_not_version_label(self) -> None:
        cache: dict[str, Any] = {}
        invocations: list[Any] = []
        judge_fn = self._counting_judge(invocations)
        hash_a = "a" * 64
        hash_b = "b" * 64

        with mock.patch(
            "scripts.claim_audit_pipeline.JUDGE_PROMPT_SHA256", hash_a
        ):
            self.run_pipeline(citations=[_citation()], judge_fn=judge_fn, cache=cache)
        self.assertEqual(len(invocations), 1, "first run must invoke judge")

        with mock.patch(
            "scripts.claim_audit_pipeline.JUDGE_PROMPT_SHA256", hash_b
        ):
            self.run_pipeline(citations=[_citation()], judge_fn=judge_fn, cache=cache)
        self.assertEqual(
            len(invocations), 2,
            "a re-pinned prompt hash MUST invalidate the stale entry and re-invoke "
            "the judge — the default cache-key prompt component is the hash, not the "
            "decoupled version label",
        )




class TP4FailedRetrievalPaywall(_PipelineTestBase):

    def test_paywall_triple(self) -> None:
        def paywall(citation: dict[str, Any]) -> dict[str, Any]:
            return {"ref_retrieval_method": "failed", "retrieved_excerpt": None}

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            raise AssertionError("judge MUST NOT be called on paywall path")

        out = self.run_pipeline(
            citations=[_citation()],
            retrieve_fn=paywall,
            judge_fn=judge_fn,
        )
        self.assertEqual(len(out["claim_audit_results"]), 1)
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertEqual(e["defect_stage"], "not_applicable")
        self.assertEqual(e["ref_retrieval_method"], "failed")




class TP5RetrievalPathways(_PipelineTestBase):

    def test_manual_pdf_accepted(self) -> None:
        def manual_pdf(citation: dict[str, Any]) -> dict[str, Any]:
            return {"ref_retrieval_method": "manual_pdf", "retrieved_excerpt": "user-uploaded excerpt"}

        out = self.run_pipeline(citations=[_citation()], retrieve_fn=manual_pdf)
        e = out["claim_audit_results"][0]
        self.assertEqual(e["ref_retrieval_method"], "manual_pdf")
        self.assertEqual(e["judgment"], "SUPPORTED")

    def test_not_found_triggers_retrieval_existence(self) -> None:
        def not_found(citation: dict[str, Any]) -> dict[str, Any]:
            return {"ref_retrieval_method": "not_found", "retrieved_excerpt": None}

        out = self.run_pipeline(citations=[_citation()], retrieve_fn=not_found)
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "completed")
        self.assertEqual(e["defect_stage"], "retrieval_existence")
        self.assertEqual(e["ref_retrieval_method"], "not_found")




class TP6ConstraintViolation(_PipelineTestBase):

    def test_violated_routes_to_claim_audit_result(self) -> None:
        manifest = _manifest(
            mncs=[{"constraint_id": "MNC-1", "rule": "No causal language without RCT."}],
        )
        out = self.run_pipeline(
            citations=[_citation()],
            manifests=[manifest],
            judge_fn=_judge_violated(violated_constraint_id="MNC-1"),
        )
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1)
        e = results[0]
        self.assertEqual(e["judgment"], "UNSUPPORTED")
        self.assertEqual(e["defect_stage"], "negative_constraint_violation")
        self.assertEqual(e["violated_constraint_id"], "MNC-1")
        self.assertEqual(out["constraint_violations"], [], "cited violation MUST emit into claim_audit_results, not constraint_violations")




class TP7DefectStageClassification(_PipelineTestBase):

    DEFECT_STAGES_TO_TEST = [
        ("retrieval_existence", "not_found"),
        ("metadata", "api"),
        ("source_description", "api"),
        ("citation_anchor", "api"),
        ("synthesis_overclaim", "api"),
        ("negative_constraint_violation", "api"),
    ]

    def test_each_defect_stage_mappable(self) -> None:
        for defect_stage, method in self.DEFECT_STAGES_TO_TEST:
            with self.subTest(defect_stage=defect_stage):
                if defect_stage == "retrieval_existence":
                    out = self.run_pipeline(
                        citations=[_citation()],
                        retrieve_fn=lambda c: {"ref_retrieval_method": "not_found", "retrieved_excerpt": None},
                    )
                elif defect_stage == "negative_constraint_violation":
                    manifest = _manifest(
                        mncs=[{"constraint_id": "MNC-1", "rule": "Rule."}],
                    )
                    out = self.run_pipeline(
                        citations=[_citation()],
                        manifests=[manifest],
                        judge_fn=_judge_violated(violated_constraint_id="MNC-1"),
                    )
                else:
                    out = self.run_pipeline(
                        citations=[_citation()],
                        judge_fn=_judge_unsupported(defect_stage=defect_stage),
                    )
                results = out["claim_audit_results"]
                self.assertEqual(len(results), 1, msg=f"expected 1 row for {defect_stage}")
                self.assertEqual(results[0]["defect_stage"], defect_stage)




class TP8DriftConstraintPrecedence(_PipelineTestBase):

    def test_constraint_absorbs_drift(self) -> None:
        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Sample preprints accounted for 67% of corpus.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ],
            mncs=[{"constraint_id": "MNC-1", "rule": "Rule."}],
        )
        drifted_cite = _citation(
            claim_id="C-002",
            claim_text="We observed causality between A and B.",
        )
        out = self.run_pipeline(
            citations=[drifted_cite],
            manifests=[manifest],
            judge_fn=_judge_violated(violated_constraint_id="MNC-1"),
        )
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1, "must emit claim_audit_result")
        self.assertEqual(results[0]["defect_stage"], "negative_constraint_violation")
        drifts = out["claim_drifts"]
        self.assertEqual(
            drifts,
            [],
            "constraint violation MUST absorb drift signal — no companion claim_drifts[] entry per T-P8",
        )




class TP9AnchorVsDescription(_PipelineTestBase):

    def test_anchor_wrong_description_correct(self) -> None:
        out = self.run_pipeline(
            citations=[_citation()],
            judge_fn=_judge_unsupported(defect_stage="citation_anchor"),
        )
        e = out["claim_audit_results"][0]
        self.assertEqual(e["defect_stage"], "citation_anchor")
        self.assertNotEqual(e["defect_stage"], "source_description")




class TP10UncitedOverDrift(_PipelineTestBase):

    def test_uncited_takes_precedence_over_drift(self) -> None:
        manifest = _manifest()
        uncited_sentences = [
            {
                "sentence_text": "Half of all submissions showed positive results.",
                "section_path": "3. Results",
                "manifest_claim_id": None,
                "trigger_tokens": ["showed"],
            }
        ]
        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=uncited_sentences,
        )
        self.assertEqual(out["claim_audit_results"], [], "uncited sentence has no ref -> no claim_audit_result row")
        self.assertEqual(len(out["uncited_assertions"]), 1, "uncited entry MUST emit")
        same_text_drift = [d for d in out["claim_drifts"] if d.get("claim_text") == uncited_sentences[0]["sentence_text"]]
        self.assertEqual(
            same_text_drift,
            [],
            "no companion claim_drifts[] entry for the same sentence per T-P10 / D-INV-4",
        )




class TP11CapSampling(_PipelineTestBase):

    def test_large_n_emits_stratified_summary(self) -> None:
        citations = [
            _citation(
                claim_id=f"C-{i:03d}",
                ref_slug=f"ref-{i:03d}",
                scoped_manifest_id=MANIFEST_ID,
            )
            for i in range(1, 151)
        ]
        big_manifest = _manifest(
            claims=[
                {
                    "claim_id": f"C-{i:03d}",
                    "claim_text": f"Claim {i}.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
                for i in range(1, 151)
            ],
        )
        out = self.run_pipeline(
            citations=citations,
            manifests=[big_manifest],
            config=_config(max_claims_per_paper=100),
        )
        samplings = out["audit_sampling_summaries"]
        self.assertEqual(len(samplings), 1)
        s = samplings[0]
        self.assertEqual(s["audited_count"], 100)
        self.assertEqual(s["total_citation_count"], 150)
        self.assertEqual(s["max_claims_per_paper"], 100)
        self.assertEqual(s["sampling_strategy"], "stratified_buckets_v1")
        indices = s["audited_indices"]
        self.assertEqual(len(indices), 100)
        self.assertEqual(sorted(set(indices)), indices, "audited_indices strictly ascending and unique")

    def test_small_n_no_summary_or_telemetry(self) -> None:
        citations = [_citation(claim_id=f"C-{i:03d}", ref_slug=f"ref-{i:03d}") for i in range(1, 51)]
        manifest = _manifest(
            claims=[
                {
                    "claim_id": f"C-{i:03d}",
                    "claim_text": f"Claim {i}.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
                for i in range(1, 51)
            ],
        )
        out = self.run_pipeline(citations=citations, manifests=[manifest], config=_config(max_claims_per_paper=100))
        samplings = out["audit_sampling_summaries"]
        if samplings:
            self.assertEqual(len(samplings), 1)
            self.assertEqual(samplings[0]["audited_count"], 50)
            self.assertEqual(samplings[0]["total_citation_count"], 50)

    def test_cap_zero_rejected(self) -> None:
        with self.assertRaises((ValueError, AssertionError)):
            self.run_pipeline(
                citations=[_citation()],
                config=_config(max_claims_per_paper=0),
            )




class TP12JudgeFailureAuditToolFailure(_PipelineTestBase):

    def _run_one(self, judge_fn: Any) -> dict[str, Any]:
        return self.run_pipeline(citations=[_citation()], judge_fn=judge_fn)

    def _assert_audit_tool_failure(self, out: dict[str, Any], expected_tag: str) -> None:
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1, "exactly one row emitted on judge failure")
        e = results[0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertEqual(e["defect_stage"], "not_applicable")
        self.assertEqual(e["ref_retrieval_method"], "audit_tool_failure")
        self.assertTrue(
            e["rationale"].startswith(expected_tag + ":"),
            f"rationale must lead with INV-14 fault-class tag {expected_tag!r}; got {e['rationale']!r}",
        )

    def test_timeout_error_becomes_judge_timeout(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            raise TimeoutError("judge call exceeded 30s")

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_timeout")

    def test_value_error_becomes_judge_parse_error(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            raise ValueError("response payload was not parseable")

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_generic_exception_becomes_judge_api_error(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            raise RuntimeError("upstream returned 503")

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_api_error")

    def test_malformed_return_missing_judgment_key(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"rationale": "shaped wrong"}

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_malformed_return_non_dict(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return "this is not a dict"  # type: ignore[return-value]

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_unknown_judgment_value_rejected(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"judgment": "MAYBE_SUPPORTED", "rationale": "garbage"}

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_violated_without_constraint_id_rejected(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"judgment": "VIOLATED", "rationale": "missing id"}

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_violated_with_blank_constraint_id_rejected(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {
                "judgment": "VIOLATED",
                "violated_constraint_id": "   ",
                "rationale": "whitespace id",
            }

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_cited_path_rejects_retrieval_failed_verdict(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"judgment": "RETRIEVAL_FAILED", "rationale": "wrong path"}

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_cited_path_rejects_not_violated_verdict(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"judgment": "NOT_VIOLATED", "rationale": "wrong path"}

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_violated_id_outside_active_set_rejected(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {
                "judgment": "VIOLATED",
                "violated_constraint_id": "MNC-99",
                "rationale": "hallucinated constraint",
            }

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")


    def test_judgment_non_string_list_becomes_judge_parse_error(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"judgment": [1, 2], "rationale": "unhashable list"}

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")

    def test_judgment_non_string_dict_becomes_judge_parse_error(self) -> None:
        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"judgment": {"nested": "obj"}, "rationale": "unhashable dict"}

        self._assert_audit_tool_failure(self._run_one(judge_fn), "judge_parse_error")




class TP14RetrieveFailureAuditToolFailure(_PipelineTestBase):

    def _run_one(self, retrieve_fn: Any) -> dict[str, Any]:
        return self.run_pipeline(citations=[_citation()], retrieve_fn=retrieve_fn)

    def _assert_audit_tool_failure(self, out: dict[str, Any], expected_tag: str) -> None:
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1)
        e = results[0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertEqual(e["defect_stage"], "not_applicable")
        self.assertEqual(e["ref_retrieval_method"], "audit_tool_failure")
        self.assertTrue(
            e["rationale"].startswith(expected_tag + ":"),
            f"rationale must lead with INV-14 fault-class tag {expected_tag!r}; got {e['rationale']!r}",
        )

    def test_timeout_error_becomes_retrieval_timeout(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            raise TimeoutError("retrieval exceeded 60s")

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_timeout")

    def test_connection_error_becomes_retrieval_network_error(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            raise ConnectionError("DNS resolution failed")

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_network_error")

    def test_generic_exception_becomes_retrieval_api_error(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("upstream returned 503")

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_api_error")

    def test_malformed_return_non_dict(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            return ["not a dict"]  # type: ignore[return-value]

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_api_error")

    def test_malformed_return_missing_ref_retrieval_method(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            return {"retrieved_excerpt": "no method key"}

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_api_error")

    def test_malformed_return_unknown_method(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            return {"ref_retrieval_method": "magic_protocol"}

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_api_error")

    def test_malformed_return_non_string_method(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            return {"ref_retrieval_method": ["api", "manual_pdf"], "retrieved_excerpt": "n/a"}

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_api_error")

    def test_api_method_without_excerpt_rejected(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            return {"ref_retrieval_method": "api", "retrieved_excerpt": ""}

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_api_error")

    def test_manual_pdf_with_none_excerpt_rejected(self) -> None:
        def retrieve_fn(_c: dict[str, Any]) -> dict[str, Any]:
            return {"ref_retrieval_method": "manual_pdf", "retrieved_excerpt": None}

        self._assert_audit_tool_failure(self._run_one(retrieve_fn), "retrieval_api_error")






class TP21UncitedClaimLevelNC(_PipelineTestBase):

    def test_nc_c_included_when_sentence_binds_claim_id(self) -> None:
        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Bound claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {
                            "constraint_id": "NC-C001-1",
                            "rule": "MUST NOT generalize beyond cohort.",
                        }
                    ],
                }
            ],
            mncs=[],
        )
        sentence = {
            "sentence_text": "All practitioners benefit.",
            "section_path": "Discussion",
            "manifest_claim_id": "C-001",
            "scoped_manifest_id": MANIFEST_ID,
        }
        seen_ids: list[set[str]] = []

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            active = kwargs.get("active_constraints") or []
            seen_ids.append({c["constraint_id"] for c in active})
            return {
                "judgment": "VIOLATED",
                "violated_constraint_id": "NC-C001-1",
                "rationale": "Generalizes beyond cohort.",
            }

        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=[],
            all_uncited_sentences=[sentence],
            judge_fn=judge_fn,
        )
        self.assertEqual(seen_ids, [{"NC-C001-1"}])
        cv = out["constraint_violations"]
        self.assertEqual(len(cv), 1)
        self.assertEqual(cv[0]["violated_constraint_id"], "NC-C001-1")
        self.assertEqual(cv[0]["scoped_manifest_id"], MANIFEST_ID)


class TP22DuplicateMNCIdAcrossManifests(_PipelineTestBase):

    def test_violation_attributed_to_correct_manifest(self) -> None:
        manifest_a = _manifest(
            manifest_id="M-2026-05-16T09:00:00Z-a111",
            claims=[],
            mncs=[{"constraint_id": "MNC-1", "rule": "MUST NOT use A-words"}],
        )
        manifest_b = _manifest(
            manifest_id="M-2026-05-16T09:00:00Z-b222",
            claims=[],
            mncs=[{"constraint_id": "MNC-1", "rule": "MUST NOT use B-words"}],
        )
        sentence = {
            "sentence_text": "Uses B-words.",
            "section_path": "Discussion",
        }

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            active = kwargs.get("active_constraints") or []
            for c in active:
                if "B-words" in c.get("rule", ""):
                    return {
                        "judgment": "VIOLATED",
                        "violated_constraint_id": "MNC-1",
                        "rationale": "Uses B-words.",
                    }
            return {"judgment": "NOT_VIOLATED", "rationale": "n/a"}

        out = self.run_pipeline(
            citations=[],
            manifests=[manifest_a, manifest_b],
            uncited_sentences=[],
            all_uncited_sentences=[sentence],
            judge_fn=judge_fn,
        )
        cv = out["constraint_violations"]
        self.assertEqual(len(cv), 1, f"exactly one CV row; got {cv!r}")
        self.assertEqual(
            cv[0]["scoped_manifest_id"],
            "M-2026-05-16T09:00:00Z-b222",
            f"violation MUST attribute to the manifest whose rule the judge actually violated; got {cv[0]['scoped_manifest_id']!r}",
        )


class TP20UncitedSentenceWithoutScope(_PipelineTestBase):

    def test_uncited_sentence_no_scope_triggers_mnc_judge(self) -> None:
        manifest = _manifest(
            claims=[],
            mncs=[
                {
                    "constraint_id": "MNC-1",
                    "rule": "MUST NOT use causal language",
                }
            ],
        )
        sentence = {
            "sentence_text": "The program caused outcome improvement.",
            "section_path": "Discussion",
        }
        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=[],
            all_uncited_sentences=[sentence],
            judge_fn=lambda **kw: {
                "judgment": "VIOLATED",
                "violated_constraint_id": "MNC-1",
                "rationale": "Causal language.",
            },
        )
        cv = out["constraint_violations"]
        self.assertEqual(
            len(cv),
            1,
            f"R6 P1: uncited sentence without scope must reach MNC judge; got {cv!r}",
        )
        self.assertEqual(cv[0]["scoped_manifest_id"], MANIFEST_ID)
        self.assertEqual(cv[0]["violated_constraint_id"], "MNC-1")

    def test_caller_provided_scope_restricts_mnc_set(self) -> None:
        manifest_a = _manifest(
            manifest_id="M-aaaa-A",
            claims=[],
            mncs=[{"constraint_id": "MNC-1", "rule": "MUST NOT use A-words"}],
        )
        manifest_b = _manifest(
            manifest_id="M-bbbb-B",
            claims=[],
            mncs=[{"constraint_id": "MNC-2", "rule": "MUST NOT use B-words"}],
        )
        sentence = {
            "sentence_text": "Uses A-words.",
            "section_path": "Discussion",
            "scoped_manifest_id": "M-aaaa-A",
        }
        seen_constraint_ids: list[set[str]] = []

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            active = kwargs.get("active_constraints") or []
            seen_constraint_ids.append({c["constraint_id"] for c in active})
            return {"judgment": "NOT_VIOLATED", "rationale": "n/a"}

        self.run_pipeline(
            citations=[],
            manifests=[manifest_a, manifest_b],
            uncited_sentences=[],
            all_uncited_sentences=[sentence],
            judge_fn=judge_fn,
        )
        self.assertEqual(
            seen_constraint_ids,
            [{"MNC-1"}],
            "caller-provided scope must restrict judge to that manifest's MNCs",
        )


class TP19ConstraintAbsorptionFullManifestScope(_PipelineTestBase):

    def test_drifted_claim_id_in_same_manifest_as_violation_absorbed(self) -> None:
        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Manifest claim about X.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ],
            mncs=[
                {
                    "constraint_id": "MNC-1",
                    "rule": "MUST NOT use causal language",
                }
            ],
        )
        violating = _citation(
            claim_id="C-001",
            claim_text="Manifest claim about X.",
            ref_slug="ref-violator",
        )
        drifted_sibling = _citation(
            claim_id="C-999",
            claim_text="Sibling claim with drifted id.",
            ref_slug="ref-sibling",
        )

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            ct = kwargs.get("claim_text", "")
            if "X" in ct:
                return {
                    "judgment": "VIOLATED",
                    "violated_constraint_id": "MNC-1",
                    "rationale": "Causal language violates MNC-1.",
                }
            return {"judgment": "SUPPORTED", "rationale": "Cited page supports."}

        out = self.run_pipeline(
            citations=[violating, drifted_sibling],
            manifests=[manifest],
            judge_fn=judge_fn,
        )
        drifts = [d for d in out["claim_drifts"] if d["drift_kind"] == "EMITTED_NOT_INTENDED"]
        self.assertEqual(
            drifts,
            [],
            f"Same-manifest drifted claim_id MUST be absorbed alongside the constraint violation; got {len(drifts)} drift row(s): {drifts!r}",
        )
        cv = [
            r for r in out["claim_audit_results"]
            if r.get("defect_stage") == "negative_constraint_violation"
        ]
        self.assertEqual(len(cv), 1, "constraint violation row MUST emit")

    def test_drift_in_other_manifest_not_absorbed_by_violation_in_first(self) -> None:
        manifest_a = _manifest(
            manifest_id="M-aaaa-A",
            claims=[],
            mncs=[
                {"constraint_id": "MNC-1", "rule": "MUST NOT use causal language"}
            ],
        )
        manifest_b = _manifest(
            manifest_id="M-bbbb-B",
            claims=[
                {
                    "claim_id": "C-100",
                    "claim_text": "Manifest B intended claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ],
        )
        violating_a = _citation(
            claim_id="C-001",
            scoped_manifest_id="M-aaaa-A",
            claim_text="Causal claim in A.",
        )

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            ct = kwargs.get("claim_text", "")
            if "A" in ct:
                return {
                    "judgment": "VIOLATED",
                    "violated_constraint_id": "MNC-1",
                    "rationale": "Causal.",
                }
            return {"judgment": "SUPPORTED", "rationale": "ok"}

        out = self.run_pipeline(
            citations=[violating_a],
            manifests=[manifest_a, manifest_b],
            judge_fn=judge_fn,
        )
        intended_drift_b = [
            d for d in out["claim_drifts"]
            if d["drift_kind"] == "INTENDED_NOT_EMITTED" and d.get("scoped_manifest_id") == "M-bbbb-B"
        ]
        self.assertEqual(
            len(intended_drift_b),
            1,
            "manifest B drift MUST NOT be absorbed by violation in manifest A",
        )


class TP18ManifestMissingNoSpuriousDrift(_PipelineTestBase):

    def test_no_manifest_no_drift_rows(self) -> None:
        from scripts._claim_audit_constants import SENTINEL_MANIFEST_ID

        citation = {
            "claim_id": "C-001",
            "scoped_manifest_id": SENTINEL_MANIFEST_ID,
            "claim_text": "Some supported claim.",
            "ref_slug": "ref-1",
            "anchor_kind": "page",
            "anchor_value": "10",
            "section_path": "Discussion",
        }
        out = self.run_pipeline(
            citations=[citation],
            manifests=[],
            judge_fn=_judge_supported(),
        )
        self.assertEqual(
            out["claim_drifts"],
            [],
            f"MANIFEST-MISSING run must not emit drift rows; got {out['claim_drifts']!r}",
        )
        self.assertEqual(len(out["claim_audit_results"]), 1)

    def test_manifest_present_but_empty_claims_no_drift(self) -> None:
        empty_manifest = _manifest(claims=[])
        citation = _citation(claim_text="Drifted claim text.")
        out = self.run_pipeline(
            citations=[citation],
            manifests=[empty_manifest],
            judge_fn=_judge_supported(),
        )
        self.assertEqual(out["claim_drifts"], [])


class TP17ManifestMissingSentinelFallback(_PipelineTestBase):

    def test_citation_without_scoped_manifest_id_emits_sentinel_row(self) -> None:
        citation = {
            "claim_id": "C-001",
            "claim_text": "Manifest-missing test claim.",
            "ref_slug": "ref-1",
            "anchor_kind": "page",
            "anchor_value": "10",
        }
        out = self.run_pipeline(
            citations=[citation],
            manifests=[],
            judge_fn=_judge_supported(),
        )
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1, "fallback row must emit, not KeyError")
        from scripts._claim_audit_constants import SENTINEL_MANIFEST_ID

        self.assertEqual(results[0]["scoped_manifest_id"], SENTINEL_MANIFEST_ID)


class TP16UncitedStreamSplit(_PipelineTestBase):

    def _build_manifest_with_mnc(self) -> dict[str, Any]:
        return _manifest(
            claims=[],
            mncs=[
                {
                    "constraint_id": "MNC-1",
                    "rule": "MUST NOT use causal language",
                }
            ],
        )

    def test_constraint_violation_outside_d4c_trigger_still_emitted(self) -> None:
        manifest = self._build_manifest_with_mnc()
        full_uncited = [
            {
                "sentence_text": "The program caused improvement.",
                "section_path": "Discussion",
                "scoped_manifest_id": MANIFEST_ID,
            }
        ]
        d4c_uncited: list[dict[str, Any]] = []

        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=d4c_uncited,
            all_uncited_sentences=full_uncited,
            judge_fn=lambda **kw: {
                "judgment": "VIOLATED",
                "violated_constraint_id": "MNC-1",
                "rationale": "Uses causal language 'caused'.",
            },
        )
        cv = out["constraint_violations"]
        self.assertEqual(len(cv), 1, "constraint judging must run over full uncited set")
        self.assertEqual(cv[0]["violated_constraint_id"], "MNC-1")
        self.assertEqual(out["uncited_assertions"], [])

    def test_d4c_positive_emits_both_streams(self) -> None:
        manifest = self._build_manifest_with_mnc()
        d4c_sentence = {
            "sentence_text": "The program caused 95% improvement.",
            "section_path": "Discussion",
            "scoped_manifest_id": MANIFEST_ID,
            "trigger_tokens": ["95%"],
        }
        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=[d4c_sentence],
            all_uncited_sentences=[d4c_sentence],
            judge_fn=lambda **kw: {
                "judgment": "VIOLATED",
                "violated_constraint_id": "MNC-1",
                "rationale": "Causal claim.",
            },
        )
        self.assertEqual(len(out["constraint_violations"]), 1)
        self.assertEqual(len(out["uncited_assertions"]), 1)

    def test_backwards_compat_when_all_uncited_omitted(self) -> None:
        manifest = self._build_manifest_with_mnc()
        d4c_sentence = {
            "sentence_text": "The program caused improvement (p<0.01).",
            "section_path": "Discussion",
            "scoped_manifest_id": MANIFEST_ID,
            "trigger_tokens": ["p<0.01"],
        }
        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=[d4c_sentence],
            judge_fn=lambda **kw: {
                "judgment": "VIOLATED",
                "violated_constraint_id": "MNC-1",
                "rationale": "Causal claim.",
            },
        )
        self.assertEqual(len(out["constraint_violations"]), 1)
        self.assertEqual(len(out["uncited_assertions"]), 1)




class TP15CacheCorruption(_PipelineTestBase):

    def test_missing_judgment_key_in_cache(self) -> None:
        cache = {}
        invoked: list[Any] = []

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            invoked.append(kwargs)
            return {"judgment": "SUPPORTED", "rationale": "fresh"}

        self.run_pipeline(citations=[_citation()], judge_fn=judge_fn, cache=cache)
        self.assertEqual(len(cache), 1)
        cache_key = next(iter(cache))

        cache[cache_key] = {"rationale": "but no judgment key"}

        out = self.run_pipeline(
            citations=[_citation()],
            judge_fn=lambda **_kw: {"judgment": "SUPPORTED", "rationale": "should not be called"},
            cache=cache,
        )
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1)
        e = results[0]
        self.assertEqual(e["ref_retrieval_method"], "audit_tool_failure")
        self.assertTrue(
            e["rationale"].startswith("cache_corruption:"),
            f"cache hit failure must use INV-14 cache_corruption tag; got {e['rationale']!r}",
        )

    def test_unknown_judgment_in_cache(self) -> None:
        cache = {}

        def judge_fn(**_kw: Any) -> dict[str, Any]:
            return {"judgment": "SUPPORTED", "rationale": "fresh"}

        self.run_pipeline(citations=[_citation()], judge_fn=judge_fn, cache=cache)
        cache_key = next(iter(cache))
        cache[cache_key] = {"judgment": "GIBBERISH", "rationale": "stale"}

        out = self.run_pipeline(
            citations=[_citation()],
            judge_fn=lambda **_kw: {"judgment": "SUPPORTED", "rationale": "n/a"},
            cache=cache,
        )
        results = out["claim_audit_results"]
        self.assertTrue(results[0]["rationale"].startswith("cache_corruption:"))


class TP13EmittedNotIntendedDedupe(_PipelineTestBase):

    def test_intended_not_emitted_text_match_under_renumbered_claim_id(self) -> None:
        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Renumbered manifest claim about Y.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ]
        )
        citations = [
            _citation(
                claim_id="C-999",
                claim_text="Renumbered manifest claim about Y.",
                ref_slug="ref-a",
            )
        ]
        out = self.run_pipeline(citations=citations, manifests=[manifest])
        intended_not_emitted = [
            d for d in out["claim_drifts"] if d["drift_kind"] == "INTENDED_NOT_EMITTED"
        ]
        self.assertEqual(
            intended_not_emitted,
            [],
            "claim_text-match must short-circuit INTENDED_NOT_EMITTED per D6 set semantics",
        )

    def test_two_refs_one_drift(self) -> None:
        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Manifest-intended claim about X.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ]
        )
        drifted_text = "This claim was never in the manifest."
        citations = [
            _citation(
                claim_id="C-001",
                claim_text=drifted_text,
                ref_slug="ref-a",
                anchor_value="10",
            ),
            _citation(
                claim_id="C-001",
                claim_text=drifted_text,
                ref_slug="ref-b",
                anchor_value="20",
            ),
        ]
        out = self.run_pipeline(citations=citations, manifests=[manifest])
        drifts = [d for d in out["claim_drifts"] if d["drift_kind"] == "EMITTED_NOT_INTENDED"]
        self.assertEqual(
            len(drifts),
            1,
            f"D6 Emitted is a set of claim_text — one drifted text + two refs MUST yield 1 drift row; got {len(drifts)}",
        )
        self.assertEqual(drifts[0]["claim_text"], drifted_text)




class TP23UncitedJudgeOutageEmitsUAF(_PipelineTestBase):

    def _manifest_with_mnc(self) -> dict[str, Any]:
        return _manifest(
            mncs=[{"constraint_id": "MNC-1", "rule": "No causal language without RCT."}],
        )

    def test_uncited_judge_timeout_emits_uaf(self) -> None:
        def failing_judge(**_kw: Any) -> dict[str, Any]:
            raise TimeoutError("judge timed out after 30s")

        uncited_sentences = [
            {
                "sentence_text": "We observed causality between A and B.",
                "section_path": "4. Discussion > 4.3 Limitations",
                "manifest_claim_id": None,
                "trigger_tokens": ["observed"],
            }
        ]
        out = self.run_pipeline(
            citations=[],
            manifests=[self._manifest_with_mnc()],
            uncited_sentences=uncited_sentences,
            judge_fn=failing_judge,
        )
        uaf = out["uncited_audit_failures"]
        self.assertEqual(
            len(uaf),
            1,
            f"judge_timeout on uncited path MUST emit 1 UAF row; got {uaf}",
        )
        e = uaf[0]
        self.assertEqual(e["fault_class"], "judge_timeout")
        self.assertTrue(
            e["rationale"].startswith("judge_timeout:"),
            f"UAF rationale MUST begin with fault_class prefix; got {e['rationale']!r}",
        )
        self.assertEqual(
            out["constraint_violations"],
            [],
            "judge_timeout MUST NOT emit a constraint_violations[] row — that would be silent suppression of the HIGH-WARN check (pre-v3.8.2 bug)",
        )
        for agg_name in ("claim_audit_results", "constraint_violations"):
            for entry in out.get(agg_name, []):
                rationale = entry.get("rationale", "")
                self.assertNotIn(
                    "judge_fn failure on uncited path",
                    rationale,
                    f"pre-v3.8.2 synthetic NOT_VIOLATED rationale MUST NOT appear in {agg_name}",
                )

    def test_uncited_judge_outage_no_audit_abort(self) -> None:
        call_count = [0]

        def selectively_failing_judge(**kw: Any) -> dict[str, Any]:
            call_count[0] += 1
            if call_count[0] == 2:
                raise ConnectionError("transient 5xx on call #2")
            return {"judgment": "NOT_VIOLATED", "rationale": "fine"}

        uncited_sentences = [
            {
                "sentence_text": f"Uncited sentence number {i}.",
                "section_path": f"3. Results > 3.{i}",
                "manifest_claim_id": None,
                "trigger_tokens": ["showed"],
            }
            for i in range(1, 4)
        ]
        out = self.run_pipeline(
            citations=[],
            manifests=[self._manifest_with_mnc()],
            uncited_sentences=uncited_sentences,
            judge_fn=selectively_failing_judge,
        )
        self.assertEqual(len(out["uncited_audit_failures"]), 1)
        self.assertEqual(out["uncited_audit_failures"][0]["fault_class"], "judge_api_error")
        self.assertEqual(call_count[0], 3)

    def test_uncited_judge_outage_nc_path_carries_manifest_claim_id(self) -> None:
        def failing_judge(**_kw: Any) -> dict[str, Any]:
            raise ValueError("malformed judge output: not JSON")

        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Sample preprints accounted for 67% of corpus.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {"constraint_id": "NC-C001-1", "rule": "No causal language."}
                    ],
                }
            ],
        )
        uncited_sentences = [
            {
                "sentence_text": "Sample preprints accounted for 67% of corpus.",
                "section_path": "3. Results > 3.1 Overview",
                "manifest_claim_id": "C-001",
                "scoped_manifest_id": MANIFEST_ID,
                "trigger_tokens": ["67%"],
            }
        ]
        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=uncited_sentences,
            judge_fn=failing_judge,
        )
        uaf = out["uncited_audit_failures"]
        self.assertEqual(len(uaf), 1)
        self.assertEqual(uaf[0]["manifest_claim_id"], "C-001")
        self.assertEqual(uaf[0]["fault_class"], "judge_parse_error")

    def test_uaf_multi_manifest_claim_id_polarity(self) -> None:
        def failing_judge(**_kw: Any) -> dict[str, Any]:
            raise TimeoutError("judge timed out")

        manifest_a = _manifest(
            manifest_id=MANIFEST_ID,
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Causal claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {"constraint_id": "NC-C001-1", "rule": "No causal."}
                    ],
                }
            ],
        )
        manifest_b = _manifest(
            manifest_id=MANIFEST_ID_OTHER,
            claims=[
                {
                    "claim_id": "C-002",
                    "claim_text": "Unrelated claim in manifest_b.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ],
            mncs=[{"constraint_id": "MNC-1", "rule": "Global rule."}],
        )
        uncited_sentences = [
            {
                "sentence_text": "We observed causality between A and B.",
                "section_path": "4. Discussion > 4.3",
                "manifest_claim_id": "C-001",
                "trigger_tokens": ["observed"],
            }
        ]
        out = self.run_pipeline(
            citations=[],
            manifests=[manifest_a, manifest_b],
            uncited_sentences=uncited_sentences,
            judge_fn=failing_judge,
        )
        uaf = out["uncited_audit_failures"]
        self.assertEqual(len(uaf), 2, f"expected 2 UAF rows (one per manifest); got {uaf}")
        by_mid = {row["scoped_manifest_id"]: row for row in uaf}
        self.assertEqual(by_mid[MANIFEST_ID]["manifest_claim_id"], "C-001")
        self.assertIsNone(
            by_mid[MANIFEST_ID_OTHER]["manifest_claim_id"],
            "manifest_b does not own C-001; UAF row MUST set manifest_claim_id=None to avoid UAF-INV-3 fail",
        )

    def test_uaf_mnc_only_claim_stays_null_manifest_claim_id(self) -> None:
        def failing_judge(**_kw: Any) -> dict[str, Any]:
            raise TimeoutError("judge timed out")

        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Claim with no negative_constraints.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [],
                }
            ],
            mncs=[{"constraint_id": "MNC-1", "rule": "Global rule."}],
        )
        uncited_sentences = [
            {
                "sentence_text": "Sentence bound to C-001 but tested vs MNC-1 only.",
                "section_path": "3.1",
                "manifest_claim_id": "C-001",
                "scoped_manifest_id": MANIFEST_ID,
                "trigger_tokens": ["showed"],
            }
        ]
        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=uncited_sentences,
            judge_fn=failing_judge,
        )
        uaf = out["uncited_audit_failures"]
        self.assertEqual(len(uaf), 1)
        self.assertIsNone(
            uaf[0]["manifest_claim_id"],
            "claim has no NC entries → judge call was MNC-only → manifest_claim_id must be null per spec §3.6",
        )


class TP24PartialDecomposition(_PipelineTestBase):


    def test_partial_normalizes_to_unsupported_source_description(self) -> None:
        out = self.run_pipeline(citations=[_citation()], judge_fn=_judge_partial())
        results = out["claim_audit_results"]
        self.assertEqual(len(results), 1)
        e = results[0]
        self.assertEqual(e["judgment"], "UNSUPPORTED", "PARTIAL must normalize to UNSUPPORTED (B1)")
        self.assertEqual(e["audit_status"], "completed")
        self.assertEqual(e["defect_stage"], "source_description")

    def test_partial_copies_breakdown_onto_row(self) -> None:
        out = self.run_pipeline(citations=[_citation()], judge_fn=_judge_partial())
        e = out["claim_audit_results"][0]
        self.assertIn("sub_claim_breakdown", e, "breakdown is the machine-readable partial signal")
        bd = e["sub_claim_breakdown"]
        self.assertEqual(len(bd), 2)
        self.assertEqual(bd[0]["sub_verdict"], "SUPPORTED")
        self.assertEqual(bd[1]["sub_verdict"], "UNSUPPORTED")

    def test_partial_row_passes_schema_and_inv19(self) -> None:
        out = self.run_pipeline(citations=[_citation()], judge_fn=_judge_partial())
        findings = self._validate_passport(out)
        self.assertEqual(
            findings, [], f"emitted PARTIAL row must be lint-clean (incl. INV-19); got {findings!r}"
        )

    def test_supported_row_has_no_breakdown(self) -> None:
        out = self.run_pipeline(citations=[_citation()], judge_fn=_judge_supported())
        self.assertNotIn("sub_claim_breakdown", out["claim_audit_results"][0])

    def test_malformed_partial_routes_to_judge_parse_error_not_bare_unsupported(self) -> None:
        bad = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED"},
            {"sub_claim_text": "b", "sub_verdict": "SUPPORTED"},
        ]
        out = self.run_pipeline(
            citations=[_citation()], judge_fn=_judge_partial_malformed(breakdown=bad)
        )
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED", "malformed PARTIAL must NOT become bare UNSUPPORTED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertEqual(e["defect_stage"], "not_applicable")
        self.assertEqual(e["ref_retrieval_method"], "audit_tool_failure")
        self.assertTrue(
            e["rationale"].startswith("judge_parse_error"),
            f"rationale must lead with judge_parse_error tag; got {e['rationale']!r}",
        )
        self.assertNotIn("sub_claim_breakdown", e, "no breakdown on a malformed-PARTIAL inconclusive row")

    def test_malformed_partial_item_missing_sub_claim_text_routes_inconclusive(self) -> None:
        bad = [
            {"sub_claim_text": "first", "sub_verdict": "SUPPORTED"},
            {"sub_verdict": "UNSUPPORTED"},
        ]
        out = self.run_pipeline(
            citations=[_citation()], judge_fn=_judge_partial_malformed(breakdown=bad)
        )
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertTrue(e["rationale"].startswith("judge_parse_error"))
        self.assertEqual(self._validate_passport(out), [], "fallback row must be lint-clean")

    def test_malformed_partial_item_empty_sub_claim_text_routes_inconclusive(self) -> None:
        bad = [
            {"sub_claim_text": "first", "sub_verdict": "SUPPORTED"},
            {"sub_claim_text": "   ", "sub_verdict": "UNSUPPORTED"},
        ]
        out = self.run_pipeline(
            citations=[_citation()], judge_fn=_judge_partial_malformed(breakdown=bad)
        )
        self.assertEqual(out["claim_audit_results"][0]["judgment"], "RETRIEVAL_FAILED")

    def test_malformed_partial_item_wrong_evidence_pointer_type_routes_inconclusive(self) -> None:
        bad = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED", "evidence_pointer": 123},
            {"sub_claim_text": "b", "sub_verdict": "UNSUPPORTED"},
        ]
        out = self.run_pipeline(
            citations=[_citation()], judge_fn=_judge_partial_malformed(breakdown=bad)
        )
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertTrue(e["rationale"].startswith("judge_parse_error"))
        self.assertEqual(self._validate_passport(out), [], "fallback row must be lint-clean")

    def test_partial_with_null_evidence_pointer_emits_valid_row(self) -> None:
        good = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED", "evidence_pointer": "p.4"},
            {"sub_claim_text": "b", "sub_verdict": "UNSUPPORTED", "evidence_pointer": None},
        ]
        out = self.run_pipeline(citations=[_citation()], judge_fn=_judge_partial(breakdown=good))
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "UNSUPPORTED")
        self.assertEqual(e["sub_claim_breakdown"][1]["evidence_pointer"], None)
        self.assertEqual(self._validate_passport(out), [])

    def test_malformed_partial_single_item_also_routes_inconclusive(self) -> None:
        out = self.run_pipeline(
            citations=[_citation()],
            judge_fn=_judge_partial_malformed(breakdown=[{"sub_claim_text": "a", "sub_verdict": "SUPPORTED"}]),
        )
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")

    def test_malformed_partial_row_passes_lint(self) -> None:
        out = self.run_pipeline(
            citations=[_citation()],
            judge_fn=_judge_partial_malformed(
                breakdown=[{"sub_claim_text": "a", "sub_verdict": "SUPPORTED"}]
            ),
        )
        self.assertEqual(self._validate_passport(out), [])

    def test_malformed_partial_with_oversized_text_emits_schema_valid_row(self) -> None:
        bad = [
            {"sub_claim_text": "x" * 1700, "sub_verdict": "SUPPORTED"},
            {"sub_claim_text": "second", "sub_verdict": "UNSUPPORTED"},
        ]
        out = self.run_pipeline(
            citations=[_citation()], judge_fn=_judge_partial_malformed(breakdown=bad)
        )
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "RETRIEVAL_FAILED")
        self.assertEqual(e["audit_status"], "inconclusive")
        self.assertTrue(e["rationale"].startswith("judge_parse_error"))
        self.assertLessEqual(
            len(e["rationale"]), 2000,
            f"fallback rationale must fit schema maxLength=2000; got {len(e['rationale'])}",
        )
        errors = sorted(_CAR_VALIDATOR.iter_errors(e), key=str)
        self.assertEqual(
            errors, [], f"malformed-PARTIAL fallback row must satisfy claim_audit_result schema; got {errors}"
        )
        self.assertEqual(self._validate_passport(out), [], "fallback row must also be lint-clean")

    def test_malformed_partial_short_breakdown_fallback_is_schema_valid(self) -> None:
        for bad in (
            [{"sub_claim_text": "a", "sub_verdict": "SUPPORTED"}],
            [
                {"sub_claim_text": "a", "sub_verdict": "SUPPORTED"},
                {"sub_claim_text": "b", "sub_verdict": "SUPPORTED"},
            ],
        ):
            with self.subTest(bad=bad):
                out = self.run_pipeline(
                    citations=[_citation()], judge_fn=_judge_partial_malformed(breakdown=bad)
                )
                e = out["claim_audit_results"][0]
                self.assertTrue(e["rationale"].startswith("judge_parse_error"))
                self.assertEqual(sorted(_CAR_VALIDATOR.iter_errors(e), key=str), [])


class TP360JudgeRationaleBoundOnSuccessPath(_PipelineTestBase):

    _OVERLONG = "Cited page supports the claim. " + ("y" * 2500)

    def test_completed_row_clamps_overlong_judge_rationale(self) -> None:
        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            return {"judgment": "SUPPORTED", "rationale": self._OVERLONG}

        out = self.run_pipeline(citations=[_citation()], judge_fn=judge_fn)
        e = out["claim_audit_results"][0]
        self.assertEqual(e["judgment"], "SUPPORTED")
        self.assertEqual(e["audit_status"], "completed")
        self.assertTrue(
            e["rationale"].startswith("Cited page supports the claim."),
            f"clamp must preserve the diagnostic head; got {e['rationale'][:60]!r}",
        )
        self.assertLessEqual(
            len(e["rationale"]), 2000,
            f"completed-row rationale must fit schema maxLength=2000; got {len(e['rationale'])}",
        )
        errors = sorted(_CAR_VALIDATOR.iter_errors(e), key=str)
        self.assertEqual(
            errors, [], f"completed row with over-long judge rationale must satisfy schema; got {errors}"
        )
        self.assertEqual(self._validate_passport(out), [], "completed row must also be lint-clean")

    def test_completed_row_keeps_short_rationale_verbatim(self) -> None:
        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            return {"judgment": "SUPPORTED", "rationale": "Cited page contains the figure verbatim."}

        out = self.run_pipeline(citations=[_citation()], judge_fn=judge_fn)
        e = out["claim_audit_results"][0]
        self.assertEqual(e["rationale"], "Cited page contains the figure verbatim.")
        self.assertEqual(sorted(_CAR_VALIDATOR.iter_errors(e), key=str), [])

    def test_constraint_violation_row_clamps_overlong_judge_rationale(self) -> None:
        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Manifest claim about the cohort.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ],
            mncs=[{"constraint_id": "MNC-1", "rule": "MUST NOT generalize beyond cohort"}],
        )
        sentence = {
            "sentence_text": "All practitioners benefit.",
            "section_path": "Discussion",
        }

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            return {
                "judgment": "VIOLATED",
                "violated_constraint_id": "MNC-1",
                "rationale": self._OVERLONG,
            }

        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=[],
            all_uncited_sentences=[sentence],
            judge_fn=judge_fn,
        )
        cv = out["constraint_violations"]
        self.assertEqual(len(cv), 1, f"exactly one CV row; got {cv!r}")
        e = cv[0]
        self.assertTrue(
            e["rationale"].startswith("Cited page supports the claim."),
            f"clamp must preserve the diagnostic head; got {e['rationale'][:60]!r}",
        )
        self.assertLessEqual(
            len(e["rationale"]), 2000,
            f"constraint_violation rationale must fit schema maxLength=2000; got {len(e['rationale'])}",
        )
        errors = sorted(_CV_VALIDATOR.iter_errors(e), key=str)
        self.assertEqual(
            errors, [], f"constraint_violation row with over-long judge rationale must satisfy schema; got {errors}"
        )
        self.assertEqual(self._validate_passport(out, [manifest]), [], "constraint_violation row must also be lint-clean")


class TP360NonStringJudgeRationale(_PipelineTestBase):

    def test_completed_row_null_rationale_falls_back_to_placeholder(self) -> None:
        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            return {"judgment": "SUPPORTED", "rationale": None}

        out = self.run_pipeline(citations=[_citation()], judge_fn=judge_fn)
        e = out["claim_audit_results"][0]
        self.assertEqual(e["rationale"], "(no rationale provided)")
        self.assertEqual(sorted(_CAR_VALIDATOR.iter_errors(e), key=str), [])
        self.assertEqual(self._validate_passport(out), [])

    def test_constraint_violation_null_rationale_falls_back_to_default(self) -> None:
        manifest = _manifest(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Manifest claim about the cohort.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                }
            ],
            mncs=[{"constraint_id": "MNC-1", "rule": "MUST NOT generalize beyond cohort"}],
        )
        sentence = {"sentence_text": "All practitioners benefit.", "section_path": "Discussion"}

        def judge_fn(**kwargs: Any) -> dict[str, Any]:
            return {"judgment": "VIOLATED", "violated_constraint_id": "MNC-1", "rationale": None}

        out = self.run_pipeline(
            citations=[],
            manifests=[manifest],
            uncited_sentences=[],
            all_uncited_sentences=[sentence],
            judge_fn=judge_fn,
        )
        cv = out["constraint_violations"]
        self.assertEqual(len(cv), 1, f"exactly one CV row; got {cv!r}")
        e = cv[0]
        self.assertTrue(e["rationale"], "null rationale must degrade to a non-empty default")
        self.assertEqual(sorted(_CV_VALIDATOR.iter_errors(e), key=str), [])
        self.assertEqual(self._validate_passport(out, [manifest]), [])





class T512PdfReadIntegrityTag(_PipelineTestBase):

    @staticmethod
    def _manual_pdf(citation: dict[str, Any]) -> dict[str, Any]:
        return {"ref_retrieval_method": "manual_pdf", "retrieved_excerpt": "uploaded excerpt"}

    def _tag(self) -> str:
        from scripts.claim_audit_pipeline import PDF_READ_INTEGRITY_TAG

        return PDF_READ_INTEGRITY_TAG

    def test_missing_sidecar_tags_rationale(self) -> None:
        out = self.run_pipeline(
            citations=[_citation()], retrieve_fn=self._manual_pdf, pdf_preflight_sidecars={}
        )
        self.assertIn(self._tag(), out["claim_audit_results"][0]["rationale"])

    def test_pass_sidecar_not_tagged(self) -> None:
        out = self.run_pipeline(
            citations=[_citation()],
            retrieve_fn=self._manual_pdf,
            pdf_preflight_sidecars={"smith2024preprints": {"verdict": "PASS"}},
        )
        self.assertNotIn(self._tag(), out["claim_audit_results"][0]["rationale"])

    def test_fail_and_unavailable_sidecars_tagged(self) -> None:
        for verdict in ("FAIL", "UNAVAILABLE"):
            with self.subTest(verdict=verdict):
                out = self.run_pipeline(
                    citations=[_citation()],
                    retrieve_fn=self._manual_pdf,
                    pdf_preflight_sidecars={"smith2024preprints": {"verdict": verdict}},
                )
                self.assertIn(self._tag(), out["claim_audit_results"][0]["rationale"])

    def test_none_param_is_legacy_untagged(self) -> None:
        out = self.run_pipeline(citations=[_citation()], retrieve_fn=self._manual_pdf)
        self.assertNotIn(self._tag(), out["claim_audit_results"][0]["rationale"])

    def test_api_rows_never_tagged(self) -> None:
        out = self.run_pipeline(citations=[_citation()], pdf_preflight_sidecars={})
        self.assertNotIn(self._tag(), out["claim_audit_results"][0]["rationale"])

    def test_non_page_anchor_never_tagged(self) -> None:
        out = self.run_pipeline(
            citations=[_citation(anchor_kind="quote", anchor_value="verbatim%20text")],
            retrieve_fn=self._manual_pdf,
            pdf_preflight_sidecars={},
        )
        self.assertNotIn(self._tag(), out["claim_audit_results"][0]["rationale"])

    def test_cache_hit_cannot_bypass_tag(self) -> None:
        cache: dict[str, Any] = {}
        first = self.run_pipeline(
            citations=[_citation()],
            retrieve_fn=self._manual_pdf,
            cache=cache,
            pdf_preflight_sidecars={},
        )
        self.assertEqual(len(cache), 1)
        second = self.run_pipeline(
            citations=[_citation()],
            retrieve_fn=self._manual_pdf,
            cache=cache,
            pdf_preflight_sidecars={},
        )
        for out in (first, second):
            self.assertIn(self._tag(), out["claim_audit_results"][0]["rationale"])
        (cached,) = cache.values()
        self.assertNotIn(self._tag(), str(cached))

    def test_retrieve_fn_receives_preflight_verdict(self) -> None:
        seen: list[Any] = []

        def spy_retrieve(citation: dict[str, Any]) -> dict[str, Any]:
            seen.append(citation.get("pdf_preflight_verdict"))
            return {"ref_retrieval_method": "manual_pdf", "retrieved_excerpt": "x"}

        self.run_pipeline(
            citations=[_citation()],
            retrieve_fn=spy_retrieve,
            pdf_preflight_sidecars={"smith2024preprints": {"verdict": "FAIL"}},
        )
        self.run_pipeline(
            citations=[_citation()], retrieve_fn=spy_retrieve, pdf_preflight_sidecars={}
        )
        self.run_pipeline(citations=[_citation()], retrieve_fn=spy_retrieve)
        self.assertEqual(seen, ["FAIL", "MISSING", None])

    def test_tagged_row_passes_consistency_lint(self) -> None:
        out = self.run_pipeline(
            citations=[_citation()], retrieve_fn=self._manual_pdf, pdf_preflight_sidecars={}
        )
        self.assertEqual(self._validate_passport(out), [])


if __name__ == "__main__":
    unittest.main()
