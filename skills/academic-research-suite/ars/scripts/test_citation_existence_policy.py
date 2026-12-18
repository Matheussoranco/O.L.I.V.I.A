#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from scripts.check_v3_10_policy import (
    parse_ref_marker,
    any_marker_triggers_refusal,
    check_terminal_policies_schema,
    check_finalizer_prompt,
    _extract_section,
    V3_10_FINALIZER_HEADER,
    DEFAULT_TP_SCHEMA,
    DEFAULT_ORCHESTRATOR,
    DEFAULT_FORMATTER,
)
from scripts.citation_verification_summary import reduce_lookup_verified



def _ro(**overrides):
    ro = {r: {"status": "skipped", "queried_by": None}
          for r in ("crossref", "openalex", "semantic_scholar", "arxiv")}
    for k, v in overrides.items():
        ro[k] = v if isinstance(v, dict) else {"status": v[0], "queried_by": v[1]}
    return ro



_ADVISORY = "advisory"


_CITATION_TIME_KEYS = frozenset({
    "contamination_triangulation", "citation_existence", "temporal_integrity",
})


def policy_hash_slug(terminal_policies: dict | None) -> str | None:
    tp = terminal_policies or {}
    non_advisory = sorted(
        f"{k}.{v}" for k, v in tp.items()
        if v != _ADVISORY and k in _CITATION_TIME_KEYS
    )
    if not non_advisory:
        return None
    return "+".join(non_advisory)


def would_terminal_block(lookup_verified: str, citation_existence: str) -> bool:
    return citation_existence == "strict" and lookup_verified == "false"


def citation_existence_terminal_token(policy_hash: str) -> str:
    return (
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
        f"reason=lookup_verified_false mode=strict policy_hash={policy_hash}"
    )



@pytest.fixture(scope="module")
def tp_schema():
    with DEFAULT_TP_SCHEMA.open(encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def tp_validator(tp_schema):
    Draft202012Validator.check_schema(tp_schema)
    return Draft202012Validator(tp_schema)


def test_schema_citation_existence_enum_closed(tp_schema):
    enum = tp_schema["properties"]["citation_existence"]["enum"]
    assert set(enum) == {"advisory", "strict"}


def test_schema_citation_existence_no_strict_articles_only(tp_validator):
    errs = list(tp_validator.iter_errors({"citation_existence": "strict_articles_only"}))
    assert errs, "citation_existence must reject strict_articles_only"


def test_schema_citation_existence_no_json_schema_default(tp_schema):
    assert "default" not in tp_schema["properties"]["citation_existence"]


def test_schema_object_stays_closed_with_new_key(tp_validator):
    errs = list(tp_validator.iter_errors(
        {"citation_existence": "strict", "bogus_key": "x"}))
    assert errs, "terminal_policies must stay a closed object"


def test_schema_advisory_and_strict_both_valid(tp_validator):
    assert list(tp_validator.iter_errors({"citation_existence": "advisory"})) == []
    assert list(tp_validator.iter_errors({"citation_existence": "strict"})) == []


def test_lint_helper_accepts_citation_existence(tp_schema):
    assert check_terminal_policies_schema(tp_schema) == []



def test_citation_existence_terminal_marker_parses_and_refuses():
    marker = (
        f"<!--ref:bogus2024 ok "
        f"{citation_existence_terminal_token('citation_existence.strict')}-->")
    pm = parse_ref_marker(marker)
    assert pm is not None
    assert pm.slug == "bogus2024"
    assert pm.base_status == "ok"
    assert pm.terminal is True
    assert pm.is_high_block is True
    assert pm.policy == "citation_existence"
    assert pm.reason == "lookup_verified_false"
    assert pm.mode == "strict"
    assert pm.policy_hash == "citation_existence.strict"
    assert pm.is_well_formed is True
    assert any_marker_triggers_refusal(marker) is True


def test_citation_existence_advisory_marker_does_not_refuse():
    marker = "<!--ref:unindexed2019 LOW-WARN-->"
    pm = parse_ref_marker(marker)
    assert pm.is_high_block is False
    assert any_marker_triggers_refusal(marker) is False


def test_two_policy_co_emit_dedupes_to_one_affected_ref():
    marker = (
        "<!--ref:doublefail2024 LOW-WARN CONTAMINATED-TRIANGULATION-UNMATCHED "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=contamination_triangulation "
        "reason=k3_all_indexes_unmatched mode=strict "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
        "reason=lookup_verified_false mode=strict "
        "policy_hash=citation_existence.strict+contamination_triangulation.strict-->")
    pm = parse_ref_marker(marker)
    assert pm is not None
    assert pm.is_high_block is True
    assert any_marker_triggers_refusal(marker) is True
    affected = {pm.slug}
    assert len(affected) == 1


def test_bare_prose_citation_existence_token_does_not_refuse():
    prose = ("The reviewer noted a TERMINAL-BLOCK severity=HIGH-BLOCK "
             "policy=citation_existence concern in passing.")
    assert parse_ref_marker(prose) is None
    assert any_marker_triggers_refusal(prose) is False



def test_reducer_case_a_id_keyed_unmatched_is_false():
    assert reduce_lookup_verified(_ro(crossref=("unmatched", "id"))) == "false"


def test_reducer_case_a_title_only_unmatched_is_unresolvable_not_false():
    assert reduce_lookup_verified(_ro(crossref=("unmatched", "title"))) == "unresolvable"


def test_reducer_case_f_manual_all_skipped_is_unresolvable():
    assert reduce_lookup_verified(_ro()) == "unresolvable"


def test_reducer_matched_wins_is_true():
    assert reduce_lookup_verified(
        _ro(crossref=("matched", "id"), openalex=("unmatched", "id"))) == "true"



def test_oracle_b_d_advisory_never_blocks():
    assert would_terminal_block("false", "advisory") is False
    assert would_terminal_block("false", _ADVISORY) is False


def test_oracle_c_d_strict_blocks_only_false():
    assert would_terminal_block("false", "strict") is True
    assert would_terminal_block("unresolvable", "strict") is False
    assert would_terminal_block("true", "strict") is False


def test_oracle_f_unresolvable_never_blocks_under_strict():
    assert would_terminal_block("unresolvable", "strict") is False


def test_oracle_slug_single_policy():
    assert policy_hash_slug({"citation_existence": "strict"}) == "citation_existence.strict"


def test_oracle_slug_two_policies_sorted_by_key():
    slug = policy_hash_slug({
        "citation_existence": "strict",
        "contamination_triangulation": "strict",
    })
    assert slug == "citation_existence.strict+contamination_triangulation.strict"


def test_oracle_slug_advisory_key_omitted():
    assert policy_hash_slug({
        "citation_existence": "advisory",
        "contamination_triangulation": "strict",
    }) == "contamination_triangulation.strict"


def test_oracle_slug_all_advisory_is_none():
    assert policy_hash_slug({"citation_existence": "advisory"}) is None
    assert policy_hash_slug({}) is None
    assert policy_hash_slug(None) is None


def test_oracle_slug_submission_package_never_enters():
    assert policy_hash_slug({"submission_package": "strict"}) is None
    assert policy_hash_slug({
        "submission_package": "strict",
        "citation_existence": "strict",
    }) == "citation_existence.strict"


def test_oracle_h_recompute_is_pure_no_cache():
    summary_false = reduce_lookup_verified(_ro(crossref=("unmatched", "id")))
    assert reduce_lookup_verified(_ro(crossref=("unmatched", "id"))) == summary_false
    assert would_terminal_block(summary_false, "advisory") is False
    assert would_terminal_block(summary_false, "strict") is True
    assert policy_hash_slug({"citation_existence": "advisory"}) is None
    assert policy_hash_slug({"citation_existence": "strict"}) == "citation_existence.strict"



@pytest.fixture(scope="module")
def orchestrator_text():
    return DEFAULT_ORCHESTRATOR.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def formatter_text():
    return DEFAULT_FORMATTER.read_text(encoding="utf-8")


def test_finalizer_prompt_declares_citation_existence_terminal(orchestrator_text):
    assert "policy=citation_existence" in orchestrator_text
    assert "reason=lookup_verified_false" in orchestrator_text
    assert "citation_existence" in orchestrator_text


def test_finalizer_prompt_declares_recompute_each_pass(orchestrator_text):
    assert "citation_existence" in orchestrator_text
    lowered = orchestrator_text.lower()
    assert "recompute" in lowered or "re-evaluat" in lowered or "recomputed" in lowered


def test_finalizer_lint_passes_with_citation_existence(orchestrator_text):
    assert check_finalizer_prompt(orchestrator_text) == []


def test_formatter_has_no_per_policy_citation_existence_refusal(formatter_text):
    assert "severity=HIGH-BLOCK" in formatter_text
    assert "Rule 12" not in formatter_text
    assert "rule 12" not in formatter_text



def test_mutation_M1_title_only_as_false_must_fail_case_a():
    def trivial_reduce_unmatched_is_false(ro):
        outcomes = [v or {} for v in ro.values()]
        applicable = [o for o in outcomes if o.get("status") != "skipped"]
        if any(o.get("status") == "matched" for o in applicable):
            return "true"
        if any(o.get("status") == "unmatched" for o in applicable):
            return "false"
        return "unresolvable"

    title_only = _ro(crossref=("unmatched", "title"))
    assert reduce_lookup_verified(title_only) == "unresolvable"
    assert trivial_reduce_unmatched_is_false(title_only) == "false"
    with pytest.raises(AssertionError):
        assert trivial_reduce_unmatched_is_false(title_only) == "unresolvable"


def test_mutation_M2_accept_all_ignores_policy_must_fail_case_d():
    real = DEFAULT_ORCHESTRATOR.read_text(encoding="utf-8")
    section = _extract_section(real, V3_10_FINALIZER_HEADER)
    strict_line = next(
        ln for ln in section.splitlines()
        if "policy=citation_existence" in ln and "appends the terminal token" in ln
    )
    widened_line = strict_line.replace(
        "when `terminal_policies.citation_existence == strict` AND the ref's "
        "`lookup_verified == false`,",
        "when citation-existence is enabled,",
    )
    assert widened_line != strict_line, "fixture drift: strict-line predicate text changed"
    mutated_prompt = real.replace(strict_line, widened_line)
    fails = check_finalizer_prompt(mutated_prompt)
    assert any("strict-only gate predicate" in f for f in fails), (
        "check_finalizer_prompt must flag a widened strict promotion rule even when "
        "sibling paragraphs still carry the predicate strings (the bypass codex caught)")
    assert check_finalizer_prompt(real) == []

    def trivial_accept_all(lookup_verified, citation_existence):
        return False
    assert would_terminal_block("false", "strict") is True
    assert trivial_accept_all("false", "strict") is False
