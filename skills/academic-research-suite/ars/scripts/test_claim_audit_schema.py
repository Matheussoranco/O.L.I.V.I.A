from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from typing import Any

from tests.test_helpers import (
    build_schema_validator,
    load_json_schema,
    run_script,
)

REPO = Path(__file__).resolve().parent.parent
PASSPORT = REPO / "shared/contracts/passport"
LINT = REPO / "scripts/check_claim_audit_consistency.py"

SCHEMA_PATHS: dict[str, Path] = {
    "claim_audit_result": PASSPORT / "claim_audit_result.schema.json",
    "claim_intent_manifest": PASSPORT / "claim_intent_manifest.schema.json",
    "uncited_assertion": PASSPORT / "uncited_assertion.schema.json",
    "claim_drift": PASSPORT / "claim_drift.schema.json",
    "constraint_violation": PASSPORT / "constraint_violation.schema.json",
    "uncited_audit_failure": PASSPORT / "uncited_audit_failure.schema.json",
}



MANIFEST_ID = "M-2026-05-15T10:00:00Z-a1b2"
MANIFEST_ID_OTHER = "M-2026-05-15T10:05:00Z-c3d4"
SENTINEL_MANIFEST_ID = "M-0000-00-00T00:00:00Z-0000"
AUDIT_RUN_ID = "2026-05-15T10:10:00Z-9f8e"


def supported_entry() -> dict[str, Any]:
    return {
        "claim_id": "C-001",
        "scoped_manifest_id": MANIFEST_ID,
        "claim_text": "Sample preprints accounted for 67% of corpus.",
        "ref_slug": "smith2024preprints",
        "anchor_kind": "page",
        "anchor_value": "12",
        "judgment": "SUPPORTED",
        "audit_status": "completed",
        "defect_stage": None,
        "rationale": "The cited page reports the 67% figure verbatim.",
        "judge_model": "gpt-5.5-xhigh",
        "judge_run_at": "2026-05-15T10:11:00Z",
        "ref_retrieval_method": "api",
        "audit_run_id": AUDIT_RUN_ID,
    }


def manifest_entry(
    manifest_id: str = MANIFEST_ID,
    *,
    emitted_by: str = "synthesis_agent",
    claims: list[dict[str, Any]] | None = None,
    mncs: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "manifest_version": "1.0",
        "manifest_id": manifest_id,
        "emitted_by": emitted_by,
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


def uncited_assertion_entry() -> dict[str, Any]:
    return {
        "finding_id": "UA-001",
        "sentence_text": "Half of all submissions showed positive results.",
        "section_path": "3. Results > 3.1 Overview",
        "trigger_tokens": ["50%", "showed"],
        "detected_at": "2026-05-15T10:12:00Z",
        "rule_version": "D4-c-v1",
    }


def claim_drift_entry(*, drift_kind: str = "EMITTED_NOT_INTENDED") -> dict[str, Any]:
    base: dict[str, Any] = {
        "finding_id": "CD-001",
        "drift_kind": drift_kind,
        "claim_text": "Drifted prose sentence the writer added without manifesting.",
        "detected_at": "2026-05-15T10:13:00Z",
        "rule_version": "D4-a-v1",
    }
    if drift_kind == "EMITTED_NOT_INTENDED":
        base["section_path"] = "4. Discussion > 4.2 Implications"
        base["manifest_claim_id"] = None
        base["scoped_manifest_id"] = None
    else:
        base["manifest_claim_id"] = "C-001"
        base["scoped_manifest_id"] = MANIFEST_ID
    return base


def constraint_violation_entry(
    *,
    constraint_id: str = "MNC-1",
    manifest_claim_id: str | None = None,
) -> dict[str, Any]:
    return {
        "finding_id": "CV-001",
        "claim_text": "We observed causality between A and B.",
        "section_path": "4. Discussion > 4.3 Limitations",
        "violated_constraint_id": constraint_id,
        "scoped_manifest_id": MANIFEST_ID,
        "manifest_claim_id": manifest_claim_id,
        "judge_verdict": "VIOLATED",
        "rationale": "The MNC bars causal language without RCT evidence.",
        "judge_model": "gpt-5.5-xhigh",
        "judge_run_at": "2026-05-15T10:14:00Z",
        "rule_version": "D4-a-v1",
    }


def sampling_summary_entry(
    *,
    total: int = 150,
    cap: int = 100,
) -> dict[str, Any]:
    audited = list(range(0, total, max(1, total // cap)))[:cap]
    return {
        "audit_run_id": AUDIT_RUN_ID,
        "max_claims_per_paper": cap,
        "total_citation_count": total,
        "audited_count": len(audited),
        "audited_indices": audited,
        "sampling_strategy": "stratified_buckets_v1",
        "emitted_at": "2026-05-15T10:15:00Z",
    }


def uncited_audit_failure_entry(
    *,
    finding_id: str = "UAF-001",
    fault_class: str = "judge_timeout",
    manifest_claim_id: str | None = None,
) -> dict[str, Any]:
    return {
        "finding_id": finding_id,
        "claim_text": "We observed causality between A and B.",
        "section_path": "4. Discussion > 4.3 Limitations",
        "scoped_manifest_id": MANIFEST_ID,
        "manifest_claim_id": manifest_claim_id,
        "fault_class": fault_class,
        "rationale": f"{fault_class}: judge invocation failed after 30s",
        "judge_model": "gpt-5.5-xhigh",
        "judge_run_at": "2026-05-15T10:14:00Z",
        "rule_version": "D4-c-v1-uaf-v1",
    }


def build_passport(
    *,
    manifests: list[dict[str, Any]] | None = None,
    results: list[dict[str, Any]] | None = None,
    uncited: list[dict[str, Any]] | None = None,
    drifts: list[dict[str, Any]] | None = None,
    violations: list[dict[str, Any]] | None = None,
    samplings: list[dict[str, Any]] | None = None,
    uaf: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "claim_intent_manifests": manifests if manifests is not None else [manifest_entry()],
        "claim_audit_results": results or [],
        "uncited_assertions": uncited or [],
        "claim_drifts": drifts or [],
        "constraint_violations": violations or [],
        "audit_sampling_summaries": samplings or [],
        "uncited_audit_failures": uaf or [],
    }


def write_passport(tmp: Path, body: dict[str, Any]) -> Path:
    path = tmp / "passport.json"
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def run_lint(passport: Path) -> tuple[int, str, str]:
    proc = run_script(
        LINT,
        "--passport",
        str(passport),
        extra_env={"PYTHONPATH": str(REPO)},
    )
    return proc.returncode, proc.stdout, proc.stderr



class TS1ValidMinimalEntry(unittest.TestCase):

    def test_supported_entry_validates(self) -> None:
        schema = load_json_schema(SCHEMA_PATHS["claim_audit_result"])
        validator = build_schema_validator(schema)
        errors = list(validator.iter_errors(supported_entry()))
        self.assertEqual(errors, [], msg=f"unexpected validation errors: {errors}")

    def test_all_five_schemas_parse_as_draft_2020_12(self) -> None:
        for name, path in SCHEMA_PATHS.items():
            with self.subTest(schema=name):
                load_json_schema(path)

    def test_subclaim_breakdown_optional_field_validates(self) -> None:
        schema = load_json_schema(SCHEMA_PATHS["claim_audit_result"])
        validator = build_schema_validator(schema)
        entry = supported_entry()
        entry["judgment"] = "UNSUPPORTED"
        entry["defect_stage"] = "source_description"
        entry["sub_claim_breakdown"] = [
            {
                "sub_claim_text": "n-values are reported",
                "sub_verdict": "SUPPORTED",
                "evidence_pointer": "p.4 Table 1",
            },
            {
                "sub_claim_text": "reporting is consistent across models",
                "sub_verdict": "UNSUPPORTED",
                "evidence_pointer": None,
            },
        ]
        errors = list(validator.iter_errors(entry))
        self.assertEqual(errors, [], msg=f"unexpected validation errors: {errors}")

    def test_subclaim_breakdown_rejects_unknown_subfield(self) -> None:
        schema = load_json_schema(SCHEMA_PATHS["claim_audit_result"])
        validator = build_schema_validator(schema)
        entry = supported_entry()
        entry["judgment"] = "UNSUPPORTED"
        entry["defect_stage"] = "source_description"
        entry["sub_claim_breakdown"] = [
            {"sub_claim_text": "x", "sub_verdict": "SUPPORTED", "bogus": 1},
            {"sub_claim_text": "y", "sub_verdict": "UNSUPPORTED"},
        ]
        errors = list(validator.iter_errors(entry))
        self.assertNotEqual(errors, [], msg="expected unknown subfield to be rejected")
        self.assertTrue(
            any(e.validator == "additionalProperties" for e in errors),
            msg=f"expected an additionalProperties error, got: {[e.validator for e in errors]}",
        )



class _LintTestBase(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile

        self._tmp_obj = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_obj.cleanup)
        self.tmp = Path(self._tmp_obj.name)

    def assertLintFinds(
        self,
        passport_body: dict[str, Any],
        *,
        invariant: str,
        msg: str | None = None,
    ) -> tuple[int, str]:
        path = write_passport(self.tmp, passport_body)
        code, out, err = run_lint(path)
        full_msg = (
            f"\nexpected lint to flag {invariant}\n"
            f"--- exit={code} ---\nstdout:\n{out}\nstderr:\n{err}\n"
        )
        self.assertEqual(code, 1, msg=full_msg)
        self.assertIn(invariant, out, msg=full_msg)
        return code, out

    def assertLintClean(
        self,
        passport_body: dict[str, Any],
        *,
        msg: str | None = None,
    ) -> None:
        path = write_passport(self.tmp, passport_body)
        code, out, err = run_lint(path)
        self.assertEqual(
            code,
            0,
            msg=(msg or "")
            + f"\nexpected lint clean\nexit={code}\nstdout:\n{out}\nstderr:\n{err}\n",
        )



class TS2ClaimAuditInvariants(_LintTestBase):

    def test_inv_baseline_positive(self) -> None:
        self.assertLintClean(build_passport(results=[supported_entry()]))

    def test_inv_1_supported_with_non_null_defect(self) -> None:
        e = supported_entry()
        e["defect_stage"] = "source_description"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-1")

    def test_inv_2_unsupported_with_null_defect(self) -> None:
        e = supported_entry()
        e["judgment"] = "UNSUPPORTED"
        e["defect_stage"] = None
        e["rationale"] = "Mismatch found in source description."
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-2")

    def test_inv_3_ambiguous_with_disallowed_defect(self) -> None:
        e = supported_entry()
        e["judgment"] = "AMBIGUOUS"
        e["defect_stage"] = "metadata"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-3")

    def test_inv_4_retrieval_failed_inconclusive_wrong_defect(self) -> None:
        e = supported_entry()
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "inconclusive"
        e["defect_stage"] = "retrieval_existence"
        e["ref_retrieval_method"] = "failed"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-4")

    def test_inv_5_retrieval_failed_completed_wrong_defect(self) -> None:
        e = supported_entry()
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "completed"
        e["defect_stage"] = "source_description"
        e["ref_retrieval_method"] = "not_found"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-5")

    def test_inv_6_anchor_none_without_rationale_prefix(self) -> None:
        e = supported_entry()
        e["anchor_kind"] = "none"
        e["anchor_value"] = ""
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "inconclusive"
        e["defect_stage"] = "not_applicable"
        e["ref_retrieval_method"] = "not_attempted"
        e["rationale"] = "anchor missing for this claim"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-6")

    def test_inv_6_anchor_none_with_non_empty_anchor_value(self) -> None:
        e = supported_entry()
        e["anchor_kind"] = "none"
        e["anchor_value"] = "123"
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "inconclusive"
        e["defect_stage"] = "not_applicable"
        e["ref_retrieval_method"] = "not_attempted"
        e["rationale"] = (
            "v3.7.3 R-L3-1-A violation: cited claim C-001 carries anchor=none; "
            "v3.7.3 finalizer should have gate-refused upstream."
        )
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-6")

    def test_inv_7_constraint_violation_without_violated_id(self) -> None:
        e = supported_entry()
        e["judgment"] = "UNSUPPORTED"
        e["defect_stage"] = "negative_constraint_violation"
        e["rationale"] = "Violated declared negative constraint."
        e["violated_constraint_id"] = None
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-7")

    def test_inv_8_constraint_violation_wrong_judgment(self) -> None:
        e = supported_entry()
        e["judgment"] = "AMBIGUOUS"
        e["defect_stage"] = "negative_constraint_violation"
        e["violated_constraint_id"] = "MNC-1"
        e["rationale"] = "Ambiguous violation of MNC-1."
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-8")

    def test_inv_9_dispute_on_not_applicable(self) -> None:
        e = supported_entry()
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "inconclusive"
        e["defect_stage"] = "not_applicable"
        e["ref_retrieval_method"] = "failed"
        e["rationale"] = "Paywalled."
        e["upstream_dispute"] = "Author disputes this paywall classification."
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-9")

    def test_inv_10_failed_method_wrong_state(self) -> None:
        e = supported_entry()
        e["ref_retrieval_method"] = "failed"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-10")

    def test_inv_11_not_attempted_without_anchor_none(self) -> None:
        e = supported_entry()
        e["ref_retrieval_method"] = "not_attempted"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-11")

    def test_inv_12_not_found_wrong_state(self) -> None:
        e = supported_entry()
        e["ref_retrieval_method"] = "not_found"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-12")

    def test_inv_13_metadata_wrong_method(self) -> None:
        e = supported_entry()
        e["judgment"] = "UNSUPPORTED"
        e["defect_stage"] = "metadata"
        e["rationale"] = "Author/year mismatch."
        e["ref_retrieval_method"] = "failed"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-13")

    def test_inv_14_audit_tool_failure_without_fault_class_prefix(self) -> None:
        e = supported_entry()
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "inconclusive"
        e["defect_stage"] = "not_applicable"
        e["ref_retrieval_method"] = "audit_tool_failure"
        e["rationale"] = "Something went wrong."
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-14")

    def test_inv_15_dangling_scoped_manifest_id(self) -> None:
        e = supported_entry()
        e["scoped_manifest_id"] = "M-2099-01-01T00:00:00Z-dead"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-15")

    def test_inv_15_sentinel_manifest_permitted(self) -> None:
        e = supported_entry()
        e["scoped_manifest_id"] = SENTINEL_MANIFEST_ID
        passport = build_passport(manifests=[], results=[e])
        self.assertLintClean(
            passport,
            msg="sentinel scoped_manifest_id must be accepted in MANIFEST-MISSING fallback",
        )

    def test_inv_16_empty_anchor_value_with_non_none_kind(self) -> None:
        e = supported_entry()
        e["anchor_value"] = "   "
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-16")

    def test_inv_16_url_encoded_whitespace_does_not_bypass(self) -> None:
        e = supported_entry()
        e["anchor_value"] = "%20%20%09"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-16")

    def test_inv_16_url_encoded_non_whitespace_passes(self) -> None:
        e = supported_entry()
        e["anchor_kind"] = "quote"
        e["anchor_value"] = "ten%20cited%20words"
        self.assertLintClean(build_passport(results=[e]))

    def test_inv_17_constraint_id_inner_hyphen_form(self) -> None:
        manifest = manifest_entry(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Causal claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {
                            "constraint_id": "NC-C-001-1",
                            "rule": "Must not claim causality without RCT.",
                        }
                    ],
                }
            ],
        )
        passport = build_passport(manifests=[manifest], results=[])
        self.assertLintFinds(passport, invariant="INV-17")

    def test_inv_18_inconclusive_not_applicable_wrong_method(self) -> None:
        e = supported_entry()
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "inconclusive"
        e["defect_stage"] = "not_applicable"
        e["ref_retrieval_method"] = "api"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-18")

    def _partial_entry(self) -> dict[str, Any]:
        e = supported_entry()
        e["judgment"] = "UNSUPPORTED"
        e["audit_status"] = "completed"
        e["defect_stage"] = "source_description"
        e["sub_claim_breakdown"] = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED"},
            {"sub_claim_text": "b", "sub_verdict": "UNSUPPORTED"},
        ]
        return e

    def test_inv_19_valid_partial_breakdown_passes(self) -> None:
        self.assertLintClean(build_passport(results=[self._partial_entry()]))

    def test_inv_19_breakdown_on_supported_row_flagged(self) -> None:
        e = supported_entry()
        e["sub_claim_breakdown"] = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED"},
            {"sub_claim_text": "b", "sub_verdict": "UNSUPPORTED"},
        ]
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-19")

    def test_inv_19_breakdown_wrong_defect_stage_flagged(self) -> None:
        e = self._partial_entry()
        e["defect_stage"] = "synthesis_overclaim"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-19")

    def test_inv_19_all_unsupported_breakdown_flagged(self) -> None:
        e = self._partial_entry()
        e["sub_claim_breakdown"] = [
            {"sub_claim_text": "a", "sub_verdict": "UNSUPPORTED"},
            {"sub_claim_text": "b", "sub_verdict": "UNSUPPORTED"},
        ]
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-19")

    def test_inv_19_all_supported_breakdown_flagged(self) -> None:
        e = self._partial_entry()
        e["sub_claim_breakdown"] = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED"},
            {"sub_claim_text": "b", "sub_verdict": "SUPPORTED"},
        ]
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-19")

    def test_inv_19_single_item_breakdown_flagged(self) -> None:
        e = self._partial_entry()
        e["sub_claim_breakdown"] = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED"},
        ]
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-19")

    def test_inv_19_breakdown_on_ambiguous_row_flagged(self) -> None:
        e = self._partial_entry()
        e["judgment"] = "AMBIGUOUS"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-19")

    def test_inv_19_missing_sub_verdict_not_counted_as_non_supported(self) -> None:
        e = self._partial_entry()
        e["sub_claim_breakdown"] = [
            {"sub_claim_text": "a", "sub_verdict": "SUPPORTED"},
            {"sub_claim_text": "b"},
        ]
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-19")



class TS3AnchorNoneInv6(_LintTestBase):

    def _none_entry(self) -> dict[str, Any]:
        e = supported_entry()
        e["anchor_kind"] = "none"
        e["anchor_value"] = ""
        e["judgment"] = "RETRIEVAL_FAILED"
        e["audit_status"] = "inconclusive"
        e["defect_stage"] = "not_applicable"
        e["ref_retrieval_method"] = "not_attempted"
        e["rationale"] = "v3.7.3 R-L3-1-A violation: no anchor on cited claim."
        return e

    def test_anchor_none_positive_baseline(self) -> None:
        self.assertLintClean(build_passport(results=[self._none_entry()]))

    def test_anchor_none_missing_rationale_prefix(self) -> None:
        e = self._none_entry()
        e["rationale"] = "anchor missing"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-6")

    def test_anchor_none_wrong_retrieval_method(self) -> None:
        e = self._none_entry()
        e["ref_retrieval_method"] = "failed"
        self.assertLintFinds(build_passport(results=[e]), invariant="INV-6")



class TS4ManifestInv1(_LintTestBase):

    def test_duplicate_claim_id_within_one_manifest_rejected(self) -> None:
        manifest = manifest_entry(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "First claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                },
                {
                    "claim_id": "C-001",
                    "claim_text": "Second collision.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                },
            ],
        )
        self.assertLintFinds(
            build_passport(manifests=[manifest]),
            invariant="M-INV-1",
        )

    def test_cross_manifest_claim_id_collision_permitted(self) -> None:
        manifest_a = manifest_entry(manifest_id=MANIFEST_ID)
        manifest_b = manifest_entry(
            manifest_id=MANIFEST_ID_OTHER,
            emitted_by="draft_writer_agent",
        )
        self.assertLintClean(
            build_passport(manifests=[manifest_a, manifest_b]),
            msg="cross-manifest C-001 collision MUST be permitted (joinable pair)",
        )

    def test_m_inv_4_duplicate_manifest_id_across_passport_rejected(self) -> None:
        manifest_a = manifest_entry(manifest_id=MANIFEST_ID)
        manifest_b = manifest_entry(
            manifest_id=MANIFEST_ID,
            emitted_by="draft_writer_agent",
        )
        self.assertLintFinds(
            build_passport(manifests=[manifest_a, manifest_b]),
            invariant="M-INV-4",
        )



class TS5ManifestInv2(_LintTestBase):

    def test_dangling_claim_level_nc(self) -> None:
        manifest = manifest_entry(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "First claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {
                            "constraint_id": "NC-C002-1",
                            "rule": "Mismatched parent.",
                        }
                    ],
                }
            ],
        )
        self.assertLintFinds(
            build_passport(manifests=[manifest]),
            invariant="M-INV-2",
        )



class TS6ManifestInv3(_LintTestBase):

    def test_claim_level_nc_collides_with_mnc_id(self) -> None:
        manifest = manifest_entry(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Causal claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {
                            "constraint_id": "MNC-1",
                            "rule": "Trying to override.",
                        }
                    ],
                }
            ],
            mncs=[
                {
                    "constraint_id": "MNC-1",
                    "rule": "Must not claim causality.",
                }
            ],
        )
        self.assertLintFinds(
            build_passport(manifests=[manifest]),
            invariant="M-INV-3",
        )



class TS7UncitedAssertionInvariants(_LintTestBase):

    def test_u_baseline_positive(self) -> None:
        self.assertLintClean(build_passport(uncited=[uncited_assertion_entry()]))

    def test_u_inv_1_duplicate_finding_id(self) -> None:
        a = uncited_assertion_entry()
        b = uncited_assertion_entry()
        self.assertLintFinds(
            build_passport(uncited=[a, b]),
            invariant="U-INV-1",
        )

    def test_u_inv_2_empty_trigger_tokens(self) -> None:
        e = uncited_assertion_entry()
        e["trigger_tokens"] = []
        self.assertLintFinds(
            build_passport(uncited=[e]),
            invariant="U-INV-2",
        )

    def test_u_inv_3_wrong_rule_version(self) -> None:
        e = uncited_assertion_entry()
        e["rule_version"] = "D4-c-v0"
        self.assertLintFinds(
            build_passport(uncited=[e]),
            invariant="U-INV-3",
        )

    def test_u_inv_4_orphan_manifest_pointer(self) -> None:
        e = uncited_assertion_entry()
        e["manifest_claim_id"] = "C-999"
        e["scoped_manifest_id"] = MANIFEST_ID
        self.assertLintFinds(
            build_passport(uncited=[e]),
            invariant="U-INV-4",
        )

    def test_u_inv_4_null_manifest_id_with_set_claim_id(self) -> None:
        e = uncited_assertion_entry()
        e["manifest_claim_id"] = "C-001"
        e["scoped_manifest_id"] = None
        self.assertLintFinds(
            build_passport(uncited=[e]),
            invariant="U-INV-4",
        )



class TS8AllowedMatrix(_LintTestBase):

    ALLOWED_ROWS = [
        ("SUPPORTED", "completed", None, {"ref_retrieval_method": "api"}),
        ("AMBIGUOUS", "completed", "source_description", {"ref_retrieval_method": "api"}),
        ("AMBIGUOUS", "completed", "citation_anchor", {"ref_retrieval_method": "api"}),
        ("AMBIGUOUS", "completed", "synthesis_overclaim", {"ref_retrieval_method": "api"}),
        ("AMBIGUOUS", "completed", None, {"ref_retrieval_method": "api"}),
        ("UNSUPPORTED", "completed", "source_description", {"ref_retrieval_method": "api"}),
        ("UNSUPPORTED", "completed", "metadata", {"ref_retrieval_method": "api"}),
        ("UNSUPPORTED", "completed", "citation_anchor", {"ref_retrieval_method": "api"}),
        ("UNSUPPORTED", "completed", "synthesis_overclaim", {"ref_retrieval_method": "api"}),
        (
            "UNSUPPORTED",
            "completed",
            "negative_constraint_violation",
            {
                "ref_retrieval_method": "api",
                "violated_constraint_id": "MNC-1",
            },
        ),
        (
            "RETRIEVAL_FAILED",
            "completed",
            "retrieval_existence",
            {"ref_retrieval_method": "not_found"},
        ),
        (
            "RETRIEVAL_FAILED",
            "inconclusive",
            "not_applicable",
            {"ref_retrieval_method": "failed"},
        ),
    ]

    DISALLOWED_ROWS = [
        (
            "SUPPORTED",
            "completed",
            "source_description",
            {"ref_retrieval_method": "api"},
            "INV-1",
        ),
        (
            "UNSUPPORTED",
            "completed",
            None,
            {"ref_retrieval_method": "api"},
            "INV-2",
        ),
        (
            "RETRIEVAL_FAILED",
            "completed",
            "not_applicable",
            {"ref_retrieval_method": "api"},
            "matrix",
        ),
        (
            "SUPPORTED",
            "inconclusive",
            None,
            {"ref_retrieval_method": "api"},
            "matrix",
        ),
        (
            "AMBIGUOUS",
            "completed",
            "metadata",
            {"ref_retrieval_method": "api"},
            "INV-3",
        ),
        (
            "AMBIGUOUS",
            "inconclusive",
            None,
            {"ref_retrieval_method": "api"},
            "matrix",
        ),
    ]

    def _build_row(self, j: str, a: str, d: Any, overrides: dict[str, Any]) -> dict[str, Any]:
        e = supported_entry()
        e["judgment"] = j
        e["audit_status"] = a
        e["defect_stage"] = d
        if d == "negative_constraint_violation":
            e["rationale"] = "Violated declared negative constraint."
        elif d == "retrieval_existence":
            e["rationale"] = "Reference does not exist."
        elif d == "not_applicable":
            e["rationale"] = "Paywall — full text not retrievable."
        elif d is not None:
            e["rationale"] = f"Defect at {d}."
        e.update(overrides)
        return e

    def test_every_allowed_row_passes(self) -> None:
        for j, a, d, overrides in self.ALLOWED_ROWS:
            with self.subTest(judgment=j, audit_status=a, defect_stage=d):
                e = self._build_row(j, a, d, overrides)
                self.assertLintClean(
                    build_passport(results=[e]),
                    msg=f"row ({j}, {a}, {d}) should pass",
                )

    def test_disallowed_rows_rejected(self) -> None:
        for j, a, d, overrides, invariant in self.DISALLOWED_ROWS:
            with self.subTest(judgment=j, audit_status=a, defect_stage=d):
                e = self._build_row(j, a, d, overrides)
                self.assertLintFinds(
                    build_passport(results=[e]),
                    invariant=invariant,
                )



class TSDDriftInvariants(_LintTestBase):

    def test_d_baseline_emitted_not_intended(self) -> None:
        self.assertLintClean(build_passport(drifts=[claim_drift_entry()]))

    def test_d_baseline_intended_not_emitted(self) -> None:
        drift = claim_drift_entry(drift_kind="INTENDED_NOT_EMITTED")
        self.assertLintClean(build_passport(drifts=[drift]))

    def test_d_inv_1_duplicate_finding_id(self) -> None:
        a = claim_drift_entry()
        b = claim_drift_entry()
        self.assertLintFinds(build_passport(drifts=[a, b]), invariant="D-INV-1")

    def test_d_inv_2_intended_not_emitted_missing_manifest_pointer(self) -> None:
        drift = claim_drift_entry(drift_kind="INTENDED_NOT_EMITTED")
        drift["manifest_claim_id"] = None
        drift["scoped_manifest_id"] = None
        self.assertLintFinds(build_passport(drifts=[drift]), invariant="D-INV-2")

    def test_d_inv_2_emitted_not_intended_with_manifest_pointer(self) -> None:
        drift = claim_drift_entry(drift_kind="EMITTED_NOT_INTENDED")
        drift["manifest_claim_id"] = "C-001"
        drift["scoped_manifest_id"] = MANIFEST_ID
        self.assertLintFinds(build_passport(drifts=[drift]), invariant="D-INV-2")

    def test_d_inv_2_dangling_intended_not_emitted_pair(self) -> None:
        drift = claim_drift_entry(drift_kind="INTENDED_NOT_EMITTED")
        drift["manifest_claim_id"] = "C-999"
        drift["scoped_manifest_id"] = MANIFEST_ID
        self.assertLintFinds(build_passport(drifts=[drift]), invariant="D-INV-2")

    def test_d_inv_3_wrong_rule_version(self) -> None:
        drift = claim_drift_entry()
        drift["rule_version"] = "D4-a-v0"
        self.assertLintFinds(build_passport(drifts=[drift]), invariant="D-INV-3")

    def test_d_inv_4_uncited_and_drift_collision(self) -> None:
        sentence = "Half of submissions showed positive results."
        uncited = uncited_assertion_entry()
        uncited["sentence_text"] = sentence
        drift = claim_drift_entry()
        drift["claim_text"] = sentence
        self.assertLintFinds(
            build_passport(uncited=[uncited], drifts=[drift]),
            invariant="D-INV-4",
        )



class TSCVConstraintViolationInvariants(_LintTestBase):

    def _manifest_with_mnc_and_nc(self) -> dict[str, Any]:
        return manifest_entry(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Causal claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {
                            "constraint_id": "NC-C001-1",
                            "rule": "No causal language without RCT.",
                        }
                    ],
                }
            ],
            mncs=[{"constraint_id": "MNC-1", "rule": "Global rule."}],
        )

    def test_cv_baseline_mnc_violation(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[constraint_violation_entry()],
        )
        self.assertLintClean(passport)

    def test_cv_baseline_nc_violation(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[
                constraint_violation_entry(
                    constraint_id="NC-C001-1",
                    manifest_claim_id="C-001",
                )
            ],
        )
        self.assertLintClean(passport)

    def test_cv_inv_1_duplicate_finding_id(self) -> None:
        a = constraint_violation_entry()
        b = constraint_violation_entry()
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[a, b],
        )
        self.assertLintFinds(passport, invariant="CV-INV-1")

    def test_cv_inv_2_dangling_mnc(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[constraint_violation_entry(constraint_id="MNC-99")],
        )
        self.assertLintFinds(passport, invariant="CV-INV-2")

    def test_cv_inv_2_dangling_nc(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[
                constraint_violation_entry(
                    constraint_id="NC-C999-1",
                    manifest_claim_id="C-999",
                )
            ],
        )
        self.assertLintFinds(passport, invariant="CV-INV-2")

    def test_cv_inv_3_mnc_with_set_manifest_claim_id(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[
                constraint_violation_entry(
                    constraint_id="MNC-1",
                    manifest_claim_id="C-001",
                )
            ],
        )
        self.assertLintFinds(passport, invariant="CV-INV-3")

    def test_cv_inv_3_nc_polarity_mismatch(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[
                constraint_violation_entry(
                    constraint_id="NC-C001-1",
                    manifest_claim_id="C-002",
                )
            ],
        )
        self.assertLintFinds(passport, invariant="CV-INV-3")

    def test_cv_inv_4_duplicate_per_constraint(self) -> None:
        a = constraint_violation_entry()
        b = constraint_violation_entry()
        b["finding_id"] = "CV-002"
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[a, b],
        )
        self.assertLintFinds(passport, invariant="CV-INV-4")




class TSCVDedupeManifestScope(_LintTestBase):

    def _two_manifests_with_colliding_mnc(self) -> list[dict[str, Any]]:
        return [
            manifest_entry(
                manifest_id=MANIFEST_ID,
                mncs=[{"constraint_id": "MNC-1", "rule": "No comparative claim."}],
            ),
            manifest_entry(
                manifest_id=MANIFEST_ID_OTHER,
                mncs=[{"constraint_id": "MNC-1", "rule": "No temporal claim."}],
            ),
        ]

    def test_same_constraint_id_across_manifests_not_deduped(self) -> None:
        a = constraint_violation_entry(constraint_id="MNC-1")
        a["scoped_manifest_id"] = MANIFEST_ID
        b = constraint_violation_entry(constraint_id="MNC-1")
        b["finding_id"] = "CV-002"
        b["scoped_manifest_id"] = MANIFEST_ID_OTHER
        passport = build_passport(
            manifests=self._two_manifests_with_colliding_mnc(),
            violations=[a, b],
        )
        self.assertLintClean(passport)

    def test_same_constraint_id_same_manifest_still_deduped(self) -> None:
        a = constraint_violation_entry(constraint_id="MNC-1")
        b = constraint_violation_entry(constraint_id="MNC-1")
        b["finding_id"] = "CV-002"
        passport = build_passport(
            manifests=[self._two_manifests_with_colliding_mnc()[0]],
            violations=[a, b],
        )
        self.assertLintFinds(passport, invariant="CV-INV-4")



class TSSamplingInvariants(_LintTestBase):

    def test_s_baseline(self) -> None:
        self.assertLintClean(build_passport(samplings=[sampling_summary_entry()]))

    def test_s_inv_1_count_vs_indices_mismatch(self) -> None:
        e = sampling_summary_entry()
        e["audited_count"] = e["audited_count"] - 1
        self.assertLintFinds(build_passport(samplings=[e]), invariant="S-INV-1")

    def test_s_inv_2_count_exceeds_cap(self) -> None:
        e = sampling_summary_entry(total=50, cap=10)
        e["audited_count"] = 20
        e["audited_indices"] = list(range(20))
        self.assertLintFinds(build_passport(samplings=[e]), invariant="S-INV-2")

    def test_s_inv_2_count_exceeds_total(self) -> None:
        e = sampling_summary_entry(total=10, cap=100)
        e["audited_count"] = 20
        e["audited_indices"] = list(range(20))
        self.assertLintFinds(build_passport(samplings=[e]), invariant="S-INV-2")

    def test_s_inv_4_non_ascending_indices(self) -> None:
        e = sampling_summary_entry(total=20, cap=10)
        e["audited_indices"] = [5, 3, 7, 9, 11, 13, 15, 17, 19, 2]
        e["audited_count"] = 10
        self.assertLintFinds(build_passport(samplings=[e]), invariant="S-INV-4")

    def test_s_inv_4_duplicate_indices(self) -> None:
        e = sampling_summary_entry(total=20, cap=10)
        e["audited_indices"] = [0, 1, 1, 3, 4, 5, 6, 7, 8, 9]
        e["audited_count"] = 10
        self.assertLintFinds(build_passport(samplings=[e]), invariant="S-INV-4")




class TSUAFUncitedAuditFailureInvariants(_LintTestBase):

    def _manifest_with_mnc_and_nc(self) -> dict[str, Any]:
        return manifest_entry(
            claims=[
                {
                    "claim_id": "C-001",
                    "claim_text": "Causal claim.",
                    "intended_evidence_kind": "empirical",
                    "planned_refs": [],
                    "negative_constraints": [
                        {
                            "constraint_id": "NC-C001-1",
                            "rule": "No causal language without RCT.",
                        }
                    ],
                }
            ],
            mncs=[{"constraint_id": "MNC-1", "rule": "Global rule."}],
        )

    def test_uaf_schema_valid_minimal_entry(self) -> None:
        schema = load_json_schema(SCHEMA_PATHS["uncited_audit_failure"])
        validator = build_schema_validator(schema)
        errors = list(validator.iter_errors(uncited_audit_failure_entry()))
        self.assertEqual(errors, [], msg=f"unexpected validation errors: {errors}")

    def test_uaf_schema_fault_class_enum_matches_constants(self) -> None:
        from scripts._claim_audit_constants import INV14_FAULT_CLASS_TAGS

        schema = load_json_schema(SCHEMA_PATHS["uncited_audit_failure"])
        schema_enum = set(schema["properties"]["fault_class"]["enum"])
        constants_set = set(INV14_FAULT_CLASS_TAGS)
        self.assertEqual(
            schema_enum,
            constants_set,
            msg=(
                "uncited_audit_failure.schema.json `fault_class` enum drifted "
                "from INV14_FAULT_CLASS_TAGS. Either align the schema with the "
                "python constant, or if intentionally extending the taxonomy "
                "bump `rule_version` (e.g., D4-c-v1-uaf-v2) and document the "
                "ramp in spec §3.6."
            ),
        )

    def test_uaf_schema_rejects_missing_fault_class(self) -> None:
        schema = load_json_schema(SCHEMA_PATHS["uncited_audit_failure"])
        validator = build_schema_validator(schema)
        e = uncited_audit_failure_entry()
        del e["fault_class"]
        errors = list(validator.iter_errors(e))
        self.assertNotEqual(errors, [], msg="missing fault_class must fail schema validation")

    def test_uaf_schema_rejects_unknown_fault_class(self) -> None:
        schema = load_json_schema(SCHEMA_PATHS["uncited_audit_failure"])
        validator = build_schema_validator(schema)
        e = uncited_audit_failure_entry()
        e["fault_class"] = "made_up_class"
        errors = list(validator.iter_errors(e))
        self.assertNotEqual(errors, [], msg="unknown fault_class must fail schema validation")

    def test_uaf_baseline_mnc_failure(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[uncited_audit_failure_entry()],
        )
        self.assertLintClean(passport)

    def test_uaf_baseline_nc_failure(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[uncited_audit_failure_entry(manifest_claim_id="C-001")],
        )
        self.assertLintClean(passport)

    def test_uaf_inv_1_duplicate_finding_id(self) -> None:
        a = uncited_audit_failure_entry()
        b = uncited_audit_failure_entry()
        b["claim_text"] = "Different text so UAF-INV-4 dedup does not fire."
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[a, b],
        )
        self.assertLintFinds(passport, invariant="UAF-INV-1")

    def test_uaf_inv_2_dangling_manifest_id(self) -> None:
        e = uncited_audit_failure_entry()
        e["scoped_manifest_id"] = SENTINEL_MANIFEST_ID
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[e],
        )
        self.assertLintFinds(passport, invariant="UAF-INV-2")

    def test_uaf_inv_3_dangling_claim_id(self) -> None:
        e = uncited_audit_failure_entry(manifest_claim_id="C-999")
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[e],
        )
        self.assertLintFinds(passport, invariant="UAF-INV-3")

    def test_uaf_inv_3_null_claim_id_allowed_when_mnc_only(self) -> None:
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[uncited_audit_failure_entry(manifest_claim_id=None)],
        )
        self.assertLintClean(passport)

    def test_uaf_inv_4_same_sentence_same_manifest_dup(self) -> None:
        a = uncited_audit_failure_entry()
        b = uncited_audit_failure_entry(finding_id="UAF-002")
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[a, b],
        )
        self.assertLintFinds(passport, invariant="UAF-INV-4")

    def test_uaf_inv_4_same_sentence_different_manifests_not_deduped(self) -> None:
        other_manifest = manifest_entry(
            manifest_id=MANIFEST_ID_OTHER,
            mncs=[{"constraint_id": "MNC-1", "rule": "Different rule."}],
        )
        a = uncited_audit_failure_entry()
        a["scoped_manifest_id"] = MANIFEST_ID
        b = uncited_audit_failure_entry(finding_id="UAF-002")
        b["scoped_manifest_id"] = MANIFEST_ID_OTHER
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc(), other_manifest],
            uaf=[a, b],
        )
        self.assertLintClean(passport)

    def test_uaf_inv_5_rationale_missing_fault_prefix(self) -> None:
        e = uncited_audit_failure_entry()
        e["rationale"] = "Some narrative without the fault_class prefix"
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[e],
        )
        self.assertLintFinds(passport, invariant="UAF-INV-5")

    def test_uaf_inv_5_rationale_wrong_fault_prefix(self) -> None:
        e = uncited_audit_failure_entry(fault_class="judge_timeout")
        e["rationale"] = "judge_api_error: wrong tag for this row"
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[e],
        )
        self.assertLintFinds(passport, invariant="UAF-INV-5")

    def test_uaf_cross_aggregate_exclusive_with_cv(self) -> None:
        cv = constraint_violation_entry()
        uaf = uncited_audit_failure_entry()
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            violations=[cv],
            uaf=[uaf],
        )
        self.assertLintFinds(passport, invariant="UAF-INV-6")

    def test_uaf_malformed_manifest_claim_id_does_not_crash_lint(self) -> None:
        e = uncited_audit_failure_entry()
        e["manifest_claim_id"] = ["unhashable", "list", "as", "claim_id"]
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[e],
        )
        path = write_passport(self.tmp, passport)
        code, _, err = run_lint(path)
        self.assertEqual(
            code,
            1,
            msg=f"expected clean lint failure on malformed manifest_claim_id, got exit={code}\nstderr:\n{err}",
        )
        self.assertNotIn(
            "Traceback",
            err,
            msg="lint MUST NOT crash with a traceback on malformed manifest_claim_id (Codex R2 P2-2)",
        )

    def test_uaf_malformed_rationale_does_not_crash_lint(self) -> None:
        e = uncited_audit_failure_entry()
        e["rationale"] = ["unhashable", "rationale"]
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uaf=[e],
        )
        path = write_passport(self.tmp, passport)
        code, _, err = run_lint(path)
        self.assertEqual(
            code,
            1,
            msg=f"expected clean lint failure on malformed rationale, got exit={code}\nstderr:\n{err}",
        )
        self.assertNotIn(
            "Traceback",
            err,
            msg="lint MUST NOT crash with a traceback on malformed rationale (Codex R2 P2-3)",
        )

    def test_uaf_coexists_with_uncited_assertion(self) -> None:
        ua = uncited_assertion_entry()
        uaf = uncited_audit_failure_entry()
        passport = build_passport(
            manifests=[self._manifest_with_mnc_and_nc()],
            uncited=[ua],
            uaf=[uaf],
        )
        self.assertLintClean(passport)




class TS9MalformedPassportGuard(_LintTestBase):

    def test_claim_audit_results_with_non_dict_entry(self) -> None:
        body = build_passport()
        body["claim_audit_results"] = ["this should be an object, not a string"]
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(
            code,
            1,
            msg=f"expected clean lint failure on malformed aggregate; got exit={code}\nstderr:\n{err}",
        )
        self.assertNotIn(
            "Traceback",
            err,
            msg=f"lint must not raise — got traceback:\n{err}",
        )
        self.assertIn("schema", out, msg=f"expected schema finding tag in stdout:\n{out}")

    def test_claim_intent_manifests_as_dict_instead_of_list(self) -> None:
        body = build_passport()
        body["claim_intent_manifests"] = {"oops": "should be a list"}
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not raise:\n{err}")
        self.assertIn("schema", out)

    def test_non_object_passport_body_yields_clean_finding(self) -> None:
        for malformed_body in ([], None, 42, "passport"):
            with self.subTest(body=malformed_body):
                path = self.tmp / f"malformed_{type(malformed_body).__name__}.json"
                path.write_text(json.dumps(malformed_body), encoding="utf-8")
                code, out, err = run_lint(path)
                self.assertEqual(
                    code,
                    1,
                    msg=f"expected exit=1 for body={malformed_body!r}; got {code}\nstderr:\n{err}",
                )
                self.assertNotIn(
                    "Traceback",
                    err,
                    msg=f"lint must not raise for body={malformed_body!r}:\n{err}",
                )
                self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")

    def test_falsey_malformed_aggregate_does_not_bypass_schema(self) -> None:
        for malformed in ({}, None, 0, ""):
            with self.subTest(malformed=malformed):
                body = build_passport()
                body["claim_audit_results"] = malformed
                path = write_passport(self.tmp, body)
                code, out, err = run_lint(path)
                self.assertEqual(
                    code,
                    1,
                    msg=f"expected exit=1 for malformed={malformed!r}; got {code}\nstdout:\n{out}\nstderr:\n{err}",
                )
                self.assertIn("schema", out, msg=f"expected schema finding for malformed={malformed!r}:\n{out}")
                self.assertNotIn("Traceback", err, msg=f"lint must not raise for malformed={malformed!r}:\n{err}")


    def test_manifest_claims_as_string_does_not_crash_invariant_walker(self) -> None:
        body = build_passport()
        body["claim_intent_manifests"][0]["claims"] = "should be a list"
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not crash on nested string:\n{err}")
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")

    def test_manifest_claim_with_non_string_claim_id_does_not_crash(self) -> None:
        body = build_passport()
        body["claim_intent_manifests"][0]["claims"][0]["claim_id"] = 42
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not crash on non-string claim_id:\n{err}")
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")

    def test_audited_indices_mixed_types_does_not_crash_sampling_walker(self) -> None:
        body = build_passport()
        body["audit_sampling_summaries"] = [{
            "audit_run_id": AUDIT_RUN_ID,
            "max_claims_per_paper": 10,
            "total_citation_count": 5,
            "audited_count": 2,
            "audited_indices": ["a", 1],
            "sampling_strategy": "stratified_buckets_v1",
            "emitted_at": "2026-05-15T10:15:00Z",
        }]
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not crash on mixed-type indices:\n{err}")
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")


    def test_unhashable_claim_id_does_not_crash_m_inv_1(self) -> None:
        body = build_passport()
        body["claim_intent_manifests"][0]["claims"][0]["claim_id"] = ["bad", "type"]
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not crash on unhashable claim_id:\n{err}")
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")

    def test_unhashable_finding_id_does_not_crash_cv_inv_1(self) -> None:
        body = build_passport()
        body["constraint_violations"] = [
            {
                "finding_id": ["unhashable"],
                "claim_text": "x",
                "section_path": "Results > Findings",
                "violated_constraint_id": "MNC-1",
                "scoped_manifest_id": MANIFEST_ID,
                "manifest_claim_id": None,
                "judge_verdict": "VIOLATED",
                "rationale": "rationale",
                "judge_model": "gpt-5.5-xhigh",
                "judge_run_at": "2026-05-15T10:14:00Z",
                "rule_version": "D4-a-v1",
            }
        ]
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not crash on unhashable finding_id:\n{err}")
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")

    def test_unhashable_mnc_constraint_id_does_not_crash_m_inv_3(self) -> None:
        body = build_passport()
        body["claim_intent_manifests"][0]["manifest_negative_constraints"] = [
            {"constraint_id": ["unhashable"], "rule": "bad"}
        ]
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not crash on unhashable MNC constraint_id:\n{err}")
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")

    def test_non_string_claim_text_does_not_crash_cv_inv_4_dedupe(self) -> None:
        body = build_passport()
        body["constraint_violations"] = [
            {
                "finding_id": "CV-001",
                "claim_text": ["not", "a", "string"],
                "section_path": "Results > Findings",
                "violated_constraint_id": "MNC-1",
                "scoped_manifest_id": MANIFEST_ID,
                "manifest_claim_id": None,
                "judge_verdict": "VIOLATED",
                "rationale": "rationale",
                "judge_model": "gpt-5.5-xhigh",
                "judge_run_at": "2026-05-15T10:14:00Z",
                "rule_version": "D4-a-v1",
            }
        ]
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn("Traceback", err, msg=f"lint must not crash on non-string claim_text:\n{err}")
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")


class TSManifestIdNonStringGuard(_LintTestBase):

    def test_manifest_id_as_list_does_not_crash(self) -> None:
        body = build_passport()
        body["claim_intent_manifests"][0]["manifest_id"] = ["oops"]
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn(
            "Traceback",
            err,
            msg=f"lint must not crash on list manifest_id (unhashable in setdefault):\n{err}",
        )
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")

    def test_manifest_id_as_dict_does_not_crash(self) -> None:
        body = build_passport()
        body["claim_intent_manifests"][0]["manifest_id"] = {"oops": "dict id"}
        path = write_passport(self.tmp, body)
        code, out, err = run_lint(path)
        self.assertEqual(code, 1, msg=f"expected exit=1; got {code}\nstderr:\n{err}")
        self.assertNotIn(
            "Traceback",
            err,
            msg=f"lint must not crash on dict manifest_id (unhashable in setdefault):\n{err}",
        )
        self.assertIn("schema", out, msg=f"expected schema finding:\n{out}")


if __name__ == "__main__":
    unittest.main()
