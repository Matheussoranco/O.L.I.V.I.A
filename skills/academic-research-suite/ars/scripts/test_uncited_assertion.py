from __future__ import annotations

import unittest

from scripts.uncited_assertion_detector import (
    detect_uncited,
    detect_uncited_assertions,
)


class TestDetectUncited(unittest.TestCase):

    def test_t_u1_quantifier_no_ref_is_candidate(self) -> None:
        sentence = "Roughly 50% of participants withdrew before week four."
        is_candidate, tokens = detect_uncited(sentence)
        self.assertTrue(is_candidate, msg=f"expected candidate; tokens={tokens!r}")
        self.assertTrue(
            any("50%" in t or "50" in t for t in tokens),
            msg=f"expected '50%' in trigger_tokens; got {tokens!r}",
        )

    def test_t_u2_definition_is_not_candidate(self) -> None:
        sentence = "Sycophancy refers to over-agreement with the user prompt."
        is_candidate, _ = detect_uncited(sentence)
        self.assertFalse(
            is_candidate,
            msg="definitional sentences are excluded per D4-c condition 3",
        )

    def test_t_u3_methods_boilerplate_is_not_candidate(self) -> None:
        sentence = "Participants were recruited from the undergraduate pool."
        is_candidate, _ = detect_uncited(sentence)
        self.assertFalse(
            is_candidate,
            msg="methods boilerplate without quantifier/verb is not a candidate",
        )

    def test_t_u4_empirical_verb_is_candidate(self) -> None:
        sentence = "Pilot data showed that completion rates dropped sharply."
        is_candidate, tokens = detect_uncited(sentence)
        self.assertTrue(is_candidate, msg=f"expected candidate; tokens={tokens!r}")
        self.assertIn(
            "showed",
            [t.lower() for t in tokens],
            msg=f"expected 'showed' in trigger_tokens; got {tokens!r}",
        )

    def test_t_u5_manifest_claim_no_ref_is_still_candidate(self) -> None:
        sentences = [
            {
                "sentence_text": (
                    "Two-thirds of respondents agreed with the policy proposal."
                ),
                "section_path": "3. Results > 3.1 Survey Outcomes",
                "manifest_claim_id": "C-007",
                "scoped_manifest_id": "M-2026-05-16T00:00:00Z-abcd",
                "upstream_owner_agent": "draft_writer_agent",
            }
        ]
        findings = detect_uncited_assertions(sentences)
        self.assertEqual(
            len(findings),
            1,
            msg="manifest membership must NOT exempt a sentence per D4-c",
        )
        finding = findings[0]
        self.assertGreater(len(finding["trigger_tokens"]), 0)
        self.assertEqual(finding["manifest_claim_id"], "C-007")
        self.assertEqual(
            finding["scoped_manifest_id"], "M-2026-05-16T00:00:00Z-abcd"
        )

    def test_t_u6_adjacent_text_with_ref_marker_filters_candidate(self) -> None:
        sentence_with_adjacent_ref = {
            "sentence_text": "Two-thirds of respondents agreed with the policy proposal.",
            "section_path": "3. Results > 3.1 Survey Outcomes",
            "adjacent_text": "The poll was conducted by Smith et al. <!--ref:smith2024poll-->.",
        }
        findings = detect_uncited_assertions([sentence_with_adjacent_ref])
        self.assertEqual(
            findings,
            [],
            msg=(
                "adjacent_text carrying a ref marker MUST suppress the "
                "candidate (spec line 251 / Step 9 closure)"
            ),
        )

    def test_t_u6b_adjacent_text_without_ref_marker_preserves_candidate(
        self,
    ) -> None:
        sentence_clear_adjacent = {
            "sentence_text": "Two-thirds of respondents agreed with the policy proposal.",
            "section_path": "3. Results > 3.1 Survey Outcomes",
            "adjacent_text": "The next paragraph describes the methodology in detail.",
        }
        findings = detect_uncited_assertions([sentence_clear_adjacent])
        self.assertEqual(len(findings), 1)
        self.assertGreater(len(findings[0]["trigger_tokens"]), 0)

    def test_t_u6c_missing_adjacent_text_preserves_v3_8_step_6_behavior(
        self,
    ) -> None:
        sentence_no_adjacent = {
            "sentence_text": "Two-thirds of respondents agreed with the policy proposal.",
            "section_path": "3. Results > 3.1 Survey Outcomes",
        }
        findings = detect_uncited_assertions([sentence_no_adjacent])
        self.assertEqual(len(findings), 1)

    def test_ref_marker_short_circuits_candidate(self) -> None:
        cited = (
            "Roughly 50% of participants withdrew before week four "
            "<!--ref:smith2026-->."
        )
        is_candidate, _ = detect_uncited(cited)
        self.assertFalse(
            is_candidate, msg="ref marker present must short-circuit candidate"
        )

    def test_ref_marker_accepts_malformed_shapes(self) -> None:
        malformed_but_intentioned = [
            "Roughly 50% improved <!--ref:123bad-->.",
            (
                "Roughly 50% improved "
                "<!--ref:smith2026 ok CONTAMINATED-PREPRINT EXTRA-->."
            ),
            "Roughly 50% improved <!--ref:smith+bad-->.",
        ]
        for sentence in malformed_but_intentioned:
            with self.subTest(sentence=sentence):
                is_candidate, _ = detect_uncited(sentence)
                self.assertFalse(
                    is_candidate,
                    msg=(
                        "presence probe must accept any ref shape — "
                        "shape validation belongs to the strict validator"
                    ),
                )

    def test_bare_integer_after_section_cue_is_not_quantifier(self) -> None:
        cue_ref_examples = [
            "See Table 2 for descriptors.",
            "Section 5 describes recruitment.",
            "Refer to Figure 3 for the trend.",
            "Step 4 outlines the survey protocol.",
            "Chapter 2 introduces the framework.",
            "Appendix 1 lists the excluded studies.",
            "See § 7 for the calibration protocol.",
        ]
        for sentence in cue_ref_examples:
            with self.subTest(sentence=sentence):
                is_candidate, tokens = detect_uncited(sentence)
                self.assertFalse(
                    is_candidate,
                    msg=(
                        "section / table / figure / step cue + bare integer "
                        f"is a structural ref, not a quantifier; got {tokens!r}"
                    ),
                )

    def test_ref_marker_rejects_non_citation_ref_comments(self) -> None:
        non_citation_ref_comments = [
            "The pilot showed 50% completion <!-- ref: $analysis.notebook.cell_7 -->.",
            "The pilot showed 50% completion <!--ref: $analysis.notebook.cell_7 -->.",
            "Most studies showed gains <!-- ref:  internal_issue_103 -->.",
        ]
        for sentence in non_citation_ref_comments:
            with self.subTest(sentence=sentence):
                is_candidate, tokens = detect_uncited(sentence)
                self.assertTrue(
                    is_candidate,
                    msg=(
                        "non-citation `ref:` comment must NOT short-circuit "
                        f"D4-c — sentence has quantifiers; got {tokens!r}"
                    ),
                )

    def test_bare_integer_after_period_is_a_quantifier(self) -> None:
        bare_integer_after_period = [
            ("The protocol used v3. 7 participants withdrew before follow-up.", "7"),
            ("The protocol used v3.\n7 participants withdrew before follow-up.", "7"),
            ("Model3. 7 participants withdrew before follow-up.", "7"),
        ]
        for sentence, expected_token in bare_integer_after_period:
            with self.subTest(sentence=sentence):
                is_candidate, tokens = detect_uncited(sentence)
                self.assertTrue(
                    is_candidate,
                    msg=(
                        f"bare integer {expected_token!r} after period+whitespace "
                        "is a quantifier opening a new clause, not a version "
                        f"continuation; got {tokens!r}"
                    ),
                )
                self.assertIn(expected_token, tokens)

    def test_multiline_dotted_version_is_not_quantifier(self) -> None:
        line_wrapped_examples = [
            "We followed v3.\n7.3 for the audit.",
            "We followed v3.\n  7.3 for the audit.",
            "We followed v3. 7.3 for the audit.",
        ]
        for sentence in line_wrapped_examples:
            with self.subTest(sentence=repr(sentence)):
                is_candidate, tokens = detect_uncited(sentence)
                self.assertFalse(
                    is_candidate,
                    msg=(
                        "line-wrapped dotted version reference must be "
                        f"rejected; got {tokens!r}"
                    ),
                )

    def test_ref_marker_accepts_hyphenated_slug_and_finalizer_status(
        self,
    ) -> None:
        cited_shapes = [
            "Roughly 50% of cases improved <!--ref:smith-et-al-2026-->.",
            "Roughly 50% of cases improved <!--ref:smith-et-al-2026 ok-->.",
            "Roughly 50% of cases improved <!--ref:smith-2026 LOW-WARN-->.",
            (
                "Roughly 50% of cases improved "
                "<!--ref:smith-2026 ok CONTAMINATED-PREPRINT-->."
            ),
        ]
        for cited in cited_shapes:
            with self.subTest(cited=cited):
                is_candidate, _ = detect_uncited(cited)
                self.assertFalse(
                    is_candidate,
                    msg=(
                        "v3.7.3 canonical ref marker (hyphenated slug + "
                        "0-2 status tokens) must short-circuit candidate"
                    ),
                )

    def test_trigger_tokens_dedup_preserving_document_order(self) -> None:
        sentence = (
            "Pilot data showed that 50% of cases showed improvement, "
            "and most studies showed gains."
        )
        _, tokens = detect_uncited(sentence)
        self.assertEqual(
            tokens,
            ["showed", "50%", "most"],
            msg=(
                "trigger_tokens must reflect left-to-right document order "
                f"and dedup the three `showed`s; got {tokens!r}"
            ),
        )

    def test_numeric_quantifier_excludes_year_and_version_strings(self) -> None:
        not_quantifier_examples = [
            "We follow ARS v3.7.3 in 2026 for the audit.",
            "See section 3.1.2 for the methodology.",
            "The dataset spans years 2018 through 2026.",
            "In section 3.1 we examine completion rates.",
            "Refer to Figure 3.2 for the trend.",
            "Step 4.1 outlines the survey protocol.",
        ]
        for sentence in not_quantifier_examples:
            with self.subTest(sentence=sentence):
                is_candidate, tokens = detect_uncited(sentence)
                self.assertFalse(
                    is_candidate,
                    msg=(
                        "bare years / version strings / section numbers "
                        f"must not fire D4-c condition 1; got {tokens!r}"
                    ),
                )

        quantifier_examples = [
            ("Roughly 67% withdrew.", "67%"),
            ("Roughly 67 of 100 participants withdrew.", "67 of 100"),
        ]
        for sentence, expected in quantifier_examples:
            with self.subTest(sentence=sentence):
                is_candidate, tokens = detect_uncited(sentence)
                self.assertTrue(
                    is_candidate, msg=f"expected candidate for {sentence!r}"
                )
                self.assertIn(
                    expected,
                    tokens,
                    msg=(
                        f"expected {expected!r} in trigger_tokens for "
                        f"{sentence!r}; got {tokens!r}"
                    ),
                )

    def test_bare_number_quantifier_still_fires(self) -> None:
        bare_number_examples = [
            ("The sample included 42 participants.", "42"),
            ("Mean age was 21.4 years.", "21.4"),
            ("We recruited 128 students.", "128"),
        ]
        for sentence, expected in bare_number_examples:
            with self.subTest(sentence=sentence):
                is_candidate, tokens = detect_uncited(sentence)
                self.assertTrue(
                    is_candidate,
                    msg=(
                        f"bare-number quantifier {expected!r} must fire "
                        f"D4-c condition 1 for {sentence!r}; got {tokens!r}"
                    ),
                )
                self.assertIn(expected, tokens)

    def test_detect_uncited_assertions_raises_on_missing_sentence_text(
        self,
    ) -> None:
        with self.assertRaisesRegex(
            ValueError, r"sentences\[0\] missing required 'sentence_text'"
        ):
            detect_uncited_assertions([{"section_path": "1. Intro"}])

        with self.assertRaisesRegex(
            ValueError, r"sentences\[0\]\['sentence_text'\] must be str, got int"
        ):
            detect_uncited_assertions([{"sentence_text": 42}])  # type: ignore[list-item]

        with self.assertRaisesRegex(
            ValueError, r"sentences\[0\]\['sentence_text'\] must be str, got list"
        ):
            detect_uncited_assertions(
                [{"sentence_text": ["This sentence got list-ified somehow."]}]  # type: ignore[list-item]
            )

        def gen():
            yield {"sentence_text": "Roughly 50% improved."}
            yield {"section_path": "missing-key"}

        with self.assertRaisesRegex(
            ValueError, r"sentences\[1\] missing required 'sentence_text'"
        ):
            detect_uncited_assertions(gen())

    def test_uncited_assertion_entry_raises_on_missing_trigger_tokens(
        self,
    ) -> None:
        from scripts.claim_audit_pipeline import _uncited_assertion_entry

        sentence = {"sentence_text": "Pilot data showed positive gains."}
        with self.assertRaisesRegex(
            ValueError,
            r"_uncited_assertion_entry.*has no trigger_tokens",
        ):
            _uncited_assertion_entry(
                sentence=sentence,
                finding_id="UA-001",
                now_iso="2026-05-16T00:00:00Z",
            )

        with self.assertRaisesRegex(
            ValueError,
            r"_uncited_assertion_entry.*has no trigger_tokens",
        ):
            _uncited_assertion_entry(
                sentence=sentence,
                finding_id="UA-002",
                now_iso="2026-05-16T00:00:00Z",
                trigger_tokens=[],
            )


if __name__ == "__main__":
    unittest.main()
