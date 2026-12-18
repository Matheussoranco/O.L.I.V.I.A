from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from scripts.check_v3_6_8_frontmatter_trust_schema import (
    check_entry,
    check_payload,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ENTRY_SCHEMA_PATH = REPO_ROOT / "shared" / "contracts" / "passport" / "literature_corpus_entry.schema.json"


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    with ENTRY_SCHEMA_PATH.open(encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def validator(schema: dict[str, Any]) -> Draft202012Validator:
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _minimal_entry(**overrides: Any) -> dict[str, Any]:
    base = {
        "citation_key": "smith2024",
        "title": "Sample title",
        "authors": [{"family": "Smith", "given": "Alex"}],
        "year": 2024,
        "source_pointer": "file:///fixture/smith2024.pdf",
    }
    base.update(overrides)
    return base




def test_schema_is_valid_draft_2020_12(schema: dict[str, Any]) -> None:
    Draft202012Validator.check_schema(schema)


def test_schema_includes_seven_v3_7_1_trust_fields(schema: dict[str, Any]) -> None:
    expected = {
        "source_acquired",
        "source_acquisition_date",
        "source_acquisition_path",
        "source_verified_against_original",
        "source_verification_method",
        "description_source",
        "description_last_audit",
    }
    assert expected.issubset(schema["properties"].keys()), (
        f"Missing trust fields: {expected - schema['properties'].keys()}"
    )
    assert "human_read_source" not in schema["properties"]
    assert "human_read_at" not in schema["properties"]


def test_schema_keeps_additional_properties_false(schema: dict[str, Any]) -> None:
    assert schema.get("additionalProperties") is False, (
        "additionalProperties: false is the contract that prevents adapters / "
        "consumer agents from sneaking human_read_* fields onto entries."
    )




def test_rule1_verified_true_with_acquired_true_and_valid_method_passes(validator) -> None:
    entry = _minimal_entry(
        source_acquired=True,
        source_verified_against_original=True,
        source_verification_method="codex_audit",
    )
    assert list(validator.iter_errors(entry)) == []
    assert check_entry(entry, "smith2024") == []


def test_rule1_verified_true_without_acquired_fails(validator) -> None:
    entry = _minimal_entry(
        source_acquired=False,
        source_verified_against_original=True,
        source_verification_method="codex_audit",
    )
    assert any(validator.iter_errors(entry))
    errors = check_entry(entry, "smith2024")
    assert any("Rule #1 violated" in e and "source_acquired=true" in e for e in errors)


def test_rule1_verified_true_with_method_none_fails(validator) -> None:
    entry = _minimal_entry(
        source_acquired=True,
        source_verified_against_original=True,
        source_verification_method="none",
    )
    assert any(validator.iter_errors(entry))
    errors = check_entry(entry, "smith2024")
    assert any("Rule #1" in e and "'none'" in e for e in errors)


def test_rule1_verified_true_missing_method_fails(validator) -> None:
    entry = _minimal_entry(
        source_acquired=True,
        source_verified_against_original=True,
    )
    assert any(validator.iter_errors(entry))
    errors = check_entry(entry, "smith2024")
    assert any("Rule #1" in e and "source_verification_method" in e for e in errors)


def test_rule1_verified_false_does_not_constrain_method(validator) -> None:
    entry = _minimal_entry(
        source_acquired=False,
        source_verified_against_original=False,
        source_verification_method="none",
        description_last_audit="none",
    )
    assert list(validator.iter_errors(entry)) == []
    assert check_entry(entry, "smith2024") == []




def test_rule2_acquired_false_with_audit_none_passes(validator) -> None:
    entry = _minimal_entry(
        source_acquired=False,
        description_last_audit="none",
    )
    assert list(validator.iter_errors(entry)) == []
    assert check_entry(entry, "smith2024") == []


def test_rule2_acquired_false_with_audit_null_fails(validator) -> None:
    entry = _minimal_entry(
        source_acquired=False,
        description_last_audit=None,
    )
    schema_errs = list(validator.iter_errors(entry))
    assert schema_errs, (
        "Schema must reject source_acquired=false + description_last_audit=null "
        "(round-6 closure: only literal 'none' is allowed)"
    )
    lint_errs = check_entry(entry, "smith2024")
    assert any(
        "Rule #2" in e and "literal sentinel string" in e for e in lint_errs
    ), f"Lint must surface literal-only enforcement; got: {lint_errs}"


def test_rule2_acquired_false_with_real_audit_round_fails(validator) -> None:
    entry = _minimal_entry(
        source_acquired=False,
        description_last_audit="round-3-codex",
    )
    assert any(validator.iter_errors(entry))
    errors = check_entry(entry, "smith2024")
    assert any("Rule #2" in e and "round-3-codex" in e for e in errors)


def test_rule2_acquired_false_with_missing_audit_field_fails(validator) -> None:
    entry = _minimal_entry(source_acquired=False)
    assert "description_last_audit" not in entry
    schema_errs = list(validator.iter_errors(entry))
    assert schema_errs, (
        "Schema must reject source_acquired=false with missing "
        "description_last_audit (Rule #2 REQUIRES is strict)"
    )
    lint_errs = check_entry(entry, "smith2024")
    assert any(
        "Rule #2" in e and "is missing" in e for e in lint_errs
    ), f"Lint must surface missing-field violation; got: {lint_errs}"


def test_description_source_accepts_arbitrary_bibliography_revision(validator) -> None:
    for v in ["bibliography_v0", "bibliography_v4", "bibliography_v17", "bibliography_v999"]:
        entry = _minimal_entry(description_source=v)
        assert list(validator.iter_errors(entry)) == [], (
            f"description_source={v!r} should validate against the "
            f"`bibliography_v<n>` template"
        )


def test_description_source_still_accepts_canonical_values(validator) -> None:
    for v in ["original_pdf", "secondary_summary", "bibliography_v1"]:
        entry = _minimal_entry(description_source=v)
        assert list(validator.iter_errors(entry)) == [], (
            f"description_source={v!r} (canonical) must validate"
        )


def test_description_source_rejects_unrelated_strings(validator) -> None:
    for v in ["bib_v1", "bibliography_vX", "bibliography", "other"]:
        entry = _minimal_entry(description_source=v)
        assert list(validator.iter_errors(entry)), (
            f"description_source={v!r} should be rejected by the pattern"
        )


def test_rule2_acquired_true_with_real_audit_round_passes(validator) -> None:
    entry = _minimal_entry(
        source_acquired=True,
        source_verified_against_original=False,
        source_verification_method="none",
        description_last_audit="round-3-codex",
    )
    assert list(validator.iter_errors(entry)) == []
    assert check_entry(entry, "smith2024") == []




def test_rule3_literal_human_read_source_rejected_by_schema(validator) -> None:
    entry = _minimal_entry(human_read_source=True)
    errs = list(validator.iter_errors(entry))
    assert errs, "schema must reject literal human_read_source via additionalProperties: false"
    assert any("human_read_source" in str(e.message) for e in errs)


def test_rule3_literal_human_read_source_rejected_by_lint() -> None:
    entry = _minimal_entry(human_read_source=True)
    errors = check_entry(entry, "smith2024")
    assert any(
        "Rule #3" in e and "human_read_source" in e and "§3.6 peer file" in e
        for e in errors
    )


def test_rule3_literal_human_read_at_rejected(validator) -> None:
    entry = _minimal_entry(human_read_at="2026-05-07T00:00:00Z")
    assert any(validator.iter_errors(entry))
    errors = check_entry(entry, "smith2024")
    assert any("Rule #3" in e and "human_read_at" in e for e in errors)




def test_check_payload_handles_passport_shape() -> None:
    payload = {
        "literature_corpus": [
            _minimal_entry(citation_key="ok2024"),
            _minimal_entry(citation_key="bad2024", human_read_source=True),
        ]
    }
    failures = check_payload(payload, "<test>")
    assert any("bad2024" in f for f in failures)
    assert all("ok2024" not in f or "Rule" not in f for f in failures)


def test_check_payload_handles_bare_entry() -> None:
    entry = _minimal_entry(human_read_source=True)
    failures = check_payload(entry, "<test>")
    assert any("Rule #3" in f for f in failures)


def test_check_payload_handles_bare_entry_list() -> None:
    payload = [_minimal_entry(citation_key="x", human_read_source=True)]
    failures = check_payload(payload, "<test>")
    assert any("Rule #3" in f for f in failures)


def test_check_payload_clean_passport_returns_empty() -> None:
    payload = {"literature_corpus": [_minimal_entry()]}
    assert check_payload(payload, "<test>") == []




def test_v3_10_schema_includes_three_venue_fields(schema: dict[str, Any]) -> None:
    expected = {"venue_type", "venue_type_provenance", "venue_type_source"}
    assert expected.issubset(schema["properties"].keys()), (
        f"Missing v3.10 venue fields: {expected - schema['properties'].keys()}"
    )


def test_v3_10_venue_type_enum_includes_unknown_member(schema: dict[str, Any]) -> None:
    enum = schema["properties"]["venue_type"]["enum"]
    assert "unknown" in enum
    assert set(enum) == {
        "journal-article", "conference-paper", "book", "chapter",
        "dissertation", "preprint", "report", "dataset", "other", "unknown",
    }


def test_v3_10_provenance_rejects_inferred_values(schema: dict[str, Any]) -> None:
    enum = schema["properties"]["venue_type_provenance"]["enum"]
    assert "openalex_inferred" not in enum
    assert "crossref_inferred" not in enum
    assert set(enum) == {
        "adapter_declared", "user_declared", "trusted_source_declared", "unknown",
    }


def test_v3_10_venue_known_type_with_declared_provenance_passes(validator) -> None:
    entry = _minimal_entry(
        venue_type="journal-article", venue_type_provenance="adapter_declared"
    )
    assert list(validator.iter_errors(entry)) == []


def test_v3_10_venue_provenance_inferred_value_fails(validator) -> None:
    entry = _minimal_entry(
        venue_type="journal-article", venue_type_provenance="openalex_inferred"
    )
    assert any(validator.iter_errors(entry))


def test_v3_10_venue_unknown_type_with_declared_provenance_fails(validator) -> None:
    entry = _minimal_entry(
        venue_type="unknown", venue_type_provenance="adapter_declared"
    )
    assert any(validator.iter_errors(entry))


def test_v3_10_venue_unknown_type_with_unknown_provenance_passes(validator) -> None:
    entry = _minimal_entry(venue_type="unknown", venue_type_provenance="unknown")
    assert list(validator.iter_errors(entry)) == []


def test_v3_10_venue_known_type_with_unknown_provenance_passes(validator) -> None:
    entry = _minimal_entry(
        venue_type="journal-article", venue_type_provenance="unknown"
    )
    assert list(validator.iter_errors(entry)) == []


def test_v3_10_venue_type_present_provenance_absent_fails(validator) -> None:
    entry = _minimal_entry(venue_type="journal-article")
    assert any(validator.iter_errors(entry))


def test_v3_10_venue_provenance_present_type_absent_fails(validator) -> None:
    entry = _minimal_entry(venue_type_provenance="adapter_declared")
    assert any(validator.iter_errors(entry))


def test_v3_10_venue_absent_both_passes_legacy(validator) -> None:
    entry = _minimal_entry()
    assert list(validator.iter_errors(entry)) == []


def test_v3_10_trusted_source_declared_requires_venue_type_source(validator) -> None:
    entry = _minimal_entry(
        venue_type="journal-article", venue_type_provenance="trusted_source_declared"
    )
    assert any(validator.iter_errors(entry))


def test_v3_10_trusted_source_declared_with_source_passes(validator) -> None:
    entry = _minimal_entry(
        venue_type="journal-article",
        venue_type_provenance="trusted_source_declared",
        venue_type_source="publisher metadata feed",
    )
    assert list(validator.iter_errors(entry)) == []


def test_v3_10_venue_type_source_empty_string_fails(validator) -> None:
    entry = _minimal_entry(
        venue_type="journal-article",
        venue_type_provenance="trusted_source_declared",
        venue_type_source="",
    )
    assert any(validator.iter_errors(entry))


def test_v3_10_venue_mutation_one_way_rule_is_load_bearing(schema: dict[str, Any]) -> None:
    import copy
    mutated = copy.deepcopy(schema)
    target = "venue_type == unknown ⟹ venue_type_provenance == unknown"
    found = False
    for branch in mutated["allOf"]:
        if isinstance(branch.get("description"), str) and "venue_type == unknown" in branch["description"]:
            branch["then"] = {}
            found = True
            break
    assert found, "could not locate the unknown-type one-way branch to mutate"
    v = Draft202012Validator(mutated)
    bad = _minimal_entry(venue_type="unknown", venue_type_provenance="adapter_declared")
    assert list(v.iter_errors(bad)) == [], (
        "after neutering the one-way branch the violating entry must validate; "
        "if it still fails, the branch was not the thing enforcing the rule"
    )
    assert any(Draft202012Validator(schema).iter_errors(bad))


def test_v3_10_venue_mutation_trusted_source_required_is_load_bearing(schema: dict[str, Any]) -> None:
    import copy
    mutated = copy.deepcopy(schema)
    found = False
    for branch in mutated["allOf"]:
        if isinstance(branch.get("description"), str) and "trusted_source_declared" in branch["description"]:
            branch["then"] = {}
            found = True
            break
    assert found, "could not locate the trusted_source_declared branch to mutate"
    v = Draft202012Validator(mutated)
    bad = _minimal_entry(
        venue_type="journal-article", venue_type_provenance="trusted_source_declared"
    )
    assert list(v.iter_errors(bad)) == []
    assert any(Draft202012Validator(schema).iter_errors(bad))




def test_v3_11_contamination_signals_accepts_arxiv_unmatched(validator) -> None:
    entry = _minimal_entry(
        contamination_signals={"arxiv_unmatched": True}
    )
    assert list(validator.iter_errors(entry)) == [], (
        "a non-manual entry carrying arxiv_unmatched must validate"
    )


def test_v3_11_contamination_signals_arxiv_unmatched_rejects_non_bool(
    validator,
) -> None:
    entry = _minimal_entry(
        contamination_signals={"arxiv_unmatched": "yes"}
    )
    assert any(validator.iter_errors(entry)), (
        "arxiv_unmatched must reject a non-boolean value"
    )


def test_v3_11_contamination_signals_keeps_additional_properties_false(
    validator,
) -> None:
    entry = _minimal_entry(
        contamination_signals={"made_up_signal": True}
    )
    assert any(validator.iter_errors(entry)), (
        "contamination_signals must reject unknown fields "
        "(additionalProperties: false)"
    )


def test_v3_11_manual_entry_with_arxiv_unmatched_fails(validator) -> None:
    entry = _minimal_entry(
        obtained_via="manual",
        contamination_signals={"arxiv_unmatched": True},
    )
    assert any(validator.iter_errors(entry)), (
        "a manual entry carrying arxiv_unmatched must FAIL the not-rule"
    )


def test_v3_11_manual_entry_not_rule_covers_v3_9_0_triplet(validator) -> None:
    for field in (
        "semantic_scholar_unmatched",
        "openalex_unmatched",
        "crossref_unmatched",
    ):
        entry = _minimal_entry(
            obtained_via="manual",
            contamination_signals={field: True},
        )
        assert any(validator.iter_errors(entry)), (
            f"a manual entry carrying {field} must FAIL the not-rule"
        )


def test_v3_11_manual_entry_keeps_preprint_signal_allowed(validator) -> None:
    entry = _minimal_entry(
        obtained_via="manual",
        contamination_signals={"preprint_post_llm_inflection": True},
    )
    assert list(validator.iter_errors(entry)) == [], (
        "a manual entry carrying only the preprint heuristic must validate"
    )




def test_existing_v3_6_4_fixtures_still_pass() -> None:
    import yaml
    examples_root = REPO_ROOT / "scripts" / "adapters" / "examples"
    fixtures = list(examples_root.rglob("expected_passport.yaml"))
    assert fixtures, "fixture set unexpectedly empty"
    for path in fixtures:
        with path.open(encoding="utf-8") as f:
            payload = yaml.safe_load(f)
        failures = check_payload(payload, str(path.relative_to(REPO_ROOT)))
        assert failures == [], (
            f"v3.6.4 fixture {path.relative_to(REPO_ROOT)} must remain valid "
            f"under v3.7.1 schema; got: {failures}"
        )
