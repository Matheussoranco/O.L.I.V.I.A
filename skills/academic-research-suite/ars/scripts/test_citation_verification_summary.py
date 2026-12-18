#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

SCHEMA_PATH = (
    REPO_ROOT / "shared" / "contracts" / "passport"
    / "citation_verification_summary.schema.json"
)


@pytest.fixture(scope="module")
def schema():
    with SCHEMA_PATH.open(encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def validator(schema):
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _entry(**overrides):
    base = {
        "citation_key": "vaswani2017",
        "ref_slug": "vaswani-2017-attention",
        "lookup_verified": "true",
        "anchor_present": True,
        "verification_timestamp": "2026-06-04T12:00:00Z",
        "resolver_outcomes": {
            "crossref": {"status": "matched", "queried_by": "id",
                         "response_summary": None},
            "openalex": {"status": "skipped", "queried_by": None,
                         "response_summary": None},
            "semantic_scholar": {"status": "skipped", "queried_by": None,
                                 "response_summary": None},
            "arxiv": {"status": "skipped", "queried_by": None,
                      "response_summary": None},
        },
    }
    base.update(overrides)
    return base


def _full_ro(**overrides):
    ro = {r: {"status": "skipped", "queried_by": None, "response_summary": None}
          for r in ("crossref", "openalex", "semantic_scholar", "arxiv")}
    ro.update(overrides)
    return ro




def test_schema_is_valid_draft_2020_12(schema):
    Draft202012Validator.check_schema(schema)


def test_minimal_valid_entry(validator):
    assert list(validator.iter_errors(_entry())) == []


def test_lookup_verified_enum_is_three_class(validator):
    for v in ("true", "false", "unresolvable"):
        assert list(validator.iter_errors(_entry(lookup_verified=v))) == [], v
    assert any(validator.iter_errors(_entry(lookup_verified="maybe")))
    assert any(validator.iter_errors(_entry(lookup_verified=True)))


def test_required_fields_enforced(validator):
    for field in ("citation_key", "ref_slug", "lookup_verified",
                  "anchor_present", "verification_timestamp", "resolver_outcomes"):
        bad = _entry()
        del bad[field]
        assert any(validator.iter_errors(bad)), f"{field} must be required"


def test_verification_timestamp_never_null(validator):
    assert any(validator.iter_errors(_entry(verification_timestamp=None)))


def test_resolver_outcome_status_enum(validator):
    for s, q in (("matched", "id"), ("unmatched", "id"),
                 ("unreachable", None), ("skipped", None)):
        e = _entry(lookup_verified="true", resolver_outcomes=_full_ro(
            crossref={"status": s, "queried_by": q, "response_summary": None}))
        assert list(validator.iter_errors(e)) == [], s
    bad = _entry(resolver_outcomes=_full_ro(crossref={
        "status": "bogus", "queried_by": "id", "response_summary": None}))
    assert any(validator.iter_errors(bad))


def test_resolver_outcome_queried_by_enum(validator):
    for q in ("id", "title"):
        e = _entry(lookup_verified="false", resolver_outcomes=_full_ro(
            crossref={"status": "unmatched", "queried_by": q,
                      "response_summary": None}))
        assert list(validator.iter_errors(e)) == [], repr(q)
    bad = _entry(resolver_outcomes=_full_ro(crossref={
        "status": "unmatched", "queried_by": "doi", "response_summary": None}))
    assert any(validator.iter_errors(bad)), "queried_by must reject 'doi' (use 'id')"


def test_resolver_outcomes_closed_to_four_resolvers(validator):
    bad = _entry(resolver_outcomes={"scopus": {
        "status": "matched", "queried_by": "id", "response_summary": None}})
    assert any(validator.iter_errors(bad)), "unknown resolver must be rejected"


def test_resolver_outcomes_requires_all_four_resolver_keys(validator):
    bad = _entry(resolver_outcomes={"crossref": {
        "status": "matched", "queried_by": "id", "response_summary": None}})
    assert any(validator.iter_errors(bad)), "must require all 4 resolver keys"


def test_resolver_outcome_requires_queried_by(validator):
    bad_ro = {r: {"status": "skipped", "queried_by": None,
                  "response_summary": None}
              for r in ("crossref", "openalex", "semantic_scholar", "arxiv")}
    del bad_ro["crossref"]["queried_by"]
    bad = _entry(lookup_verified="unresolvable", resolver_outcomes=bad_ro)
    assert any(validator.iter_errors(bad)), "queried_by must be required"


def test_matched_and_unmatched_require_non_null_queried_by(validator):
    bad = _entry(lookup_verified="false", resolver_outcomes=_full_ro(
        crossref={"status": "unmatched", "queried_by": None,
                  "response_summary": None}))
    assert any(validator.iter_errors(bad)), \
        "unmatched with queried_by=null must be rejected"
    good = _entry(lookup_verified="false", resolver_outcomes=_full_ro(
        crossref={"status": "unmatched", "queried_by": "id",
                  "response_summary": None}))
    assert list(validator.iter_errors(good)) == []


def test_skipped_and_unreachable_require_null_queried_by(validator):
    bad = _entry(lookup_verified="unresolvable", resolver_outcomes=_full_ro(
        crossref={"status": "skipped", "queried_by": "id",
                  "response_summary": None}))
    assert any(validator.iter_errors(bad)), \
        "skipped with queried_by=id must be rejected"
    bad2 = _entry(lookup_verified="unresolvable", resolver_outcomes=_full_ro(
        crossref={"status": "unreachable", "queried_by": "title",
                  "response_summary": None}))
    assert any(validator.iter_errors(bad2)), \
        "unreachable with non-null queried_by must be rejected"


def test_resolver_outcome_object_is_closed(validator):
    bad = _entry(resolver_outcomes={"crossref": {
        "status": "matched", "queried_by": "id", "response_summary": None,
        "extra": 1}})
    assert any(validator.iter_errors(bad))


def test_top_level_additional_properties_false(validator):
    assert any(validator.iter_errors(_entry(surprise="x")))




def _ro(**resolvers):
    out = {}
    for name, v in resolvers.items():
        if isinstance(v, tuple):
            status, queried_by = v
        else:
            status, queried_by = v, None
        out[name] = {"status": status, "queried_by": queried_by,
                     "response_summary": None}
    return out


def test_reduce_matched_wins_true():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("matched", "id"),
        openalex=("unmatched", "id"),
    )) == "true"


def test_reduce_id_keyed_unmatched_is_false():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("unmatched", "id"),
        openalex=("unmatched", "id"),
    )) == "false"


def test_reduce_title_only_unmatched_is_unresolvable_NOT_false():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("unmatched", "title"),
        openalex=("unmatched", "title"),
    )) == "unresolvable"


def test_reduce_mixed_id_and_title_unmatched_is_false():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("unmatched", "id"),
        openalex=("unmatched", "title"),
    )) == "false"


def test_reduce_anti_fabrication_bias_id_unmatched_plus_unreachable():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("unmatched", "id"),
        openalex=("unmatched", "id"),
        semantic_scholar=("unmatched", "id"),
        arxiv="unreachable",
    )) == "false"


def test_reduce_title_unmatched_plus_unreachable_is_unresolvable():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("unmatched", "title"),
        openalex="unreachable",
    )) == "unresolvable"


def test_reduce_all_unreachable_is_unresolvable():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref="unreachable",
        openalex="unreachable",
    )) == "unresolvable"


def test_reduce_all_skipped_is_unresolvable():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref="skipped",
        openalex="skipped",
        semantic_scholar="skipped",
        arxiv="skipped",
    )) == "unresolvable"


def test_reduce_skipped_excluded_matched_still_true():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("matched", "id"),
        arxiv="skipped",
    )) == "true"


def test_reduce_by_design_false_negative_no_id_bogus_title():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(_ro(
        crossref=("unmatched", "title"),
        openalex=("unmatched", "title"),
        semantic_scholar=("unmatched", "title"),
    )) == "unresolvable"


def test_reduce_empty_outcomes_is_unresolvable():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified({}) == "unresolvable"


def test_reduce_legacy_unmatched_missing_queried_by_is_unresolvable():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified(
        {"crossref": {"status": "unmatched"}}) == "unresolvable"


def test_reduce_none_valued_outcome_is_ignored():
    from citation_verification_summary import reduce_lookup_verified
    assert reduce_lookup_verified({"crossref": None}) == "unresolvable"
