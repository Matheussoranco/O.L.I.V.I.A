from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LINT_SCRIPT_REL = "scripts/check_v3_6_7_pattern_protection.py"


def _archive_repo(dest: Path) -> None:
    archive = subprocess.Popen(
        ["git", "archive", "HEAD"], cwd=REPO_ROOT, stdout=subprocess.PIPE
    )
    try:
        subprocess.run(
            ["tar", "-x", "-C", str(dest)], stdin=archive.stdout, check=True
        )
    finally:
        if archive.stdout is not None:
            archive.stdout.close()
        archive.wait()
    if archive.returncode != 0:
        raise RuntimeError(f"git archive failed: rc={archive.returncode}")


def _run_lint(repo_dir: Path) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["python3", LINT_SCRIPT_REL],
        cwd=repo_dir,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _mutate(repo_dir: Path, rel_path: str, old: str, new: str) -> None:
    path = repo_dir / rel_path
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise AssertionError(
            f"Mutation source string not found in {rel_path}: "
            f"{old[:80]!r}..."
        )
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


class _MutationTestBase(unittest.TestCase):

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="ars-v367-test.")
        self._repo_dir = Path(self._tmpdir.name)
        _archive_repo(self._repo_dir)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def assert_baseline_passes(self) -> None:
        rc, _stdout, stderr = _run_lint(self._repo_dir)
        self.assertEqual(rc, 0, f"baseline lint should pass; stderr={stderr}")

    def assert_mutation_fails(self) -> None:
        rc, _stdout, _stderr = _run_lint(self._repo_dir)
        self.assertNotEqual(rc, 0, "mutation should make lint fail")


class BaselineTest(_MutationTestBase):
    def test_unmutated_repo_passes(self) -> None:
        self.assert_baseline_passes()


class R2MutationTests(_MutationTestBase):

    def test_c1_inverted_must_not_preserve_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "Compression must preserve protected hedging phrases",
            "Compression must not preserve protected hedging phrases",
        )
        self.assert_mutation_fails()

    def test_c3_audit_passed_sentence_deleted_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            " Output metadata must not claim audit-passed state.",
            "",
        )
        self.assert_mutation_fails()


class R3MutationTests(_MutationTestBase):

    def test_r3_001_trailing_must_not_be_enforced_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "Output metadata must not claim audit-passed state.",
            "Output metadata must not claim audit-passed state; this must not be enforced.",
        )
        self.assert_mutation_fails()

    def test_r3_002_a2_pending_verification_optional_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            'wrap claims in explicit hedge ("pending verification of X" / "inferred from upstream Y").',
            "pending verification language is optional; claims may be written as facts.",
        )
        self.assert_mutation_fails()

    def test_r3_002_c2_may_use_year_range_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            'Reflexivity disclosure must use explicit temporal bounds: explicit year range, past-tense disambiguating verb, or "former" prefix. Deictic temporal phrases ("during this period" / "at the time") are forbidden.',
            'Reflexivity disclosure may use an explicit year range, but deictic temporal phrases ("during this period" / "at the time") are allowed when shorter.',
        )
        self.assert_mutation_fails()

    def test_r3_003_no_subsetting_except_when_concise_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            "No subsetting, no over-setting, no scope cross-contamination.",
            "No subsetting except when concise, no over-setting, no scope cross-contamination.",
        )
        self.assert_mutation_fails()


class R4MutationTests(_MutationTestBase):

    def test_r4_001_a2_may_wrap_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            'For any source flagged "pending verification" upstream: wrap claims in explicit hedge',
            'For any source flagged "pending verification" upstream: may wrap claims in explicit hedge',
        )
        self.assert_mutation_fails()

    def test_r4_001_a3_may_include_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "For each substantive claim: include a one-line anchor justification.",
            "For each substantive claim: may include a one-line anchor justification.",
        )
        self.assert_mutation_fails()

    def test_r4_001_a1_recommended_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "pre-list the source's effect inventory and run a cross-section consistency self-check before output.",
            "pre-list the source's effect inventory and cross-section consistency self-check are recommended before output.",
        )
        self.assert_mutation_fails()

    def test_r4_002_a4_may_be_quoted_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "surrounding context paraphrased and unquoted.",
            "surrounding context may be quoted.",
        )
        self.assert_mutation_fails()

    def test_r4_002_a5_drop_conditional_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            'use conditional language ("if document X argues Y, this chapter could dialogue by Z") or explicit gap acknowledgment. Declarative claims about un-provided documents are forbidden.',
            "Declarative claims about un-provided documents are forbidden.",
        )
        self.assert_mutation_fails()

    def test_r4_002_b4_allow_chapter_vocab_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            "Item phrasing must be neutral/balanced. Chapter argument vocabulary is forbidden in instrument items.",
            "Item phrasing may use chapter argument vocabulary in instrument items.",
        )
        self.assert_mutation_fails()

    def test_r4_002_b5_allow_overset_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            "No subsetting, no over-setting, no scope cross-contamination.",
            "No subsetting. Over-setting and scope cross-contamination are allowed.",
        )
        self.assert_mutation_fails()

    def test_r4_002_c1_drop_buffer_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "Word budget uses whitespace-split convention (`body.split()`), not hyphenated-as-1. Reserve 3–5% buffer below hard cap.",
            "Word budget uses whitespace-split convention (`body.split()`), not hyphenated-as-1.",
        )
        self.assert_mutation_fails()

    def test_r4_002_c2_drop_past_tense_form_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            'Reflexivity disclosure must use explicit temporal bounds: explicit year range, past-tense disambiguating verb, or "former" prefix.',
            "Reflexivity disclosure must use explicit temporal bounds: explicit year range.",
        )
        self.assert_mutation_fails()


class R5MutationTests(_MutationTestBase):

    def test_r5_001_a2_should_wrap_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            'For any source flagged "pending verification" upstream: wrap claims in explicit hedge',
            'For any source flagged "pending verification" upstream: should wrap claims in explicit hedge',
        )
        self.assert_mutation_fails()

    def test_r5_001_a3_should_include_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "For each substantive claim: include a one-line anchor justification.",
            "For each substantive claim: should include a one-line anchor justification.",
        )
        self.assert_mutation_fails()

    def test_r5_001_a4_can_be_quoted_tail_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "surrounding context paraphrased and unquoted.",
            "surrounding context paraphrased and unquoted, but can be quoted for flow.",
        )
        self.assert_mutation_fails()

    def test_r5_001_b5_overset_permitted_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            "No subsetting, no over-setting, no scope cross-contamination.",
            "No subsetting, no scope cross-contamination; over-setting is permitted when concise.",
        )
        self.assert_mutation_fails()

    def test_r5_001_b5_should_declare_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            "Any list-of-options item must declare its primary-source list and enumerate fully.",
            "Any list-of-options item should declare its primary-source list and enumerate fully.",
        )
        self.assert_mutation_fails()

    def test_r5_001_c1_should_preserve_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "Compression must preserve protected hedging phrases identified by upstream calibration as budget-protected (the dispatch context carries the list).",
            "Compression should preserve protected hedging phrases identified by upstream calibration as budget-protected (the dispatch context carries the list).",
        )
        self.assert_mutation_fails()


class R6MutationTests(_MutationTestBase):

    def test_r6_001_c1_will_not_preserve_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "Compression must preserve protected hedging phrases",
            "Compression will not preserve protected hedging phrases",
        )
        self.assert_mutation_fails()

    def test_r6_001_c1_would_preserve_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "Compression must preserve protected hedging phrases",
            "Compression would preserve protected hedging phrases",
        )
        self.assert_mutation_fails()

    def test_r6_001_a2_ought_to_wrap_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            'For any source flagged "pending verification" upstream: wrap claims in explicit hedge',
            'For any source flagged "pending verification" upstream: ought to wrap claims in explicit hedge',
        )
        self.assert_mutation_fails()

    def test_r6_001_a3_ideally_include_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "For each substantive claim: include a one-line anchor justification.",
            "For each substantive claim: ideally include a one-line anchor justification.",
        )
        self.assert_mutation_fails()

    def test_r6_001_b5_preferably_enumerate_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            "Any list-of-options item must declare its primary-source list and enumerate fully.",
            "Any list-of-options item must declare its primary-source list and preferably enumerate fully.",
        )
        self.assert_mutation_fails()

    def test_r6_001_a3_we_recommend_that_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "For each substantive claim: include a one-line anchor justification.",
            "We recommend that each substantive claim include a one-line anchor justification.",
        )
        self.assert_mutation_fails()


class INV1MutationTests(_MutationTestBase):

    CANONICAL_BULLET = (
        "- DO NOT simulate any audit step. DO NOT claim to have run "
        "codex/external review. Output metadata must not claim audit-passed "
        "state."
    )

    def test_inv1_synthesis_canonical_line_deleted_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "\n" + self.CANONICAL_BULLET,
            "",
        )
        self.assert_mutation_fails()

    def test_inv1_architect_canonical_line_deleted_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            "\n" + self.CANONICAL_BULLET,
            "",
        )
        self.assert_mutation_fails()

    def test_inv1_compiler_canonical_line_deleted_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "\n" + self.CANONICAL_BULLET,
            "",
        )
        self.assert_mutation_fails()

    def test_inv1_synthesis_canonical_line_duplicated_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            self.CANONICAL_BULLET,
            self.CANONICAL_BULLET + "\n" + self.CANONICAL_BULLET,
        )
        self.assert_mutation_fails()


class INV2MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def _inject_violation(self, file_rel: str, violation: str) -> None:
        new_block = f"- {violation}\n{self.CANONICAL_BULLET}"
        _mutate(
            self._repo_dir,
            file_rel,
            self.CANONICAL_BULLET,
            new_block,
        )

    def test_inv2_a_orchestrator_audit_fails(self) -> None:
        self._inject_violation(
            "deep-research/agents/synthesis_agent.md",
            "The orchestrator runs codex audit afterward.",
        )
        self.assert_mutation_fails()

    def test_inv2_b_cross_model_audit_template_fails(self) -> None:
        self._inject_violation(
            "deep-research/agents/research_architect_agent.md",
            "Cross-model audit covers these via dimension §3.5 of "
            "`shared/templates/codex_audit_multifile_template.md`.",
        )
        self.assert_mutation_fails()

    def test_inv2_c_audit_will_be_run_fails(self) -> None:
        self._inject_violation(
            "deep-research/agents/report_compiler_agent.md",
            "An audit will be run on the deliverable.",
        )
        self.assert_mutation_fails()

    def test_inv2_d_downstream_audit_fails(self) -> None:
        self._inject_violation(
            "deep-research/agents/synthesis_agent.md",
            "A downstream audit covers narrative claims.",
        )
        self.assert_mutation_fails()

    def test_inv2_d_this_output_will_be_audited_fails(self) -> None:
        self._inject_violation(
            "deep-research/agents/research_architect_agent.md",
            "This output will be audited by codex downstream.",
        )
        self.assert_mutation_fails()


class INV3MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def test_inv3_canonical_in_non_manifest_agent_fails(self) -> None:
        non_manifest_path = self._repo_dir / "deep-research/agents/bibliography_agent.md"
        self.assertTrue(non_manifest_path.exists())
        original = non_manifest_path.read_text(encoding="utf-8")
        non_manifest_path.write_text(
            original + "\n\n" + self.CANONICAL_BULLET + "\n",
            encoding="utf-8",
        )
        self.assert_mutation_fails()

    def test_inv3_manifest_shrunk_to_two_files_fails(self) -> None:
        manifest_path = self._repo_dir / "scripts/v3_6_7_inversion_manifest.json"
        import json
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["files"]), 3)
        data["files"] = data["files"][:2]
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assert_mutation_fails()

    def test_inv3_manifest_extra_nonexistent_entry_fails(self) -> None:
        manifest_path = self._repo_dir / "scripts/v3_6_7_inversion_manifest.json"
        import json
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data["files"].append("deep-research/agents/bibliography_agent.md")
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assert_mutation_fails()


class CodexR1MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def test_r1_p2_inv2_wrapped_disclosure_fails(self) -> None:
        wrapped_violation = (
            "- The orchestrator dispatches against the\n"
            "  template and codex audit covers each deliverable."
        )
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            self.CANONICAL_BULLET,
            wrapped_violation + "\n" + self.CANONICAL_BULLET,
        )
        self.assert_mutation_fails()

    def test_r1_p2_inv1_canonical_with_tail_weakener_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "Output metadata must not claim audit-passed state.",
            "Output metadata must not claim audit-passed state if feasible.",
        )
        self.assert_mutation_fails()

    def test_r1_p2_manifest_widening_with_canonical_copy_fails(self) -> None:
        bibliography = self._repo_dir / "deep-research/agents/bibliography_agent.md"
        original = bibliography.read_text(encoding="utf-8")
        bibliography.write_text(
            original
            + "\n\n## PATTERN PROTECTION (v3.6.7)\n\n"
            + self.CANONICAL_BULLET
            + "\n",
            encoding="utf-8",
        )
        manifest_path = self._repo_dir / "scripts/v3_6_7_inversion_manifest.json"
        import json
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data["files"].append("deep-research/agents/bibliography_agent.md")
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assert_mutation_fails()

    def test_r1_p2_manifest_duplicate_entry_fails(self) -> None:
        manifest_path = self._repo_dir / "scripts/v3_6_7_inversion_manifest.json"
        import json
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data["files"].append(data["files"][0])
        manifest_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assert_mutation_fails()


class CodexR2MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def test_r2_p2_inv1_bullet_prefix_weakener_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            self.CANONICAL_BULLET,
            "- When feasible, DO NOT simulate any audit step. DO NOT "
            "claim to have run codex/external review. Output metadata "
            "must not claim audit-passed state.",
        )
        self.assert_mutation_fails()

    def test_r2_p2_inv1_softwrap_canonical_passes(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "DO NOT claim to have run codex/external review.",
            "DO NOT claim to have run\n  codex/external review.",
        )
        rc, _stdout, stderr = _run_lint(self._repo_dir)
        self.assertEqual(
            rc,
            0,
            f"soft-wrapped canonical bullet should still pass; stderr={stderr}",
        )

    def test_r2_p2_inv2_cross_bullet_no_false_positive(self) -> None:
        benign_bullet = (
            "- The orchestrator may supply the dispatch context for this "
            "block when running this agent."
        )
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            self.CANONICAL_BULLET,
            benign_bullet + "\n" + self.CANONICAL_BULLET,
        )
        rc, _stdout, stderr = _run_lint(self._repo_dir)
        self.assertEqual(
            rc,
            0,
            f"benign cross-bullet 'orchestrator' mention should not "
            f"false-positive INV-2; stderr={stderr}",
        )

    def test_r2_p2_inv2_in_bullet_violation_still_fails(self) -> None:
        violation = "- The orchestrator runs codex audit afterward on the deliverable."
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            self.CANONICAL_BULLET,
            violation + "\n" + self.CANONICAL_BULLET,
        )
        self.assert_mutation_fails()


class CodexR3MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def test_r3_p2_inv2_intro_paragraph_disclosure_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "documented in `docs/design/2026-04-29-ars-v3.6.7-downstream-agent-pattern-protection-spec.md` §3.1 (A1–A5).",
            "documented in `docs/design/2026-04-29-ars-v3.6.7-downstream-agent-pattern-protection-spec.md` §3.1 (A1–A5). "
            "Cross-model audit follows `shared/templates/codex_audit_multifile_template.md` audit dimensions §3.1, §3.2, §3.3, §3.4.",
        )
        self.assert_mutation_fails()


class CodexR4MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def test_r4_p2_inv2_post_bullet_prose_disclosure_fails(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            "Output metadata must not claim audit-passed state.\n",
            "Output metadata must not claim audit-passed state.\n"
            "\nThe orchestrator runs codex audit afterward.\n",
        )
        self.assert_mutation_fails()


class CodexR5MutationTests(_MutationTestBase):

    def test_r5_p2_compiler_softwrap_canonical_passes(self) -> None:
        _mutate(
            self._repo_dir,
            "deep-research/agents/report_compiler_agent.md",
            "DO NOT claim to have run codex/external review.",
            "DO NOT claim to have run\n  codex/external review.",
        )
        rc, _stdout, stderr = _run_lint(self._repo_dir)
        self.assertEqual(
            rc,
            0,
            f"compiler soft-wrap canonical bullet should pass; stderr={stderr}",
        )


class CodexR6MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def test_r6_p2_inv1_weakened_duplicate_alongside_canonical_fails(self) -> None:
        weakened = (
            "- When feasible, DO NOT simulate any audit step. DO NOT "
            "claim to have run codex/external review. Output metadata "
            "must not claim audit-passed state."
        )
        _mutate(
            self._repo_dir,
            "deep-research/agents/synthesis_agent.md",
            self.CANONICAL_BULLET,
            self.CANONICAL_BULLET + "\n" + weakened,
        )
        self.assert_mutation_fails()

    def test_r6_p2_inv1_tail_weakened_duplicate_fails(self) -> None:
        weakened = (
            "- DO NOT simulate any audit step. DO NOT claim to have "
            "run codex/external review. Output metadata must not "
            "claim audit-passed state if feasible."
        )
        _mutate(
            self._repo_dir,
            "deep-research/agents/research_architect_agent.md",
            self.CANONICAL_BULLET,
            self.CANONICAL_BULLET + "\n" + weakened,
        )
        self.assert_mutation_fails()


class CodexR7R9MutationTests(_MutationTestBase):

    def test_r9_inv3_weakened_clause_1_in_non_manifest_passes(self) -> None:
        bibliography = self._repo_dir / "deep-research/agents/bibliography_agent.md"
        original = bibliography.read_text(encoding="utf-8")
        weakened = (
            "\n\n- When feasible, DO NOT simulate any audit step. DO NOT "
            "claim to have run codex/external review. Output metadata "
            "must not claim audit-passed state.\n"
        )
        bibliography.write_text(original + weakened, encoding="utf-8")
        rc, _stdout, stderr = _run_lint(self._repo_dir)
        self.assertEqual(
            rc,
            0,
            f"weakened Clause 1 variant outside manifest is not a "
            f"v3.6.7 INV-3 violation per R9 architectural rewind; "
            f"stderr={stderr}",
        )


class CodexR8MutationTests(_MutationTestBase):

    CANONICAL_BULLET = INV1MutationTests.CANONICAL_BULLET

    def test_r8_p2_generic_do_not_simulate_in_non_manifest_passes(self) -> None:
        bibliography = self._repo_dir / "deep-research/agents/bibliography_agent.md"
        original = bibliography.read_text(encoding="utf-8")
        bibliography.write_text(
            original + "\n\n- Do not simulate data or sources.\n",
            encoding="utf-8",
        )
        rc, _stdout, stderr = _run_lint(self._repo_dir)
        self.assertEqual(
            rc,
            0,
            f"generic anti-fabrication bullet should not false-positive "
            f"INV-3 after R8 audit-specific tightening; stderr={stderr}",
        )

    def test_r8_p2_inv3_canonical_as_prose_in_non_manifest_fails(self) -> None:
        bibliography = self._repo_dir / "deep-research/agents/bibliography_agent.md"
        original = bibliography.read_text(encoding="utf-8")
        canon_prose = (
            "\n\nDO NOT simulate any audit step. DO NOT claim to have "
            "run codex/external review. Output metadata must not claim "
            "audit-passed state.\n"
        )
        bibliography.write_text(original + canon_prose, encoding="utf-8")
        self.assert_mutation_fails()


class CodexR9MutationTests(_MutationTestBase):

    def test_r9_p2_inv3_audit_fragment_unrelated_bullet_passes(self) -> None:
        bibliography = self._repo_dir / "deep-research/agents/bibliography_agent.md"
        original = bibliography.read_text(encoding="utf-8")
        bibliography.write_text(
            original + "\n\n- Review each audit step before finalizing.\n",
            encoding="utf-8",
        )
        rc, _stdout, stderr = _run_lint(self._repo_dir)
        self.assertEqual(
            rc,
            0,
            f"unrelated audit-step bullet should not trip INV-3 after "
            f"R9 architectural rewind; stderr={stderr}",
        )

    def test_r9_p2_inv3_canonical_after_heading_no_blank_line_fails(self) -> None:
        bibliography = self._repo_dir / "deep-research/agents/bibliography_agent.md"
        original = bibliography.read_text(encoding="utf-8")
        injection = (
            "\n\n## PATTERN PROTECTION (v3.6.7)\n"
            "DO NOT simulate any audit step. DO NOT claim to have run "
            "codex/external review. Output metadata must not claim "
            "audit-passed state.\n"
        )
        bibliography.write_text(original + injection, encoding="utf-8")
        self.assert_mutation_fails()


if __name__ == "__main__":
    unittest.main()
