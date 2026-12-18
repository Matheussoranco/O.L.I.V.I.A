from pathlib import Path
import json
import pytest
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "shared/contracts/passport/literature_corpus_entry.schema.json"


def _load_schema():
    with SCHEMA_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def _validator(schema):
    return Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    )


def test_schema_file_exists():
    assert SCHEMA_PATH.exists(), f"schema missing at {SCHEMA_PATH}"


def test_schema_is_valid_draft_2020_12():
    schema = _load_schema()
    Draft202012Validator.check_schema(schema)


def test_required_set_matches_spec():
    schema = _load_schema()
    assert schema["required"] == [
        "citation_key",
        "title",
        "authors",
        "year",
        "source_pointer",
    ]


def test_additional_properties_is_false():
    schema = _load_schema()
    assert schema["additionalProperties"] is False


def test_valid_personal_author_entry_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024ai",
        "title": "AI assessment",
        "authors": [{"family": "Chen", "given": "Cindy"}],
        "year": 2024,
        "source_pointer": "https://doi.org/10.1234/xyz",
    }
    _validator(schema).validate(entry)


def test_valid_institution_author_entry_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "who2024report",
        "title": "World report",
        "authors": [{"literal": "World Health Organization"}],
        "year": 2024,
        "source_pointer": "https://www.who.int/report",
    }
    _validator(schema).validate(entry)


def test_missing_required_field_fails():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024ai",
        "title": "AI assessment",
        "year": 2024,
        "source_pointer": "file:///x.pdf",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_author_must_be_either_personal_or_literal():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "bad2024",
        "title": "Bad author",
        "authors": [{}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_year_out_of_range_fails():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "old1",
        "title": "Ancient",
        "authors": [{"family": "X"}],
        "year": 999,
        "source_pointer": "file:///x.pdf",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_citation_key_pattern_rejects_leading_digit():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "2024chen",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_additional_property_fails():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
        "custom_field": "should_not_be_allowed",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_obtained_via_enum_constrained():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
        "obtained_via": "rubber-duck",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_obtained_via_other_without_adapter_name_fails():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
        "obtained_via": "other",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_obtained_via_other_with_adapter_name_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
        "obtained_via": "other",
        "adapter_name": "my-custom-adapter",
    }
    _validator(schema).validate(entry)


def test_obtained_via_known_value_does_not_require_adapter_name():
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
        "obtained_via": "folder-scan",
    }
    _validator(schema).validate(entry)


def test_invalid_obtained_at_format_fails():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
        "obtained_at": "not-a-date",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_valid_obtained_at_format_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
        "obtained_at": "2026-04-25T10:30:00Z",
    }
    _validator(schema).validate(entry)


def test_valid_arxiv_id_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "https://arxiv.org/abs/2401.12345",
        "arxiv_id": "2401.12345",
    }
    _validator(schema).validate(entry)


def test_valid_legacy_arxiv_id_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "niels1997",
        "title": "Legacy arXiv",
        "authors": [{"family": "Niels"}],
        "year": 1997,
        "source_pointer": "https://arxiv.org/abs/hep-th/9711200",
        "arxiv_id": "hep-th/9711200",
    }
    _validator(schema).validate(entry)


def test_invalid_arxiv_id_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = {
        "citation_key": "invalid2024",
        "title": "Bad arXiv",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "https://arxiv.org/abs/2401.12345",
        "arxiv_id": "arXiv:2401.12345",
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_valid_legacy_arxiv_id_with_version_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "hepth1997v2",
        "title": "Legacy arXiv versioned",
        "authors": [{"family": "C"}],
        "year": 1997,
        "source_pointer": "https://arxiv.org/abs/hep-th/9711200v2",
        "arxiv_id": "hep-th/9711200v2",
    }
    _validator(schema).validate(entry)


def test_valid_legacy_arxiv_id_with_subject_class_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "math0703087",
        "title": "Subject-class arXiv",
        "authors": [{"family": "C"}],
        "year": 2007,
        "source_pointer": "https://arxiv.org/abs/math.AG/0703087",
        "arxiv_id": "math.AG/0703087",
    }
    _validator(schema).validate(entry)


def test_valid_short_new_style_arxiv_id_passes():
    schema = _load_schema()
    entry = {
        "citation_key": "smallid0704",
        "title": "Short new-style arXiv",
        "authors": [{"family": "C"}],
        "year": 2007,
        "source_pointer": "https://arxiv.org/abs/0704.0001",
        "arxiv_id": "0704.0001",
    }
    _validator(schema).validate(entry)


def test_arxiv_id_is_optional():
    schema = _load_schema()
    entry = {
        "citation_key": "chen2024opt",
        "title": "Optional arXiv ID",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "https://doi.org/10.1234/xyz",
    }
    _validator(schema).validate(entry)



def _base_entry():
    return {
        "citation_key": "chen2024",
        "title": "T",
        "authors": [{"family": "C"}],
        "year": 2024,
        "source_pointer": "file:///x.pdf",
    }


def test_contamination_signals_absent_is_valid():
    schema = _load_schema()
    _validator(schema).validate(_base_entry())


def test_contamination_signals_empty_object_is_valid():
    schema = _load_schema()
    entry = _base_entry() | {"contamination_signals": {}}
    _validator(schema).validate(entry)


def test_contamination_signals_both_false_is_valid():
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {
            "preprint_post_llm_inflection": False,
            "semantic_scholar_unmatched": False,
        }
    }
    _validator(schema).validate(entry)


def test_contamination_signals_both_true_is_valid():
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {
            "preprint_post_llm_inflection": True,
            "semantic_scholar_unmatched": True,
        }
    }
    _validator(schema).validate(entry)


def test_contamination_signals_unknown_subfield_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {"unknown_signal": True}
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_contamination_signals_non_boolean_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {"preprint_post_llm_inflection": "yes"}
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)



def test_preprint_flag_true_with_year_before_2024_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "year": 2022,
        "contamination_signals": {"preprint_post_llm_inflection": True},
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_preprint_flag_true_with_year_2024_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "year": 2024,
        "contamination_signals": {"preprint_post_llm_inflection": True},
    }
    _validator(schema).validate(entry)


def test_preprint_flag_false_with_pre_2024_year_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "year": 2020,
        "contamination_signals": {"preprint_post_llm_inflection": False},
    }
    _validator(schema).validate(entry)


def test_preprint_flag_absent_with_pre_2024_year_passes():
    schema = _load_schema()
    entry = _base_entry() | {"year": 2020}
    _validator(schema).validate(entry)



def test_manual_entry_with_ss_unmatched_field_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "obtained_via": "manual",
        "contamination_signals": {"semantic_scholar_unmatched": True},
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_manual_entry_with_ss_unmatched_false_also_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "obtained_via": "manual",
        "contamination_signals": {"semantic_scholar_unmatched": False},
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_manual_entry_with_only_preprint_flag_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "year": 2024,
        "obtained_via": "manual",
        "contamination_signals": {"preprint_post_llm_inflection": True},
    }
    _validator(schema).validate(entry)


def test_non_manual_entry_with_ss_unmatched_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "obtained_via": "folder-scan",
        "contamination_signals": {"semantic_scholar_unmatched": True},
    }
    _validator(schema).validate(entry)




def test_contamination_signals_backfilled_at_valid_iso8601_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {
            "preprint_post_llm_inflection": False,
            "semantic_scholar_unmatched": False,
        },
        "contamination_signals_backfilled_at": "2026-05-15T10:30:00Z",
    }
    _validator(schema).validate(entry)


def test_contamination_signals_backfilled_at_absent_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {
            "preprint_post_llm_inflection": False,
            "semantic_scholar_unmatched": False,
        },
    }
    _validator(schema).validate(entry)


def test_contamination_signals_backfilled_at_non_string_rejected():
    import jsonschema

    schema = _load_schema()
    entry = _base_entry() | {"contamination_signals_backfilled_at": 1234567890}
    with pytest.raises(jsonschema.exceptions.ValidationError):
        _validator(schema).validate(entry)



def test_v3_9_0_openalex_unmatched_field_accepted():
    import jsonschema
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {
            "openalex_unmatched": True,
        }
    }
    _validator(schema).validate(entry)


def test_v3_9_0_crossref_unmatched_field_accepted():
    import jsonschema
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {
            "crossref_unmatched": False,
        }
    }
    _validator(schema).validate(entry)


def test_v3_9_0_all_four_contamination_fields_accepted():
    import jsonschema
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {
            "preprint_post_llm_inflection": False,
            "semantic_scholar_unmatched": True,
            "openalex_unmatched": True,
            "crossref_unmatched": True,
        },
        "year": 2024,
    }
    _validator(schema).validate(entry)


def test_v3_9_0_manual_entry_with_openalex_unmatched_rejected():
    import jsonschema
    schema = _load_schema()
    entry = _base_entry() | {
        "obtained_via": "manual",
        "contamination_signals": {"openalex_unmatched": True},
    }
    with pytest.raises(jsonschema.ValidationError):
        _validator(schema).validate(entry)


def test_v3_9_0_manual_entry_with_crossref_unmatched_rejected():
    import jsonschema
    schema = _load_schema()
    entry = _base_entry() | {
        "obtained_via": "manual",
        "contamination_signals": {"crossref_unmatched": False},
    }
    with pytest.raises(jsonschema.ValidationError):
        _validator(schema).validate(entry)


def test_v3_9_0_manual_entry_with_preprint_flag_passes():
    import jsonschema
    schema = _load_schema()
    entry = _base_entry() | {
        "obtained_via": "manual",
        "year": 2024,
        "venue": "arXiv",
        "contamination_signals": {"preprint_post_llm_inflection": True},
    }
    _validator(schema).validate(entry)




def test_511_omission_with_api_degraded_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signal_omissions": {
            "semantic_scholar_unmatched": "api_degraded",
        },
    }
    _validator(schema).validate(entry)


def test_511_omission_absent_stays_valid():
    schema = _load_schema()
    _validator(schema).validate(_base_entry())


def test_511_omission_unknown_reason_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signal_omissions": {
            "semantic_scholar_unmatched": "manual_exempt",
        },
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_511_omission_unknown_key_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signal_omissions": {
            "preprint_post_llm_inflection": "api_degraded",
        },
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_511_empty_omissions_object_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {"contamination_signal_omissions": {}}
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_511_manual_entry_with_omissions_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "obtained_via": "manual",
        "contamination_signal_omissions": {
            "semantic_scholar_unmatched": "api_degraded",
        },
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_511_signal_and_omission_for_same_key_rejected():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {"openalex_unmatched": True},
        "contamination_signal_omissions": {"openalex_unmatched": "api_degraded"},
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_511_signal_and_omission_different_keys_pass():
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signals": {"semantic_scholar_unmatched": False},
        "contamination_signal_omissions": {"openalex_unmatched": "api_degraded"},
    }
    _validator(schema).validate(entry)


def test_511_arxiv_omission_requires_arxiv_id():
    from jsonschema.exceptions import ValidationError
    schema = _load_schema()
    entry = _base_entry() | {
        "contamination_signal_omissions": {"arxiv_unmatched": "api_degraded"},
    }
    with pytest.raises(ValidationError):
        _validator(schema).validate(entry)


def test_511_arxiv_omission_with_arxiv_id_passes():
    schema = _load_schema()
    entry = _base_entry() | {
        "arxiv_id": "2401.00001",
        "contamination_signal_omissions": {"arxiv_unmatched": "api_degraded"},
    }
    _validator(schema).validate(entry)
