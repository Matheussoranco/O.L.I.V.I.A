from __future__ import annotations

from pathlib import Path

import pytest

import importlib.util
import sys

SCRIPT_PATH = Path(__file__).resolve().parent / "check_v3_7_3_three_layer_citation.py"
spec = importlib.util.spec_from_file_location("lint_module", SCRIPT_PATH)
lint_module = importlib.util.module_from_spec(spec)
sys.modules["lint_module"] = lint_module
spec.loader.exec_module(lint_module)
lint_file = lint_module.lint_file


def write(tmp_path: Path, content: str) -> Path:
    p = tmp_path / "draft.md"
    p.write_text(content, encoding="utf-8")
    return p



def test_quote_anchor_passes(tmp_path: Path):
    p = write(tmp_path, "Smith (2024) <!--ref:smith2024--><!--anchor:quote:An%20excerpt-->")
    assert lint_file(p) == []


def test_page_anchor_passes(tmp_path: Path):
    p = write(tmp_path, "Smith (2024) <!--ref:smith2024--><!--anchor:page:12-14-->")
    assert lint_file(p) == []


def test_section_anchor_passes(tmp_path: Path):
    p = write(tmp_path, "Smith (2024) <!--ref:smith2024--><!--anchor:section:3.2-->")
    assert lint_file(p) == []


def test_paragraph_anchor_passes(tmp_path: Path):
    p = write(tmp_path, "Smith (2024) <!--ref:smith2024--><!--anchor:paragraph:3-->")
    assert lint_file(p) == []


def test_resolved_low_warn_marker_with_anchor_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024 LOW-WARN--><!--anchor:page:14-->",
    )
    assert lint_file(p) == []


def test_resolved_ok_with_contamination_marker_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024 ok CONTAMINATED-PREPRINT--><!--anchor:page:14-->",
    )
    assert lint_file(p) == []


def test_multiple_citations_all_anchored_pass(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:page:1--> and "
        "Jones (2025) <!--ref:jones2025--><!--anchor:quote:short-->.",
    )
    assert lint_file(p) == []


def test_quote_exactly_25_words_passes(tmp_path: Path):
    twenty_five = "%20".join(["word"] * 25)
    p = write(
        tmp_path,
        f"Smith (2024) <!--ref:smith2024--><!--anchor:quote:{twenty_five}-->",
    )
    assert lint_file(p) == []



def test_bare_ref_without_anchor_fails(tmp_path: Path):
    p = write(tmp_path, "Smith (2024) <!--ref:smith2024-->.")
    violations = lint_file(p)
    assert len(violations) == 1
    assert "without trailing anchor" in violations[0]
    assert "R-L3-1-A" in violations[0]


def test_orphan_anchor_without_ref_fails(tmp_path: Path):
    p = write(tmp_path, "Some prose <!--anchor:page:14--> and more.")
    violations = lint_file(p)
    assert len(violations) == 1
    assert "orphan anchor" in violations[0]


def test_invalid_anchor_kind_fails(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:url:https://example.com-->",
    )
    violations = lint_file(p)
    assert len(violations) >= 1


def test_quote_exceeding_25_words_fails(tmp_path: Path):
    twenty_six = "%20".join(["word"] * 26)
    p = write(
        tmp_path,
        f"Smith (2024) <!--ref:smith2024--><!--anchor:quote:{twenty_six}-->",
    )
    violations = lint_file(p)
    assert len(violations) == 1
    assert "exceeds 25 words" in violations[0]
    assert "R-L3-1-B" in violations[0]


def test_none_kind_anchor_passes_lint_but_gate_refuses(tmp_path: Path):
    p = write(tmp_path, "Smith (2024) <!--ref:smith2024--><!--anchor:none:-->")
    assert lint_file(p) == []


def test_missing_file_reports_violation(tmp_path: Path):
    p = tmp_path / "does-not-exist.md"
    violations = lint_file(p)
    assert len(violations) == 1
    assert "does not exist" in violations[0]



def test_quote_with_raw_double_hyphen_fails(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:foo--bar-->",
    )
    violations = lint_file(p)
    assert len(violations) >= 1
    assert any("raw `--`" in v and "F1" in v for v in violations)


def test_quote_with_encoded_hyphen_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:foo%2D%2Dbar-->",
    )
    assert lint_file(p) == []


def test_quote_with_single_raw_hyphen_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:foo-bar-->",
    )
    assert lint_file(p) == []



def test_ref_anchor_separated_by_single_space_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--> <!--anchor:page:12-->",
    )
    assert lint_file(p) == []


def test_ref_anchor_separated_by_multiple_spaces_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024-->    <!--anchor:page:12-->",
    )
    assert lint_file(p) == []


def test_ref_anchor_separated_by_newline_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024-->\n<!--anchor:page:12-->",
    )
    assert lint_file(p) == []


def test_ref_anchor_separated_by_newline_and_tab_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024-->\n\t<!--anchor:page:12-->",
    )
    assert lint_file(p) == []



def test_ref_inside_fenced_code_block_is_ignored(tmp_path: Path):
    p = write(
        tmp_path,
        "Some prose.\n\n"
        "```\n"
        "Example: Smith (2024) <!--ref:smith2024-->\n"
        "```\n\n"
        "After fence.",
    )
    assert lint_file(p) == []


def test_ref_outside_fence_still_lints(tmp_path: Path):
    p = write(
        tmp_path,
        "```\n"
        "Example inside fence: <!--ref:example-->\n"
        "```\n\n"
        "Bad outside: Smith (2024) <!--ref:smith2024-->.",
    )
    violations = lint_file(p)
    assert len(violations) == 1
    assert "smith2024" in violations[0]


def test_tilde_fenced_code_block_also_ignored(tmp_path: Path):
    p = write(
        tmp_path,
        "Prose.\n\n"
        "~~~\n"
        "Example: <!--ref:smith2024-->\n"
        "~~~\n",
    )
    assert lint_file(p) == []


def test_nested_html_comment_marker_in_quote_value_handled(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:%3C%21%2D%2Dtag%2D%2D%3E-->",
    )
    assert lint_file(p) == []



def test_contamination_2_token_suffix_with_valid_anchor_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024 ok CONTAMINATED-PREPRINT--><!--anchor:page:14-->",
    )
    assert lint_file(p) == []


def test_contamination_2_token_low_warn_combined_with_anchor_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024 LOW-WARN CONTAMINATED-PREPRINT+UNMATCHED--><!--anchor:page:14-->",
    )
    assert lint_file(p) == []


def test_contamination_2_token_ref_without_anchor_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024 ok CONTAMINATED-PREPRINT-->.",
    )
    violations = lint_file(p)
    assert len(violations) == 1
    assert "without trailing anchor" in violations[0]



def test_empty_page_anchor_fails(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:page:-->",
    )
    violations = lint_file(p)
    assert len(violations) == 1
    assert "empty anchor value" in violations[0]
    assert "F9" in violations[0]


def test_empty_quote_anchor_fails(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:-->",
    )
    violations = lint_file(p)
    assert len(violations) == 1
    assert "empty anchor value" in violations[0]


def test_empty_section_anchor_fails(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:section:-->",
    )
    violations = lint_file(p)
    assert len(violations) == 1
    assert "empty anchor value" in violations[0]


def test_whitespace_only_value_fails(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:page:   -->",
    )
    violations = lint_file(p)
    assert len(violations) == 1
    assert "empty anchor value" in violations[0]


def test_empty_none_anchor_still_passes_lint(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:none:-->",
    )
    assert lint_file(p) == []



def test_quote_with_raw_arrow_close_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:foo-->bar-->",
    )
    violations = lint_file(p)
    assert any("F10" in v for v in violations), f"violations={violations}"


def test_quote_followed_by_normal_ref_still_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:short--> "
        "and Jones (2025) <!--ref:jones2025--><!--anchor:page:1-->",
    )
    assert lint_file(p) == []


def test_quote_with_single_arrow_ambiguous_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:foo-->bar.",
    )
    assert lint_file(p) == []



def test_anchor_after_arbitrary_html_comment_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "<!--note--><!--anchor:page:1-->",
    )
    violations = lint_file(p)
    assert any("orphan anchor" in v for v in violations), f"violations={violations}"


def test_anchor_after_3_token_malformed_ref_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "<!--ref:slug ok CONTAMINATED-PREPRINT EXTRA--><!--anchor:page:1-->",
    )
    violations = lint_file(p)
    assert any("orphan anchor" in v for v in violations), f"violations={violations}"


def test_anchor_after_well_formed_ref_still_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024 ok CONTAMINATED-PREPRINT--><!--anchor:page:1-->",
    )
    assert lint_file(p) == []



def test_malformed_ref_3_tokens_no_anchor_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024 ok CONTAMINATED-PREPRINT EXTRA-->.",
    )
    violations = lint_file(p)
    assert any("malformed ref" in v and "F14" in v for v in violations), \
        f"violations={violations}"


def test_malformed_ref_with_invalid_slug_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "(2024) <!--ref:2024smith ok-->.",
    )
    violations = lint_file(p)
    assert any("malformed ref" in v for v in violations), \
        f"violations={violations}"


def test_malformed_ref_4_tokens_with_anchor_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "<!--ref:smith2024 ok CONTAMINATED-PREPRINT EXTRA TOKEN--><!--anchor:page:1-->",
    )
    violations = lint_file(p)
    assert any("malformed ref" in v for v in violations), \
        f"violations={violations}"


def test_well_formed_ref_with_2_tokens_does_not_trigger_malformed(tmp_path: Path):
    p = write(
        tmp_path,
        "<!--ref:smith2024 ok CONTAMINATED-PREPRINT--><!--anchor:page:1-->",
    )
    assert lint_file(p) == []



def test_quote_with_single_hyphen_explicitly_allowed(tmp_path: Path):
    p = write(
        tmp_path,
        "Chen (2024) <!--ref:chen2024--><!--anchor:quote:AI-generated%20text-->",
    )
    assert lint_file(p) == []


def test_quote_with_triple_hyphen_must_encode_first_double(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:foo---bar-->",
    )
    violations = lint_file(p)
    assert any("raw `--`" in v for v in violations), f"violations={violations}"



def test_url_encoded_whitespace_page_anchor_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:page:%20%20-->",
    )
    violations = lint_file(p)
    assert any("empty anchor value" in v for v in violations), \
        f"violations={violations}"


def test_url_encoded_single_space_quote_anchor_caught(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:%20-->",
    )
    violations = lint_file(p)
    assert any("empty anchor value" in v for v in violations), \
        f"violations={violations}"


def test_url_encoded_real_content_passes(tmp_path: Path):
    p = write(
        tmp_path,
        "Smith (2024) <!--ref:smith2024--><!--anchor:quote:An%20excerpt-->",
    )
    assert lint_file(p) == []
