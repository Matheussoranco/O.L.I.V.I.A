#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _isolated_default_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("ARS_VERIFICATION_CACHE_PATH", str(tmp_path / "gate-v.db"))
    monkeypatch.delenv("ARS_CACHE_REVALIDATE", raising=False)

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))


_DEFAULT_REF_SLUG = "vaswani-2017-attention"


def _entry(**overrides):
    base = {
        "citation_key": "vaswani2017",
        "title": "Attention Is All You Need",
        "authors": [{"family": "Vaswani", "given": "Ashish"}],
        "year": 2017,
        "source_pointer": "kb://refs/vaswani2017",
        "doi": "10.5555/abc",
        "obtained_via": "folder-scan",
    }
    base.update(overrides)
    return base


_PAGE_ANCHOR = {"kind": "page", "value": "1"}


def _clients(*, crossref=None, openalex=None, semantic_scholar=None, arxiv=None):
    def default():
        m = MagicMock()
        m.doi_lookup_with_title_check.return_value = None
        m.title_search.return_value = None
        m.arxiv_id_lookup.return_value = None
        m.lookup.return_value = {"matched": False}
        return m
    return {
        "crossref": crossref or default(),
        "openalex": openalex or default(),
        "semantic_scholar": semantic_scholar or default(),
        "arxiv": arxiv or default(),
    }




def test_matched_yields_true_and_id_queried():
    from verification_gate import verify_citation

    cr = MagicMock()
    cr.doi_lookup_with_title_check.return_value = {"title": ["X"]}
    outcome = verify_citation(_entry(), _clients(crossref=cr), ref_slug=_DEFAULT_REF_SLUG)

    assert outcome["lookup_verified"] == "true"
    assert outcome["resolver_outcomes"]["crossref"]["status"] == "matched"
    assert outcome["resolver_outcomes"]["crossref"]["queried_by"] == "id"


def test_id_keyed_unmatched_yields_false():
    from verification_gate import verify_citation
    outcome = verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["lookup_verified"] == "false"
    assert outcome["resolver_outcomes"]["crossref"]["queried_by"] == "id"


def test_title_only_unmatched_yields_unresolvable():
    from verification_gate import verify_citation
    outcome = verify_citation(_entry(doi=None), _clients(), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["lookup_verified"] == "unresolvable"
    assert outcome["resolver_outcomes"]["crossref"]["queried_by"] == "title"


def test_resolver_outage_is_unreachable():
    from verification_gate import verify_citation
    from crossref_client import CrossrefUnavailable

    cr = MagicMock()
    cr.doi_lookup_with_title_check.side_effect = CrossrefUnavailable("down")
    outcome = verify_citation(_entry(), _clients(crossref=cr), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["resolver_outcomes"]["crossref"]["status"] == "unreachable"
    assert outcome["resolver_outcomes"]["crossref"]["queried_by"] is None
    assert outcome["lookup_verified"] == "false"


def test_all_unreachable_is_unresolvable():
    from verification_gate import verify_citation
    from crossref_client import CrossrefUnavailable
    from openalex_client import OpenAlexUnavailable
    from arxiv_client import ArxivUnavailable
    from contamination_signals import SemanticScholarUnavailable

    cr = MagicMock(); cr.doi_lookup_with_title_check.side_effect = CrossrefUnavailable("x")
    oa = MagicMock(); oa.doi_lookup_with_title_check.side_effect = OpenAlexUnavailable("x")
    s2 = MagicMock(); s2.lookup.side_effect = SemanticScholarUnavailable("x")
    ax = MagicMock(); ax.arxiv_id_lookup.side_effect = ArxivUnavailable("x")
    outcome = verify_citation(
        _entry(arxiv_id="1706.03762"),
        _clients(crossref=cr, openalex=oa, semantic_scholar=s2, arxiv=ax),
        ref_slug=_DEFAULT_REF_SLUG,
    )
    assert outcome["lookup_verified"] == "unresolvable"
    for r in ("crossref", "openalex", "semantic_scholar", "arxiv"):
        assert outcome["resolver_outcomes"][r]["status"] == "unreachable"


def test_manual_entry_all_skipped_unresolvable():
    from verification_gate import verify_citation
    outcome = verify_citation(_entry(obtained_via="manual"), _clients(), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["lookup_verified"] == "unresolvable"
    for r in ("crossref", "openalex", "semantic_scholar", "arxiv"):
        assert outcome["resolver_outcomes"][r]["status"] == "skipped"


def test_arxiv_skipped_on_non_arxiv_citation():
    from verification_gate import verify_citation
    cr = MagicMock(); cr.doi_lookup_with_title_check.return_value = {"title": ["X"]}
    outcome = verify_citation(_entry(), _clients(crossref=cr), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["resolver_outcomes"]["arxiv"]["status"] == "skipped"


def test_anchor_present_true_for_page_kind():
    from verification_gate import verify_citation
    outcome = verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG, anchor=_PAGE_ANCHOR)
    assert outcome["anchor_present"] is True


def test_anchor_present_false_for_none_kind():
    from verification_gate import verify_citation
    outcome = verify_citation(
        _entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG,
        anchor={"kind": "none", "value": None})
    assert outcome["anchor_present"] is False


def test_anchor_present_false_when_anchor_omitted():
    from verification_gate import verify_citation
    outcome = verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["anchor_present"] is False


def test_anchor_is_not_read_off_the_corpus_entry():
    from verification_gate import verify_citation
    e = _entry(anchor={"kind": "page", "value": "99"})
    outcome = verify_citation(e, _clients(), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["anchor_present"] is False


def test_outcome_carries_keys_and_timestamp():
    from verification_gate import verify_citation
    outcome = verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG)
    assert outcome["citation_key"] == "vaswani2017"
    assert outcome["ref_slug"] == "vaswani-2017-attention"
    assert outcome["verification_timestamp"]


def test_outcome_validates_against_summary_schema():
    import json
    from jsonschema import Draft202012Validator
    from verification_gate import verify_citation

    schema = json.loads((
        REPO_ROOT / "shared" / "contracts" / "passport"
        / "citation_verification_summary.schema.json"
    ).read_text(encoding="utf-8"))
    outcome = verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG)
    errors = list(Draft202012Validator(schema).iter_errors(outcome))
    assert errors == [], f"outcome must validate: {errors}"


def test_ref_slug_is_not_read_off_the_corpus_entry():
    from verification_gate import verify_citation
    e = _entry(ref_slug="decoy-off-the-entry")
    outcome = verify_citation(e, _clients(), ref_slug="from-prose")
    assert outcome["ref_slug"] == "from-prose"


def test_corpus_fixture_is_schema_valid():
    import json
    from jsonschema import Draft202012Validator
    schema = json.loads((
        REPO_ROOT / "shared" / "contracts" / "passport"
        / "literature_corpus_entry.schema.json"
    ).read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(_entry()))
    assert errors == [], f"_entry fixture must be a valid corpus entry: {errors}"




def test_verify_passport_runs_each_entry():
    from verification_gate import verify_passport

    cr = MagicMock(); cr.doi_lookup_with_title_check.return_value = {"title": ["X"]}
    passport = {
        "literature_corpus": [
            _entry(citation_key="a"),
            _entry(citation_key="b", doi=None),
        ]
    }
    outcomes = verify_passport(
        passport, clients=_clients(crossref=cr),
        ref_slug_by_key={"a": "slug-a", "b": "slug-b"})
    assert len(outcomes) == 2
    assert {o["citation_key"] for o in outcomes} == {"a", "b"}
    assert {o["ref_slug"] for o in outcomes} == {"slug-a", "slug-b"}


def test_verify_passport_joins_anchors_by_ref_slug():
    from verification_gate import verify_passport
    passport = {
        "literature_corpus": [
            _entry(citation_key="a"),
            _entry(citation_key="b"),
        ]
    }
    ref_slug_by_key = {"a": "slug-a", "b": "slug-b"}
    anchors = {"slug-a": _PAGE_ANCHOR}
    outcomes = verify_passport(
        passport, clients=_clients(),
        ref_slug_by_key=ref_slug_by_key, anchors=anchors)
    by_key = {o["citation_key"]: o for o in outcomes}
    assert by_key["a"]["anchor_present"] is True
    assert by_key["b"]["anchor_present"] is False


def test_verify_passport_empty_corpus():
    from verification_gate import verify_passport
    assert verify_passport(
        {"literature_corpus": []}, clients=_clients(), ref_slug_by_key={}) == []
    assert verify_passport({}, clients=_clients(), ref_slug_by_key={}) == []


def test_verify_passport_raises_on_missing_join():
    from verification_gate import verify_passport
    passport = {"literature_corpus": [_entry(citation_key="orphan")]}
    with pytest.raises(ValueError, match="orphan"):
        verify_passport(passport, clients=_clients(), ref_slug_by_key={})


def test_verify_passport_outputs_are_schema_valid():
    import json
    from jsonschema import Draft202012Validator
    from verification_gate import verify_passport
    schema = json.loads((
        REPO_ROOT / "shared" / "contracts" / "passport"
        / "citation_verification_summary.schema.json"
    ).read_text(encoding="utf-8"))
    passport = {"literature_corpus": [
        _entry(citation_key="a"), _entry(citation_key="b", doi=None)]}
    outcomes = verify_passport(
        passport, clients=_clients(),
        ref_slug_by_key={"a": "slug-a", "b": "slug-b"})
    validator = Draft202012Validator(schema)
    for o in outcomes:
        errors = list(validator.iter_errors(o))
        assert errors == [], f"summary must validate: {errors}"


def _tmp_cache(tmp_path, monkeypatch):
    from verification_cache import VerificationCache
    monkeypatch.setenv("ARS_VERIFICATION_CACHE_PATH", str(tmp_path / "v.db"))
    return VerificationCache()


def test_cache_through_miss_populates_then_hit_skips_network(tmp_path, monkeypatch):
    from verification_gate import verify_citation

    cache = _tmp_cache(tmp_path, monkeypatch)
    monkeypatch.delenv("ARS_CACHE_STALE_ADVISORY_DAYS", raising=False)

    first_clients = _clients()
    s1 = verify_citation(_entry(), first_clients, ref_slug=_DEFAULT_REF_SLUG,
                         cache=cache)
    assert first_clients["crossref"].doi_lookup_with_title_check.called

    second_clients = _clients()
    s2 = verify_citation(_entry(), second_clients, ref_slug=_DEFAULT_REF_SLUG,
                         cache=cache)
    second_clients["crossref"].doi_lookup_with_title_check.assert_not_called()
    second_clients["semantic_scholar"].lookup.assert_not_called()
    assert s2["lookup_verified"] == s1["lookup_verified"]
    assert s2["cache_age_days"] >= 0.0
    assert s2["cache_stale_advisory"] is False


def test_explicit_cache_none_is_the_live_opt_out():
    from verification_gate import verify_citation

    s = verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG,
                        cache=None)
    assert "cache_age_days" not in s
    assert "cache_stale_advisory" not in s


def test_omitted_cache_defaults_on_and_env_drives_revalidation(tmp_path, monkeypatch):
    import sqlite3
    from datetime import datetime, timedelta, timezone
    from verification_gate import verify_citation
    from verification_cache import VerificationCache

    monkeypatch.setenv("ARS_VERIFICATION_CACHE_PATH", str(tmp_path / "d.db"))
    verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG)
    second = _clients()
    s = verify_citation(_entry(), second, ref_slug=_DEFAULT_REF_SLUG)
    second["crossref"].doi_lookup_with_title_check.assert_not_called()
    assert "cache_age_days" in s

    ts = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    with sqlite3.connect(VerificationCache().path) as conn:
        conn.execute("UPDATE verification_cache SET verification_timestamp = ?", (ts,))
    monkeypatch.setenv("ARS_CACHE_REVALIDATE", "1")
    reval = _clients()
    verify_citation(_entry(), reval, ref_slug=_DEFAULT_REF_SLUG)
    assert reval["crossref"].doi_lookup_with_title_check.called


def test_malformed_typed_payload_is_a_miss_for_the_gate(tmp_path, monkeypatch):
    from verification_gate import verify_citation
    from verification_cache import VerificationCache
    from contamination_signals import RESOLVER_DECISION_VERSION

    monkeypatch.setenv("ARS_VERIFICATION_CACHE_PATH", str(tmp_path / "m.db"))
    cache = VerificationCache()
    qf = "doi:10.5555/abc|title:Attention Is All You Need"
    for resolver in ("crossref", "openalex", "semantic_scholar"):
        cache.put("vaswani2017", resolver, qf, {
            "matched": "false", "queried_by": None,
            "decision_version": RESOLVER_DECISION_VERSION})
    clients = _clients()
    s = verify_citation(_entry(), clients, ref_slug=_DEFAULT_REF_SLUG, cache=cache)
    assert clients["crossref"].doi_lookup_with_title_check.called
    assert s["lookup_verified"] != "true"


def test_revalidate_stale_bypasses_old_rows(tmp_path, monkeypatch):
    import sqlite3
    from datetime import datetime, timedelta, timezone
    from verification_gate import verify_citation

    cache = _tmp_cache(tmp_path, monkeypatch)
    monkeypatch.delenv("ARS_CACHE_STALE_ADVISORY_DAYS", raising=False)

    verify_citation(_entry(), _clients(), ref_slug=_DEFAULT_REF_SLUG, cache=cache)
    ts = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    with sqlite3.connect(cache.path) as conn:
        conn.execute("UPDATE verification_cache SET verification_timestamp = ?", (ts,))

    served = _clients()
    s = verify_citation(_entry(), served, ref_slug=_DEFAULT_REF_SLUG, cache=cache)
    served["crossref"].doi_lookup_with_title_check.assert_not_called()
    assert s["cache_stale_advisory"] is True
    assert s["cache_age_days"] > 30

    revalidated = _clients()
    s2 = verify_citation(_entry(), revalidated, ref_slug=_DEFAULT_REF_SLUG,
                         cache=cache, revalidate_stale=True)
    assert revalidated["crossref"].doi_lookup_with_title_check.called
    assert not s2.get("cache_stale_advisory", False)


@pytest.mark.parametrize("bad", [None, "", 0, 123, ["slug"], {"slug": 1}])
def test_verify_citation_rejects_non_string_or_empty_ref_slug(bad):
    from verification_gate import verify_citation
    with pytest.raises((ValueError, TypeError)):
        verify_citation(_entry(), _clients(), ref_slug=bad)
