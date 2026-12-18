from __future__ import annotations

import re
import unittest

from scripts import check_215_field_norm as cfn


DOMAIN = "academic-paper-reviewer/agents/domain_reviewer_agent.md"
DA = "academic-paper-reviewer/agents/devils_advocate_reviewer_agent.md"
CAL = "academic-paper-reviewer/references/calibration_mode_protocol.md"


def _real_reads() -> dict[str, str]:
    return {p: cfn._read(p) for p in (DOMAIN, DA, CAL)}


class TestShipped(unittest.TestCase):
    def test_shipped_surfaces_pass(self) -> None:
        self.assertEqual(cfn.check(), [], msg="shipped reviewer surfaces should pass #215 lint")


class TestMutations(unittest.TestCase):

    def setUp(self) -> None:
        self._orig_read = cfn._read
        self._files = _real_reads()

    def tearDown(self) -> None:
        cfn._read = self._orig_read

    def _patch(self, path: str, mutate) -> list[str]:
        files = dict(self._files)
        files[path] = mutate(files[path])
        cfn._read = lambda p: files[p]
        return cfn.check()

    def test_domain_step5_removed_fails(self) -> None:
        errors = self._patch(
            DOMAIN, lambda t: t.replace("### Step 5: Field-Norm Severity Discipline (#215)", "### Step 5: Removed")
        )
        self.assertTrue(
            any("domain_reviewer_agent.md" in e and "Step 5" in e for e in errors),
            msg=f"expected domain Step 5 error: {errors!r}",
        )

    def test_domain_broadened_evidence_removed_fails(self) -> None:
        errors = self._patch(
            DOMAIN, lambda t: t.replace("not limited to a literature citation", "limited to a literature citation")
        )
        self.assertTrue(
            any("broadened-evidence" in e for e in errors),
            msg=f"expected broadened-evidence error: {errors!r}",
        )

    def test_domain_must_not_scoped_to_block(self) -> None:
        errors = self._patch(
            DOMAIN,
            lambda t: self._strip_in_block(
                t, "### Step 5: Field-Norm Severity Discipline (#215)", "MUST NOT", "must-not"
            ),
        )
        self.assertTrue(
            any("domain_reviewer_agent.md Step 5" in e and "MUST NOT" in e for e in errors),
            msg=f"expected block-scoped MUST NOT error: {errors!r}",
        )

    def test_da_dimension9_removed_fails(self) -> None:
        errors = self._patch(
            DA, lambda t: t.replace("### 9. Field-Norm Severity Calibration (#215)", "### 9. Removed")
        )
        self.assertTrue(
            any("devils_advocate_reviewer_agent.md" in e and "dimension" in e for e in errors),
            msg=f"expected DA dimension 9 error: {errors!r}",
        )

    def test_da_field_removed_fails(self) -> None:
        errors = self._patch(
            DA, lambda t: t.replace("field_norm_boundary", "xxx").replace("evidence_crossing_rationale", "yyy")
        )
        self.assertTrue(
            any("field_norm_boundary" in e for e in errors)
            and any("evidence_crossing_rationale" in e for e in errors),
            msg=f"expected DA missing-field errors: {errors!r}",
        )

    def test_calibration_phase35_removed_fails(self) -> None:
        errors = self._patch(
            CAL, lambda t: t.replace("### Phase 3.5: Severity-miscalibration measurement (#215)", "### Phase 3.5: Removed")
        )
        self.assertTrue(
            any("calibration_mode_protocol.md" in e and "Phase 3.5" in e for e in errors),
            msg=f"expected calibration Phase 3.5 error: {errors!r}",
        )

    def test_calibration_anti_circularity_removed_fails(self) -> None:
        errors = self._patch(
            CAL,
            lambda t: self._strip_in_block(
                t,
                "### Phase 3.5: Severity-miscalibration measurement (#215)",
                "evals/gold/field_norm_severity",
                "evals/gold/REMOVED",
            ),
        )
        self.assertTrue(
            any("calibration_mode_protocol.md Phase 3.5" in e and "anti-circularity" in e for e in errors),
            msg=f"expected anti-circularity error: {errors!r}",
        )

    def test_domain_grounding_clause_removed_fails(self) -> None:
        errors = self._patch(
            DOMAIN,
            lambda t: self._strip_in_block(
                t,
                "### Step 5: Field-Norm Severity Discipline (#215)",
                "ground the norm in an external",
                "do something with the norm",
            ),
        )
        self.assertTrue(
            any("domain_reviewer_agent.md Step 5" in e and "ground the norm in an external" in e for e in errors),
            msg=f"expected grounding-clause error: {errors!r}",
        )

    def test_da_output_format_column_removed_fails(self) -> None:
        errors = self._patch(
            DA,
            lambda t: self._strip_in_block(
                t, "## Output Format", "Field-Norm Boundary", "Removed-Column",
            ),
        )
        self.assertTrue(
            any("Output Format" in e and "Field-Norm Boundary" in e for e in errors),
            msg=f"expected scoped output-format column error: {errors!r}",
        )

    def test_da_single_table_column_removed_fails(self) -> None:
        def drop_critical_columns(t: str) -> str:
            idx = t.index("#### CRITICAL")
            head = t[:idx]
            tail = t[idx:]
            tail = tail.replace(
                "| # | Dimension | Issue Description | Evidence Anchor | Confidence | Field-Norm Boundary | Evidence-Crossing Rationale |",
                "| # | Dimension | Issue Description | Evidence Anchor | Confidence |",
                1,
            )
            return head + tail

        errors = self._patch(DA, drop_critical_columns)
        self.assertTrue(
            any("CRITICAL table" in e and "Field-Norm Boundary" in e for e in errors),
            msg=f"expected single-table (CRITICAL) column error: {errors!r}",
        )

    def test_domain_must_weakened_to_should_fails(self) -> None:
        errors = self._patch(
            DOMAIN,
            lambda t: self._strip_in_block(
                t,
                "### Step 5: Field-Norm Severity Discipline (#215)",
                "**MUST** ground the norm",
                "**SHOULD** ground the norm",
            ),
        )
        self.assertTrue(
            any("Step 5" in e and "MUST** ground the norm in an external" in e for e in errors),
            msg=f"expected weakened-modal error: {errors!r}",
        )

    def test_calibration_risk_definitions_removed_fails(self) -> None:
        errors = self._patch(
            CAL,
            lambda t: self._strip_in_block(
                t,
                "### Phase 3.5: Severity-miscalibration measurement (#215)",
                "**`high`**",
                "**removed**",
            ),
        )
        self.assertTrue(
            any("Phase 3.5" in e and "'high' risk-level definition" in e for e in errors),
            msg=f"expected risk-definition error: {errors!r}",
        )

    def test_block_not_truncated_by_code_fence(self) -> None:
        block = cfn._block(self._files[DA], r"^## Output Format")
        self.assertIsNotNone(block)
        self.assertIn("Field-Norm Boundary", block, "fence-aware _block must reach the CRITICAL table")
        self.assertIn("#### CRITICAL", block)

    @staticmethod
    def _strip_in_block(text: str, header: str, needle: str, replacement: str) -> str:
        block = cfn._block(text, re.escape(header))
        if block is None:
            return text
        start = text.index(block)
        return text[:start] + block.replace(needle, replacement) + text[start + len(block):]


if __name__ == "__main__":
    unittest.main()
