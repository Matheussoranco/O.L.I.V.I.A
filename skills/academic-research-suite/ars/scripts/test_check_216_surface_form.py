from __future__ import annotations

import unittest

from scripts import check_216_surface_form as csf

DA = csf.DA_AGENT


class TestShipped(unittest.TestCase):
    def test_shipped_surface_passes(self) -> None:
        self.assertEqual(csf.check(), [], msg="shipped DA surface should pass #216 lint")


class TestMutations(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_read = csf._read
        self._real = csf._read(DA)

    def tearDown(self) -> None:
        csf._read = self._orig_read

    def _patch(self, mutate) -> list[str]:
        mutated = mutate(self._real)
        csf._read = lambda p: mutated if p == DA else self._orig_read(p)
        return csf.check()


    def test_clause_extract_substance_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("Extract the checkable substance first", "Skip the substance"))
        self.assertTrue(any("extract-substance" in e for e in errors), msg=f"{errors!r}")

    def test_clause_judge_vs_paper_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace("Judge the claim against the paper, not against the polish", "Judge however")
        )
        self.assertTrue(any("judge-vs-paper-not-polish" in e for e in errors), msg=f"{errors!r}")

    def test_clause_no_credit_specificity_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("Do not credit technical specificity", "Credit specificity"))
        self.assertTrue(any("no-credit-specificity" in e for e in errors), msg=f"{errors!r}")

    def test_clause_checking_required_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace("still requires checking against the paper before you accept it", "is fine to accept")
        )
        self.assertTrue(any("still-requires-checking" in e for e in errors), msg=f"{errors!r}")

    def test_clause_counterfactual_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("Run the opposite-style counterfactual", "Skip the counterfactual"))
        self.assertTrue(any("opposite-style-counterfactual" in e for e in errors), msg=f"{errors!r}")

    def test_clause_would_verdict_change_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace(
                "would my verdict change if this same substantive claim were rewritten in the opposite style",
                "nothing changes",
            )
        )
        self.assertTrue(any("would-my-verdict-change" in e for e in errors), msg=f"{errors!r}")

    def test_clause_revise_or_ambiguous_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace("revise the verdict, or mark the claim ambiguous", "keep the verdict")
        )
        self.assertTrue(any("revise-or-mark-ambiguous" in e for e in errors), msg=f"{errors!r}")


    def test_authorship_softened_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace(
                "Authorship (human vs AI origin of a concern) is deliberately **not** a judgment input",
                "Authorship may be considered as a judgment input",
            )
        )
        self.assertTrue(any("authorship-not-input" in e for e in errors), msg=f"{errors!r}")

    def test_down_rate_softened_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace("Do not down-rate informal or vague wording", "You may down-rate informal wording")
        )
        self.assertTrue(any("no-down-rate-informal" in e for e in errors), msg=f"{errors!r}")

    def test_unless_guard_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace(
                "unless* the ambiguity actually changes the truth conditions or makes the claim unevaluable",
                "no matter what",
            )
        )
        self.assertTrue(any("unless-truth-conditions" in e for e in errors), msg=f"{errors!r}")


    def test_block_emptied_of_clauses_fails(self) -> None:
        block = csf._marker_block(self._real)
        assert block is not None
        errors = self._patch(lambda t: t.replace(block, "\nSee elsewhere for details.\n"))
        self.assertTrue(
            sum("parity block: missing load-bearing clause" in e for e in errors) >= 5,
            msg=f"emptied block should drop many clauses: {errors!r}",
        )


    def test_clause_moved_outside_block_fails(self) -> None:
        needle = "Run the opposite-style counterfactual."

        def mutate(t: str) -> str:
            t2 = t.replace("- **Run the opposite-style counterfactual.**", "- (moved)")
            return t2.replace(csf.END_MARKER + " (#216) -->", csf.END_MARKER + " (#216) -->\n" + needle)

        errors = self._patch(mutate)
        self.assertTrue(any("opposite-style-counterfactual" in e for e in errors), msg=f"{errors!r}")

    def test_marker_block_moved_out_of_section_fails(self) -> None:
        begin = "<!-- " + csf.BEGIN_MARKER
        end_tail = csf.END_MARKER + " (#216) -->"

        def mutate(t: str) -> str:
            b = t.index(begin)
            e = t.index(end_tail, b) + len(end_tail)
            block = t[b:e]
            without = t[:b] + "(parity steps moved below)\n" + t[e:]
            anchor = "## Severity Classification\n"
            return without.replace(anchor, anchor + "\n" + block + "\n\n", 1)

        errors = self._patch(mutate)
        self.assertTrue(
            any("INSIDE the" in e and "section" in e and DA in e for e in errors),
            msg=f"out-of-section marker should fail: {errors!r}",
        )

    def test_whole_section_fenced_fails(self) -> None:
        header = "## Surface-Form Parity Self-Check (#216)"

        def mutate(t: str) -> str:
            idx = t.index(header)
            end_anchor = "## Severity Classification"
            end = t.index(end_anchor, idx)
            return t[:idx] + "```\n" + t[idx:end] + "```\n\n" + t[end:]

        errors = self._patch(mutate)
        self.assertTrue(
            any(DA in e and "missing" in e and "section" in e for e in errors),
            msg=f"fenced section should be treated as missing: {errors!r}",
        )


    def test_markers_fenced_fails(self) -> None:

        def mutate(t: str) -> str:
            block_full_begin = "<!-- " + csf.BEGIN_MARKER
            idx = t.index(block_full_begin)
            return t[:idx] + "```\n" + t[idx:].replace(
                csf.END_MARKER + " (#216) -->", csf.END_MARKER + " (#216) -->\n```", 1
            )

        errors = self._patch(mutate)
        self.assertTrue(
            any("marker block" in e for e in errors),
            msg=f"fenced markers should not count as a live block: {errors!r}",
        )

    def test_clauses_fenced_inside_block_fails(self) -> None:
        block = csf._marker_block(self._real)
        assert block is not None
        errors = self._patch(lambda t: t.replace(block, "\n```\n" + block + "\n```\n"))
        self.assertTrue(
            sum("missing load-bearing clause" in e for e in errors) >= 5,
            msg=f"fenced clauses should not count as live: {errors!r}",
        )


    def test_verdict_framing_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace("verdict-assignment time", "some time").replace("verdict time", "some time")
        )
        self.assertTrue(any("verdict" in e and "time-of-application" in e for e in errors), msg=f"{errors!r}")

    def test_section_header_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace("## Surface-Form Parity Self-Check (#216)", "## Removed Section")
        )
        self.assertTrue(any("missing '## Surface-Form Parity Self-Check (#216)' section" in e for e in errors), msg=f"{errors!r}")

    def test_f36_attribution_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("§F.3.6", "§X"))
        self.assertTrue(any("§F.3.6 paper attribution" in e for e in errors), msg=f"{errors!r}")

    def test_epistemic_disclaimer_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("Epistemic status", "Note"))
        self.assertTrue(any("epistemic-status disclaimer" in e for e in errors), msg=f"{errors!r}")


SYNTH = csf.SYNTH_AGENT


class TestSynthesizerSurface(unittest.TestCase):

    def setUp(self) -> None:
        self._orig_read = csf._read
        self._real = csf._read(SYNTH)

    def tearDown(self) -> None:
        csf._read = self._orig_read

    def _patch(self, mutate) -> list[str]:
        mutated = mutate(self._real)
        csf._read = lambda p: mutated if p == SYNTH else self._orig_read(p)
        return csf.check()

    def test_synth_section_present_in_shipped(self) -> None:
        csf._read = self._orig_read
        self.assertEqual(csf.check(), [], msg="shipped surfaces should pass")

    def test_synth_section_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("### Step 1c — Surface-Form Parity Check (#216)", "### Step 1c — Removed"))
        self.assertTrue(any(SYNTH in e and "missing" in e and "section" in e for e in errors), msg=f"{errors!r}")

    def test_synth_clause_no_down_rate_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("Do not down-rate informal or vague wording", "You may down-rate"))
        self.assertTrue(any(SYNTH in e and "no-down-rate-informal" in e for e in errors), msg=f"{errors!r}")

    def test_synth_clause_authorship_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace(
                "Authorship (whether a sub-claim originated from a human or an AI reviewer) is **not** a decision input",
                "Authorship may change a sub-claim's decision bearing",
            )
        )
        self.assertTrue(any(SYNTH in e and "authorship-not-input" in e for e in errors), msg=f"{errors!r}")

    def test_synth_clause_reassess_unevaluable_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace("reassess on substance, or mark the sub-claim unevaluable", "keep the assessment")
        )
        self.assertTrue(any(SYNTH in e and "reassess-or-unevaluable" in e for e in errors), msg=f"{errors!r}")

    def test_synth_clause_paper_evidence_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace(
                "A precise-sounding sub-claim still needs paper evidence",
                "A precise-sounding sub-claim is sufficient",
            )
        )
        self.assertTrue(any(SYNTH in e and "needs-paper-evidence" in e for e in errors), msg=f"{errors!r}")

    def test_synth_clause_counterfactual_assessment_removed_fails(self) -> None:
        errors = self._patch(
            lambda t: t.replace(
                "would this sub-claim's evidentiary assessment change if the same substance were rewritten in the opposite style",
                "would the prose sound different",
            )
        )
        self.assertTrue(any(SYNTH in e and "would-assessment-change" in e for e in errors), msg=f"{errors!r}")

    def test_synth_marker_block_removed_fails(self) -> None:
        block = csf._marker_block(self._real)
        assert block is not None
        errors = self._patch(lambda t: t.replace(block, "\nsee elsewhere\n"))
        self.assertTrue(
            sum(SYNTH in e and "missing load-bearing clause" in e for e in errors) >= 4,
            msg=f"emptied synth block should drop clauses: {errors!r}",
        )

    def test_synth_f36_attribution_removed_fails(self) -> None:
        errors = self._patch(lambda t: t.replace("§F.3.6", "§X"))
        self.assertTrue(any(SYNTH in e and "§F.3.6 paper attribution" in e for e in errors), msg=f"{errors!r}")

    def test_synth_marker_moved_to_later_subsection_fails(self) -> None:
        begin = "<!-- " + csf.BEGIN_MARKER
        end_tail = csf.END_MARKER + " (#216) -->"

        def mutate(t: str) -> str:
            b = t.index(begin)
            e = t.index(end_tail, b) + len(end_tail)
            block = t[b:e]
            without = t[:b] + "(parity steps moved below)\n" + t[e:]
            anchor = "### Step 2: Consensus Identification\n"
            return without.replace(anchor, anchor + "\n" + block + "\n\n", 1)

        errors = self._patch(mutate)
        self.assertTrue(
            any(SYNTH in e and "INSIDE the" in e and "section" in e for e in errors),
            msg=f"block moved to a later ### should fail: {errors!r}",
        )


if __name__ == "__main__":
    unittest.main()
