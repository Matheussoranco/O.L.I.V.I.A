import json
import shutil
from pathlib import Path

import pytest
import yaml

from scripts import check_evals_gold_set

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "check_evals_gold_set"
CLEAN_FIXTURE = FIXTURE_ROOT / "clean"


def _copy_clean(tmp_path: Path) -> Path:
    dest = tmp_path / "mutated"
    shutil.copytree(CLEAN_FIXTURE, dest)
    return dest


def test_clean_fixture_passes(tmp_path):
    target = _copy_clean(tmp_path)
    errors = check_evals_gold_set.validate(target)
    assert errors == [], f"clean fixture should pass; got: {errors}"


def test_i1_extra_tuple_file_caught(tmp_path):
    target = _copy_clean(tmp_path)
    extra = target / "tuples" / "999-extra.json"
    extra.write_text(json.dumps({
        "tuple_id": "999-extra",
        "kind": "valid_doi",
        "corpus_entry": {
            "citation_key": "Extra", "title": "x", "authors": ["x"], "year": 2023,
            "doi": "10.1/x", "venue": "x", "source_pointer": "https://doi.org/10.1/x",
            "obtained_via": "folder-scan"
        },
        "arxiv_id": None, "ref_slug": "extra", "anchor": {"kind": "page", "value": "1"},
        "human_expert_verdict": None, "provenance_note": None, "fabrication_intent": False
    }))
    errors = check_evals_gold_set.validate(target)
    assert any("I1" in e for e in errors), f"I1 not caught; errors: {errors}"


def test_i2_tuple_id_filename_mismatch_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["tuple_id"] = "wrong-id"
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I2" in e for e in errors), f"I2 not caught; errors: {errors}"


def test_i3_wrong_kind_distribution_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["kind"] = "fabricated"
    obj["fabrication_intent"] = True
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I3" in e for e in errors), f"I3 not caught; errors: {errors}"


def test_i4_duplicate_expected_outcomes_keys_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp_path = target / "expected_outcomes.json"
    raw = exp_path.read_text(encoding="utf-8").rstrip().rstrip("}")
    raw += ', "001-valid-doi-test": {"lookup_verified": "false", "resolver_outcomes": {}}}'
    exp_path.write_text(raw)
    errors = check_evals_gold_set.validate(target)
    assert any("I4" in e for e in errors), f"I4 not caught; errors: {errors}"


def test_i5_label_disagrees_with_kind_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    exp["001-valid-doi-test"]["lookup_verified"] = "false"
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I5" in e for e in errors), f"I5 not caught; errors: {errors}"


def test_i5_invalid_label_enum_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    exp["001-valid-doi-test"]["lookup_verified"] = "BOGUS"
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I5" in e for e in errors), f"I5 not caught; errors: {errors}"


def test_i6_valid_arxiv_missing_arxiv_id_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "002-valid-arxiv-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["arxiv_id"] = None
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I6" in e for e in errors), f"I6 not caught; errors: {errors}"


def test_i6_valid_doi_with_arxiv_id_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["arxiv_id"] = "2401.12345"
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I6" in e for e in errors), f"I6 not caught; errors: {errors}"


def test_i6_valid_doi_missing_doi_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["corpus_entry"].pop("doi", None)
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I6" in e for e in errors), f"I6 not caught; errors: {errors}"


def test_i7_fabricated_without_intent_marker_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "003-fabricated-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["fabrication_intent"] = False
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I7" in e for e in errors), f"I7 not caught; errors: {errors}"


def test_i7_non_fabricated_with_intent_marker_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["fabrication_intent"] = True
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I7" in e for e in errors), f"I7 not caught; errors: {errors}"


def test_i9_missing_resolver_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    exp["001-valid-doi-test"]["resolver_outcomes"].pop("arxiv")
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I9" in e for e in errors), f"I9 not caught; errors: {errors}"


def test_i9_invalid_status_enum_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    exp["001-valid-doi-test"]["resolver_outcomes"]["crossref"]["status"] = "BOGUS"
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I9" in e for e in errors), f"I9 not caught; errors: {errors}"


def test_i9_invalid_queried_by_enum_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    exp["001-valid-doi-test"]["resolver_outcomes"]["crossref"]["queried_by"] = "doi"
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I9" in e for e in errors), f"I9 not caught; errors: {errors}"


def test_i9_queried_by_missing_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    del exp["001-valid-doi-test"]["resolver_outcomes"]["crossref"]["queried_by"]
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I9" in e for e in errors), f"I9 not caught; errors: {errors}"


def test_i9_ran_resolver_with_null_queried_by_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    ros = exp["001-valid-doi-test"]["resolver_outcomes"]
    ros["crossref"]["queried_by"] = None
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I9" in e for e in errors), f"I9 not caught; errors: {errors}"


def test_i9_skipped_resolver_with_nonnull_queried_by_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    ros = exp["001-valid-doi-test"]["resolver_outcomes"]
    assert ros["arxiv"]["status"] == "skipped", "fixture assumption changed"
    ros["arxiv"]["queried_by"] = "id"
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I9" in e for e in errors), f"I9 not caught; errors: {errors}"


def test_i9b_false_with_only_title_only_unmatched_caught(tmp_path):
    target = _copy_clean(tmp_path)
    exp = json.loads((target / "expected_outcomes.json").read_text(encoding="utf-8"))
    for r in exp["003-fabricated-test"]["resolver_outcomes"].values():
        if r["status"] == "unmatched":
            r["queried_by"] = "title"
    (target / "expected_outcomes.json").write_text(json.dumps(exp))
    errors = check_evals_gold_set.validate(target)
    assert any("I9b" in e for e in errors), f"I9b not caught; errors: {errors}"


def test_i10_authors_string_shorthand_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["corpus_entry"]["authors"] = ["Test, A."]
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I10" in e for e in errors), f"I10 not caught; errors: {errors}"


def test_i10_missing_required_citation_key_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["corpus_entry"].pop("citation_key")
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I10" in e for e in errors), f"I10 not caught; errors: {errors}"


def test_i10_invalid_obtained_via_enum_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["corpus_entry"]["obtained_via"] = "csv-import"
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I10" in e for e in errors), f"I10 not caught; errors: {errors}"


def test_i10_invalid_obtained_at_datetime_caught(tmp_path):
    target = _copy_clean(tmp_path)
    f = target / "tuples" / "001-valid-doi-test.json"
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["corpus_entry"]["obtained_at"] = "not-a-date"
    f.write_text(json.dumps(obj))
    errors = check_evals_gold_set.validate(target)
    assert any("I10" in e for e in errors), f"I10 not caught; errors: {errors}"
