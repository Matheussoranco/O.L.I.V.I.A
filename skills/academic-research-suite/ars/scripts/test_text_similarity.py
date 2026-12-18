#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
import unittest
from difflib import SequenceMatcher

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _text_similarity as ts  # noqa: E402


class NormalizeTitleTest(unittest.TestCase):

    def test_lowercases(self) -> None:
        self.assertEqual(ts._normalize_title("Foo Bar Baz"), "foo bar baz")

    def test_punctuation_becomes_whitespace_then_collapsed(self) -> None:
        self.assertEqual(ts._normalize_title("Foo,  Bar... Baz!"), "foo bar baz")

    def test_acronym_dots_collapse(self) -> None:
        self.assertEqual(ts._normalize_title("R.A.G."), "r a g")

    def test_empty_string(self) -> None:
        self.assertEqual(ts._normalize_title(""), "")

    def test_whitespace_only(self) -> None:
        self.assertEqual(ts._normalize_title("   \t\n  "), "")

    def test_already_normalized_unchanged(self) -> None:
        self.assertEqual(ts._normalize_title("attention is all you need"), "attention is all you need")


class SimilarityTest(unittest.TestCase):

    def test_acronym_punctuation_clears_threshold(self) -> None:
        self.assertGreaterEqual(ts._similarity("R.A.G.", "RAG"), 0.70)

    def test_punctuation_stripped_before_similarity(self) -> None:
        self.assertGreater(
            ts._similarity(
                "Attention Is All You Need: A Transformers Story",
                "attention is all you need a transformers story",
            ),
            0.95,
        )

    def test_identical_strings_score_one(self) -> None:
        self.assertEqual(ts._similarity("foo bar", "foo bar"), 1.0)

    def test_completely_different_strings_score_low(self) -> None:
        self.assertLess(ts._similarity("alpha beta gamma", "xyz qrs uvw"), 0.3)


_CN_TITLE = "基于ProEXC的宫颈癌筛查研究"
_CN_LEGITIMATE_VARIANTS = {
    "fullwidth_latin": "基于ＰｒｏＥＸＣ的宫颈癌筛查研究",
    "terminal_cjk_stop": "基于ProEXC的宫颈癌筛查研究。",
    "spaces_touching_han": "基于 ProEXC 的宫颈癌筛查研究",
    "book_title_wrapper": "《基于ProEXC的宫颈癌筛查研究》",
    "ideographic_space": "基于ProEXC的宫颈癌筛查研究　",
}


class CjkExactTitleTest(unittest.TestCase):

    def test_legitimate_variants_are_exact_matches(self) -> None:
        for name, variant in _CN_LEGITIMATE_VARIANTS.items():
            with self.subTest(variant=name):
                self.assertTrue(
                    ts.exact_normalized_title(_CN_TITLE, variant),
                    f"{name}: legitimate CJK variant rejected as a non-match",
                )

    def test_exact_match_is_symmetric(self) -> None:
        for name, variant in _CN_LEGITIMATE_VARIANTS.items():
            with self.subTest(variant=name):
                self.assertEqual(
                    ts.exact_normalized_title(_CN_TITLE, variant),
                    ts.exact_normalized_title(variant, _CN_TITLE),
                )

    def test_legitimate_variants_clear_the_ratio_threshold(self) -> None:
        for name, variant in _CN_LEGITIMATE_VARIANTS.items():
            with self.subTest(variant=name):
                self.assertGreaterEqual(
                    ts._similarity(_CN_TITLE, variant),
                    ts._TITLE_SIMILARITY_THRESHOLD,
                    f"{name}: legitimate CJK variant fails the DOI cross-check",
                )

    def test_distinct_cjk_papers_still_rejected(self) -> None:
        other = "基于液基细胞学的宫颈癌筛查研究"
        self.assertFalse(ts.exact_normalized_title(_CN_TITLE, other))

    def test_true_match_outranks_an_unrelated_paper(self) -> None:
        unrelated = "基于液基细胞学的宫颈癌筛查研究"
        true_match = ts._similarity(_CN_TITLE, _CN_LEGITIMATE_VARIANTS["fullwidth_latin"])
        self.assertGreater(true_match, ts._similarity(_CN_TITLE, unrelated))

    def test_simplified_traditional_not_folded(self) -> None:
        self.assertFalse(
            ts.exact_normalized_title("宫颈癌筛查研究", "宮頸癌篩查研究")
        )


def _pre_fix_exact_normalized_title(a: str, b: str) -> bool:
    return (
        ts._normalize_title(a) == ts._normalize_title(b)
        or ts._normalize_title_acronym(a) == ts._normalize_title_acronym(b)
    )


def _pre_fix_similarity(a: str, b: str) -> float:
    a_base, b_base = ts._normalize_title(a), ts._normalize_title(b)
    base = SequenceMatcher(None, a_base, b_base).ratio()
    a_acr, b_acr = ts._normalize_title_acronym(a), ts._normalize_title_acronym(b)
    if a_acr == a_base and b_acr == b_base:
        return base
    return max(base, SequenceMatcher(None, a_acr, b_acr).ratio())


_NON_CJK_PAIRS = [
    ("Attention Is All You Need", "attention is all you need"),
    ("D.H. Lawrence and the Novel", "D. H. Lawrence and the Novel"),
    ("R.A.G. for Question Answering", "RAG for Question Answering"),
    ("Foo: A Study", "Foo — A Study"),
    ("Deep Learning, Part I", "Deep Learning, Part II"),
    ("A Study of Foo", "A Study of Bar"),
    ("Correction to: A Study of Foo", "A Study of Foo"),
    ("A/B testing", "A B testing"),
    ("R&D strategy", "R D strategy"),
    ("", ""),
    ("   ", ""),
    ("　", ""),
    ("。", "《》"),
    ("ＰｒｏＥＸＣ assay", "ProEXC assay"),
    ("《Attention Is All You Need》", "Attention Is All You Need"),
    ("《A Study of Foo》", "A Study of Foo"),
]


class CjkNonDestructiveTest(unittest.TestCase):

    def test_agrees_with_pre_fix_formula_off_the_cjk_path(self) -> None:
        for left, right in _NON_CJK_PAIRS:
            with self.subTest(pair=(left, right)):
                self.assertEqual(
                    ts.exact_normalized_title(left, right),
                    _pre_fix_exact_normalized_title(left, right),
                    "repair changed a verdict outside the both-sides-CJK path",
                )

    def test_ratio_unchanged_off_the_cjk_path(self) -> None:
        for left, right in _NON_CJK_PAIRS:
            with self.subTest(pair=(left, right)):
                self.assertEqual(
                    ts._similarity(left, right),
                    _pre_fix_similarity(left, right),
                    "repair moved a ratio outside the both-sides-CJK path",
                )

    def test_mixed_script_pair_is_not_a_match(self) -> None:
        self.assertFalse(
            ts.exact_normalized_title(_CN_TITLE, "ProEXC-based cervical cancer screening")
        )

    def test_scientific_names_not_collapsed(self) -> None:
        for left, right in [
            ("基于PD L1的研究", "基于PDL 1的研究"),
            ("基于4.5%的研究", "基于45%的研究"),
        ]:
            with self.subTest(pair=(left, right)):
                self.assertFalse(ts.exact_normalized_title(left, right))

    def test_cjk_repair_adds_no_empty_string_match(self) -> None:
        for left, right in [("。", "《》"), ("　", " ")]:
            with self.subTest(pair=(left, right)):
                self.assertFalse(ts.has_cjk(left) and ts.has_cjk(right))

    def test_cjk_titles_normalizing_to_empty_never_match(self) -> None:
        self.assertEqual(ts.normalize_cn_title("《》"), "")
        self.assertFalse(ts.exact_normalized_title("《》。", "「」。"))


class NormalizeCnTitleTest(unittest.TestCase):

    def test_folds_fullwidth_ascii_to_halfwidth(self) -> None:
        self.assertEqual(ts.normalize_cn_title("ＰｒｏＥＸＣ"), "ProEXC")

    def test_strips_terminal_cjk_full_stop(self) -> None:
        self.assertEqual(ts.normalize_cn_title("研究。"), "研究")

    def test_strips_outer_title_wrappers(self) -> None:
        for wrapped in ("《研究》", "「研究」", "『研究』", "【研究】"):
            with self.subTest(wrapped=wrapped):
                self.assertEqual(ts.normalize_cn_title(wrapped), "研究")

    def test_strips_outer_quotation_wrappers(self) -> None:
        for wrapped in ("“围城”", "‘围城’"):
            with self.subTest(wrapped=wrapped):
                self.assertEqual(ts.normalize_cn_title(wrapped), "围城")

    def test_keeps_marks_when_outer_marks_belong_to_two_different_pairs(self) -> None:
        for title in ("《红楼梦》与《金瓶梅》", "“研究”与“实践”"):
            with self.subTest(title=title):
                self.assertEqual(ts.normalize_cn_title(title), title)

    def test_nested_interior_wrapper_survives_outer_strip(self) -> None:
        self.assertEqual(
            ts.normalize_cn_title("《基于「ProEXC」的研究》"),
            "基于「ProEXC」的研究",
        )

    def test_unclosed_opener_in_interior_keeps_marks(self) -> None:
        self.assertEqual(ts.normalize_cn_title("“研究与“实践”"), "“研究与“实践”")

    def test_apostrophe_in_embedded_english_does_not_veto_the_outer_strip(self) -> None:
        for wrapped, bare in (
            ("《Alzheimer’s病中ＰｒｏＥＸＣ表达》", "Alzheimer’s病中ProEXC表达"),
            ("《’98年香港回归研究》", "’98年香港回归研究"),
        ):
            with self.subTest(wrapped=wrapped):
                self.assertEqual(ts.normalize_cn_title(wrapped), ts.normalize_cn_title(bare))
                self.assertTrue(ts.exact_normalized_title(wrapped, bare))
                self.assertEqual(ts._similarity(wrapped, bare), 1.0)

    def test_interior_scan_ignores_other_families_but_not_its_own(self) -> None:
        self.assertEqual(ts.normalize_cn_title("《「研究』》"), "「研究』")
        self.assertEqual(ts.normalize_cn_title("《红楼梦》与《金瓶梅》"), "《红楼梦》与《金瓶梅》")

    def test_unclosed_interior_opener_blocks_the_strip(self) -> None:
        self.assertEqual(
            ts.normalize_cn_title("《基于《研究」的分析》"), "《基于《研究」的分析》"
        )

    def test_stray_interior_closer_blocks_the_strip_independently(self) -> None:
        self.assertFalse(ts._outer_pair_encloses("《》研究《实践》》"))
        self.assertFalse(ts._outer_pair_encloses("《红楼梦》与《金瓶梅》"))

    def test_mangled_key_still_matches_its_identically_mangled_counterpart(self) -> None:
        a = "《红楼梦》与《金瓶梅》"
        self.assertTrue(ts.exact_normalized_title(a, a))
        self.assertFalse(ts.exact_normalized_title(a, "红楼梦》与《金瓶梅"))

    def test_ungated_client_path_narrowing_is_explicit(self) -> None:
        from chinese_literature_client import _cn_titles_match

        wrapped, mangled = "《Hamlet》and《Macbeth》", "Hamlet》and《Macbeth"
        self.assertFalse(_cn_titles_match(wrapped, mangled))
        self.assertFalse(ts.exact_normalized_title(wrapped, mangled))

    def test_empty_wrapper_guard_is_a_cjk_branch_property(self) -> None:
        self.assertEqual(ts.normalize_cn_title("《》"), "")
        self.assertFalse(ts._cjk_titles_match("《》", "「」"))
        self.assertTrue(ts.exact_normalized_title("《》", "《》"))

    def test_pairedness_behavior_is_shared_by_the_cjk_client(self) -> None:
        import chinese_literature_client as cn

        title = "《红楼梦》与《金瓶梅》"
        self.assertEqual(cn.normalize_cn_title(title), ts.normalize_cn_title(title))
        self.assertEqual(cn.normalize_cn_title(title), title)

    def test_removes_whitespace_touching_han(self) -> None:
        self.assertEqual(ts.normalize_cn_title("基于 ProEXC 的研究"), "基于ProEXC的研究")

    def test_preserves_whitespace_between_latin_tokens(self) -> None:
        self.assertEqual(ts.normalize_cn_title("PD L1"), "PD L1")

    def test_preserves_case(self) -> None:
        self.assertEqual(ts.normalize_cn_title("p53"), "p53")

    def test_preserves_scientific_operators(self) -> None:
        self.assertNotEqual(ts.normalize_cn_title("ER+"), ts.normalize_cn_title("ER-"))
        self.assertNotEqual(
            ts.normalize_cn_title("4.5%"), ts.normalize_cn_title("45%")
        )

    def test_handles_none(self) -> None:
        self.assertEqual(ts.normalize_cn_title(None), "")


class HasCjkTest(unittest.TestCase):
    def test_detects_han_ideograph(self) -> None:
        self.assertTrue(ts.has_cjk("基于ProEXC"))

    def test_latin_only_is_not_cjk(self) -> None:
        self.assertFalse(ts.has_cjk("ProEXC"))

    def test_fullwidth_latin_alone_is_not_cjk(self) -> None:
        self.assertFalse(ts.has_cjk("ＰｒｏＥＸＣ"))

    def test_none_and_empty(self) -> None:
        self.assertFalse(ts.has_cjk(None))
        self.assertFalse(ts.has_cjk(""))


class SharedHelperReachesEveryResolverTest(unittest.TestCase):

    CLIENTS = (
        "semantic_scholar_client",
        "openalex_client",
        "crossref_client",
        "arxiv_client",
    )

    def test_every_resolver_shares_the_repaired_helpers(self) -> None:
        import importlib

        for name in self.CLIENTS:
            module = importlib.import_module(name)
            with self.subTest(client=name):
                self.assertIs(module._similarity, ts._similarity)
                self.assertIs(module.exact_normalized_title, ts.exact_normalized_title)

    def test_cjk_client_shares_the_promoted_normalizer(self) -> None:
        import chinese_literature_client as cn

        self.assertIs(cn.normalize_cn_title, ts.normalize_cn_title)
        self.assertIs(cn.has_cjk, ts.has_cjk)


class ConstantsTest(unittest.TestCase):

    def test_title_similarity_threshold_is_protocol_value(self) -> None:
        self.assertEqual(ts._TITLE_SIMILARITY_THRESHOLD, 0.70)

    def test_backoff_seconds(self) -> None:
        self.assertEqual(ts._BACKOFF_SECONDS, 2.0)

    def test_max_retries(self) -> None:
        self.assertEqual(ts._MAX_RETRIES, 3)

    def test_punct_translation_has_all_punctuation(self) -> None:
        import string

        for c in string.punctuation:
            self.assertEqual(ts._PUNCT_TRANSLATION[ord(c)], " ", f"char {c!r} not mapped to space")


if __name__ == "__main__":
    unittest.main()
