from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.check_v3_10_policy import (
    parse_ref_marker,
    marker_triggers_refusal,
    any_marker_triggers_refusal,
    assert_venue_type_source_clean,
    check_entry_schema,
    check_terminal_policies_schema,
    check_finalizer_prompt,
    check_formatter_prompt,
    DEFAULT_ENTRY_SCHEMA,
    DEFAULT_TP_SCHEMA,
    DEFAULT_FORMATTER,
    DEFAULT_ORCHESTRATOR,
)



def test_marker_terminal_co_emit_parses_and_refuses():
    marker = ("<!--ref:smith2024 ok CONTAMINATED-PREPRINT+TRIANGULATION-UNMATCHED "
              "TERMINAL-BLOCK severity=HIGH-BLOCK policy=contamination_triangulation "
              "reason=k3_all_indexes_unmatched mode=strict "
              "policy_hash=contamination_triangulation.strict-->")
    pm = parse_ref_marker(marker)
    assert pm is not None
    assert pm.slug == "smith2024"
    assert pm.base_status == "ok"
    assert pm.advisory_suffix == "CONTAMINATED-PREPRINT+TRIANGULATION-UNMATCHED"
    assert pm.terminal is True
    assert pm.is_high_block is True
    assert pm.policy == "contamination_triangulation"
    assert pm.reason == "k3_all_indexes_unmatched"
    assert pm.mode == "strict"
    assert pm.policy_hash == "contamination_triangulation.strict"
    assert pm.is_legacy is False
    assert marker_triggers_refusal(marker) is True


def test_marker_terminal_without_advisory_suffix_parses():
    marker = ("<!--ref:smith2024 ok TERMINAL-BLOCK severity=HIGH-BLOCK "
              "policy=contamination_triangulation reason=k3_all_indexes_unmatched "
              "mode=strict_articles_only policy_hash=contamination_triangulation.strict_articles_only-->")
    pm = parse_ref_marker(marker)
    assert pm.advisory_suffix is None
    assert pm.terminal is True
    assert pm.mode == "strict_articles_only"
    assert marker_triggers_refusal(marker) is True


def test_marker_citation_existence_terminal_parses_and_refuses():
    marker = ("<!--ref:bogus2024 ok TERMINAL-BLOCK severity=HIGH-BLOCK "
              "policy=citation_existence reason=lookup_verified_false mode=strict "
              "policy_hash=citation_existence.strict-->")
    pm = parse_ref_marker(marker)
    assert pm is not None
    assert pm.base_status == "ok"
    assert pm.advisory_suffix is None
    assert pm.terminal is True
    assert pm.is_high_block is True
    assert pm.policy == "citation_existence"
    assert pm.reason == "lookup_verified_false"
    assert pm.mode == "strict"
    assert pm.policy_hash == "citation_existence.strict"
    assert pm.unknown_tokens == []
    assert marker_triggers_refusal(marker) is True


def test_marker_dual_policy_co_emit_parses_and_refuses():
    marker = ("<!--ref:both2024 LOW-WARN CONTAMINATED-TRIANGULATION-UNMATCHED "
              "TERMINAL-BLOCK severity=HIGH-BLOCK policy=contamination_triangulation "
              "reason=k3_all_indexes_unmatched mode=strict "
              "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
              "reason=lookup_verified_false mode=strict "
              "policy_hash=citation_existence.strict+contamination_triangulation.strict-->")
    assert marker_triggers_refusal(marker) is True


def test_marker_non_terminal_advisory_parses_no_refuse():
    marker = ("<!--ref:smith2024 LOW-WARN CONTAMINATED-TRIANGULATION-UNMATCHED "
              "policy_hash=contamination_triangulation.strict-->")
    pm = parse_ref_marker(marker)
    assert pm.advisory_suffix == "CONTAMINATED-TRIANGULATION-UNMATCHED"
    assert pm.terminal is False
    assert pm.is_high_block is False
    assert pm.policy_hash == "contamination_triangulation.strict"
    assert pm.is_legacy is False
    assert marker_triggers_refusal(marker) is False


def test_marker_non_terminal_clean_parses_no_refuse():
    marker = "<!--ref:smith2024 ok policy_hash=contamination_triangulation.strict-->"
    pm = parse_ref_marker(marker)
    assert pm.base_status == "ok"
    assert pm.advisory_suffix is None
    assert pm.terminal is False
    assert pm.policy_hash == "contamination_triangulation.strict"
    assert marker_triggers_refusal(marker) is False


def test_marker_legacy_no_stamp_recognized():
    marker = "<!--ref:smith2024 LOW-WARN CONTAMINATED-TRIANGULATION-UNMATCHED-->"
    pm = parse_ref_marker(marker)
    assert pm.policy_hash is None
    assert pm.terminal is False
    assert pm.is_legacy is True
    assert marker_triggers_refusal(marker) is False


def test_bare_prose_high_block_does_not_refuse():
    prose = "The reviewer wrote: this section is a HIGH-BLOCK risk for the argument."
    assert parse_ref_marker(prose) is None
    assert marker_triggers_refusal(prose) is False


def test_stripped_stamp_but_high_block_still_refuses():
    marker = ("<!--ref:smith2024 ok TERMINAL-BLOCK severity=HIGH-BLOCK "
              "policy=contamination_triangulation reason=k3_all_indexes_unmatched mode=strict-->")
    pm = parse_ref_marker(marker)
    assert pm.policy_hash is None
    assert pm.is_high_block is True
    assert marker_triggers_refusal(marker) is True



def test_marker_without_base_status_is_malformed():
    pm = parse_ref_marker("<!--ref:smith2024 policy_hash=contamination_triangulation.strict-->")
    assert pm is not None
    assert pm.base_status is None
    assert pm.is_well_formed is False


def test_marker_with_unknown_residual_token_is_malformed():
    pm = parse_ref_marker(
        "<!--ref:smith2024 ok bogus_token policy_hash=contamination_triangulation.strict-->"
    )
    assert pm.unknown_tokens == ["bogus_token"]
    assert pm.is_well_formed is False


def test_terminal_marker_without_high_block_is_malformed():
    pm = parse_ref_marker("<!--ref:smith2024 ok TERMINAL-BLOCK policy_hash=x-->")
    assert pm.terminal is True
    assert pm.severity is None
    assert pm.is_well_formed is False


def test_terminal_marker_missing_metadata_fields_is_malformed():
    bare = parse_ref_marker("<!--ref:x ok TERMINAL-BLOCK severity=HIGH-BLOCK-->")
    assert bare.terminal is True and bare.is_high_block is True
    assert bare.is_well_formed is False

    full = parse_ref_marker(
        "<!--ref:x ok TERMINAL-BLOCK severity=HIGH-BLOCK "
        "policy=citation_existence reason=lookup_verified_false mode=strict "
        "policy_hash=citation_existence.strict-->"
    )
    assert full.is_well_formed is True

    parts = {
        "policy": "policy=citation_existence",
        "reason": "reason=lookup_verified_false",
        "mode": "mode=strict",
        "policy_hash": "policy_hash=citation_existence.strict",
    }
    for omit in parts:
        tokens = " ".join(v for k, v in parts.items() if k != omit)
        marker = f"<!--ref:x ok TERMINAL-BLOCK severity=HIGH-BLOCK {tokens}-->"
        pm = parse_ref_marker(marker)
        assert pm.is_well_formed is False, f"missing {omit} should be malformed: {marker}"

    blank = parse_ref_marker(
        "<!--ref:x ok TERMINAL-BLOCK severity=HIGH-BLOCK "
        "policy= reason= mode= policy_hash=-->"
    )
    assert blank.terminal is True and blank.is_high_block is True
    assert blank.is_well_formed is False
    for omit in parts:
        toks = " ".join((f"{k}=" if k == omit else v) for k, v in parts.items())
        pm = parse_ref_marker(f"<!--ref:x ok TERMINAL-BLOCK severity=HIGH-BLOCK {toks}-->")
        assert pm.is_well_formed is False, f"blank {omit} should be malformed"


def test_multi_terminal_block_per_block_validation(self_unused=None):
    masked = parse_ref_marker(
        "<!--ref:both ok TERMINAL-BLOCK severity=HIGH-BLOCK "
        "policy=contamination_triangulation reason=k3_all_indexes_unmatched "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
        "reason=lookup_verified_false mode=strict policy_hash=x-->"
    )
    assert masked.terminal_block_count == 2
    assert masked.is_well_formed is False

    full_dual = parse_ref_marker(
        "<!--ref:both LOW-WARN CONTAMINATED-TRIANGULATION-UNMATCHED "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=contamination_triangulation "
        "reason=k3_all_indexes_unmatched mode=strict "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
        "reason=lookup_verified_false mode=strict "
        "policy_hash=citation_existence.strict+contamination_triangulation.strict-->"
    )
    assert full_dual.terminal_block_count == 2
    assert full_dual.is_well_formed is True
    assert marker_triggers_refusal(
        "<!--ref:both LOW-WARN CONTAMINATED-TRIANGULATION-UNMATCHED "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=contamination_triangulation "
        "reason=k3_all_indexes_unmatched mode=strict "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
        "reason=lookup_verified_false mode=strict "
        "policy_hash=citation_existence.strict+contamination_triangulation.strict-->"
    ) is True

    no_hash = parse_ref_marker(
        "<!--ref:both ok TERMINAL-BLOCK severity=HIGH-BLOCK "
        "policy=contamination_triangulation reason=k3_all_indexes_unmatched mode=strict "
        "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
        "reason=lookup_verified_false mode=strict-->"
    )
    assert no_hash.is_well_formed is False


def test_well_formed_markers_pass():
    assert parse_ref_marker("<!--ref:smith2024 ok policy_hash=contamination_triangulation.strict-->").is_well_formed
    assert parse_ref_marker("<!--ref:smith2024 LOW-WARN-->").is_well_formed



def test_any_marker_refusal_catches_later_terminal_marker():
    doc = (
        "Some prose. <!--ref:a ok policy_hash=contamination_triangulation.strict--> more prose. "
        "<!--ref:b ok TERMINAL-BLOCK severity=HIGH-BLOCK policy=contamination_triangulation "
        "reason=k3_all_indexes_unmatched mode=strict policy_hash=contamination_triangulation.strict-->"
    )
    assert marker_triggers_refusal(doc) is False
    assert any_marker_triggers_refusal(doc) is True


def test_any_marker_refusal_false_when_all_clean():
    doc = "<!--ref:a ok--> text <!--ref:b LOW-WARN CONTAMINATED-PREPRINT-->"
    assert any_marker_triggers_refusal(doc) is False



def test_laundering_guard_rejects_lookup_index_source():
    for bad in ["OpenAlex", "crossref registry", "Semantic Scholar", "semantic_scholar"]:
        problems = assert_venue_type_source_clean(bad, "trusted_source_declared")
        assert problems, f"{bad!r} should be rejected as a laundered source"


def test_laundering_guard_rejects_empty_source():
    assert assert_venue_type_source_clean("", "trusted_source_declared")
    assert assert_venue_type_source_clean("   ", "trusted_source_declared")


def test_laundering_guard_accepts_legitimate_source():
    assert assert_venue_type_source_clean("publisher metadata feed", "trusted_source_declared") == []


def test_laundering_guard_inert_for_non_trusted_provenance():
    assert assert_venue_type_source_clean("OpenAlex", "adapter_declared") == []


def test_laundering_guard_word_boundary_no_false_positive():
    for ok in [
        "OpenAlexandria University Press",
        "crossreference publisher feed",
        "Semantic Scholarship Quarterly (a real journal)",
    ]:
        assert assert_venue_type_source_clean(ok, "trusted_source_declared") == [], (
            f"{ok!r} should pass — the index name only appears as a substring"
        )
    assert assert_venue_type_source_clean("the OpenAlex API", "trusted_source_declared")
    assert assert_venue_type_source_clean("Semantic-Scholar record", "trusted_source_declared")



def test_lint_passes_on_real_files():
    entry_schema = json.loads(DEFAULT_ENTRY_SCHEMA.read_text())
    tp_schema = json.loads(DEFAULT_TP_SCHEMA.read_text())
    orchestrator = DEFAULT_ORCHESTRATOR.read_text()
    formatter = DEFAULT_FORMATTER.read_text()
    assert check_entry_schema(entry_schema) == []
    assert check_terminal_policies_schema(tp_schema) == []
    assert check_finalizer_prompt(orchestrator) == []
    assert check_formatter_prompt(formatter) == []



@pytest.fixture()
def entry_schema():
    return json.loads(DEFAULT_ENTRY_SCHEMA.read_text())


@pytest.fixture()
def tp_schema():
    return json.loads(DEFAULT_TP_SCHEMA.read_text())


def test_mutation_inferred_provenance_fails(entry_schema):
    entry_schema["properties"]["venue_type_provenance"]["enum"].append("openalex_inferred")
    fails = check_entry_schema(entry_schema)
    assert any("openalex_inferred" in f for f in fails)


def test_mutation_terminal_policies_in_entry_schema_fails(entry_schema):
    entry_schema["properties"]["terminal_policies"] = {"type": "object"}
    fails = check_entry_schema(entry_schema)
    assert any("terminal_policies MUST NOT appear" in f for f in fails)


def test_mutation_missing_unknown_member_fails(entry_schema):
    entry_schema["properties"]["venue_type"]["enum"].remove("unknown")
    fails = check_entry_schema(entry_schema)
    assert any("unknown" in f for f in fails)


def test_mutation_dropping_pair_branch_fails(entry_schema):
    entry_schema["allOf"] = [
        b for b in entry_schema["allOf"]
        if not (isinstance(b, dict) and "trusted_source_declared" in b.get("description", ""))
    ]
    fails = check_entry_schema(entry_schema)
    assert any("trusted_source required" in f for f in fails)


def test_mutation_formatter_missing_citation_existence_advisory_fails():
    formatter = DEFAULT_FORMATTER.read_text()
    mutated = formatter.replace("## Citation Existence Advisory", "## Removed Section")
    fails = check_formatter_prompt(mutated)
    assert any("Citation Existence Advisor" in f or "C-V6(b)" in f for f in fails)


def test_mutation_formatter_advisory_not_in_provenance_summary_fails():
    formatter = DEFAULT_FORMATTER.read_text()
    header = "## Citation Existence Advisory"
    start = formatter.index(header)
    end = formatter.index("\n## ", start + len(header))
    section = formatter[start:end].replace("provenance_summary", "some_other_file")
    mutated = formatter[:start] + section + formatter[end:]
    assert "provenance_summary" in (formatter[:start] + formatter[end:])
    fails = check_formatter_prompt(mutated)
    assert any("provenance_summary" in f for f in fails)


def test_mutation_formatter_advisory_label_renamed_fails():
    formatter = DEFAULT_FORMATTER.read_text()
    header = "## Citation Existence Advisory"
    start = formatter.index(header)
    end = formatter.index("\n## ", start + len(header))
    section = formatter[start:end].replace(
        "`Citation Existence Advisories` section", "`Some Other` section"
    ).replace("Citation Existence Advisories", "Some Other Advisories")
    mutated = formatter[:start] + section + formatter[end:]
    fails = check_formatter_prompt(mutated)
    assert any("Citation Existence Advisories" in f for f in fails)


def test_mutation_temporal_strict_accepted_fails(tp_schema):
    tp_schema["properties"]["temporal_integrity"]["enum"].append("strict")
    fails = check_terminal_policies_schema(tp_schema)
    assert any("temporal_integrity must accept ONLY 'advisory'" in f for f in fails)


def test_mutation_contamination_enum_drift_fails(tp_schema):
    tp_schema["properties"]["contamination_triangulation"]["enum"].append("HIGH-BLOCK")
    fails = check_terminal_policies_schema(tp_schema)
    assert any("contamination_triangulation enum mismatch" in f for f in fails)


def test_mutation_strict_articles_only_missing_by_design_fn_fails():
    text = ("## Cite-Time Provenance Finalizer — v3.10 extension\n\n"
            "TERMINAL-BLOCK severity=HIGH-BLOCK policy_hash, sole policy evaluator, "
            "MUST NOT infer venue_type from index fields.\n\n"
            "strict_articles_only requires DOI present AND venue_type in "
            "{journal-article, conference-paper}.\n\n## Next")
    fails = check_finalizer_prompt(text)
    assert any("by-design false-negative" in f or "STAYS ADVISORY" in f for f in fails)


def test_mutation_finalizer_missing_terminal_block_fails():
    text = "## Cite-Time Provenance Finalizer — v3.10 extension\n\nNo terminal token here. policy_hash present, sole policy evaluator, severity=HIGH-BLOCK, MUST NOT infer venue_type from index fields.\n\n## Next"
    text = text.replace("severity=HIGH-BLOCK", "").replace("TERMINAL-BLOCK", "")
    fails = check_finalizer_prompt(text)
    assert any("TERMINAL-BLOCK" in f or "severity=HIGH-BLOCK" in f for f in fails)


def test_mutation_formatter_missing_stamp_only_fails():
    text = ("## Cite-Time Terminal Policy Gate (v3.10)\n\n"
            "Gate 1 freshness, Gate 2 refusal, STALE-POLICY-EVALUATION, severity=HIGH-BLOCK, "
            "in plain prose.\n\n## Next")
    fails = check_formatter_prompt(text)
    assert any("STAMP-ONLY" in f or "MUST NOT re-evaluate" in f for f in fails)



def test_mutation_citation_existence_enum_drift_fails(tp_schema):
    tp_schema["properties"]["citation_existence"]["enum"].append("strict_articles_only")
    fails = check_terminal_policies_schema(tp_schema)
    assert any("citation_existence enum mismatch" in f for f in fails)


def test_mutation_citation_existence_json_schema_default_fails(tp_schema):
    tp_schema["properties"]["citation_existence"]["default"] = "advisory"
    fails = check_terminal_policies_schema(tp_schema)
    assert any("citation_existence MUST NOT carry a JSON-Schema `default`" in f for f in fails)


def test_mutation_finalizer_missing_citation_existence_token_fails():
    text = ("## Cite-Time Provenance Finalizer — v3.10 extension\n\n"
            "TERMINAL-BLOCK severity=HIGH-BLOCK policy_hash present, sole policy "
            "evaluator, MUST NOT infer venue_type from index fields. Recompute each "
            "pass.\n\n## Next")
    fails = check_finalizer_prompt(text)
    assert any("policy=citation_existence" in f or "reason=lookup_verified_false" in f
               for f in fails)


def test_mutation_finalizer_citation_existence_without_recompute_fails():
    text = ("## Cite-Time Provenance Finalizer — v3.10 extension\n\n"
            "TERMINAL-BLOCK severity=HIGH-BLOCK policy=citation_existence "
            "reason=lookup_verified_false policy_hash present, sole policy evaluator, "
            "MUST NOT infer venue_type from index fields.\n\n## Next")
    fails = check_finalizer_prompt(text)
    assert any("recompute-each-pass" in f for f in fails)
