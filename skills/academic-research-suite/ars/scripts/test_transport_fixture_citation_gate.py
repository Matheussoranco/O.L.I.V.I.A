#!/usr/bin/env python3
from __future__ import annotations

import email.message
import io
import sys
import urllib.error
import urllib.parse
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_default_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("ARS_VERIFICATION_CACHE_PATH", str(tmp_path / "gate-v.db"))
    monkeypatch.delenv("ARS_CACHE_REVALIDATE", raising=False)

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

FIXTURES = REPO_ROOT / "scripts" / "fixtures" / "transport_bodies"

DOI = "10.5555/ars.tfx.2026.42"
ARXIV_ID = "2613.04567"
TITLE = "Hermetic Transport Fixtures for Deterministic Citation Gate Verification"
REF_SLUG = "fixture-2026-hermetic-transport"

_QUOTED_DOI = urllib.parse.quote(DOI, safe="")
_RESOLVERS = ("crossref", "openalex", "semantic_scholar", "arxiv")

_OPENALEX_SELECT = "id,title,authorships,publication_year,doi,primary_location,is_retracted"
_S2_FIELDS = "title,authors,year,externalIds,venue,publicationDate"


def _entry():
    return {
        "citation_key": "fixture2026",
        "title": TITLE,
        "authors": [{"family": "Fixture", "given": "Ada"}],
        "year": 2026,
        "source_pointer": "kb://refs/fixture2026",
        "doi": DOI,
        "arxiv_id": ARXIV_ID,
        "obtained_via": "folder-scan",
    }


def _real_clients():
    from arxiv_client import ArxivClient
    from crossref_client import CrossrefClient
    from openalex_client import OpenAlexClient
    from semantic_scholar_client import SemanticScholarClient

    return {
        "crossref": CrossrefClient(),
        "openalex": OpenAlexClient(),
        "semantic_scholar": SemanticScholarClient(min_interval_seconds=0.0),
        "arxiv": ArxivClient(),
    }


@pytest.fixture
def hermetic_env(monkeypatch):
    for var in (
        "CROSSREF_POLITE_EMAIL",
        "OPENALEX_API_KEY",
        "OPENALEX_POLITE_EMAIL",
        "S2_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("time.sleep", lambda seconds: None)




class FakeTransport:

    def __init__(self, routes):
        self.routes = routes
        self.requests: list[str] = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.requests.append(url)
        parsed = urllib.parse.urlsplit(url)
        query = (
            urllib.parse.parse_qs(
                parsed.query, keep_blank_values=True, strict_parsing=True)
            if parsed.query else {}
        )
        for predicate, action in self.routes:
            if predicate(parsed, query):
                return action(url)
        raise AssertionError(f"client contacted an unrouted URL: {url}")


def _serve(fixture_relpath: str):
    body = (FIXTURES / fixture_relpath).read_bytes()
    return lambda url: io.BytesIO(body)


def _http_error(code: int, reason: str, fixture_relpath: str | None = None):
    def action(url):
        body = (
            (FIXTURES / fixture_relpath).read_bytes()
            if fixture_relpath
            else b"Resource not found."
        )
        raise urllib.error.HTTPError(
            url, code, reason, email.message.Message(), io.BytesIO(body)
        )

    return action


def _crossref_doi(p, q):
    return (
        p.scheme == "https"
        and p.netloc == "api.crossref.org"
        and p.path == f"/works/{_QUOTED_DOI}"
        and q == {}
    )


def _crossref_title_search(p, q):
    return (
        p.scheme == "https"
        and p.netloc == "api.crossref.org"
        and p.path == "/works"
        and q == {"query.title": [TITLE], "rows": ["5"]}
    )


def _openalex_doi(p, q):
    return (
        p.scheme == "https"
        and p.netloc == "api.openalex.org"
        and p.path == f"/works/doi:{_QUOTED_DOI}"
        and q == {"select": [_OPENALEX_SELECT]}
    )


def _openalex_title_search(p, q):
    return (
        p.scheme == "https"
        and p.netloc == "api.openalex.org"
        and p.path == "/works"
        and q == {"search": [TITLE], "per-page": ["5"], "select": [_OPENALEX_SELECT]}
    )


def _s2_doi(p, q):
    return (
        p.scheme == "https"
        and p.netloc == "api.semanticscholar.org"
        and p.path == f"/graph/v1/paper/DOI:{_QUOTED_DOI}"
        and q == {"fields": [_S2_FIELDS]}
    )


def _s2_title_search(p, q):
    return (
        p.scheme == "https"
        and p.netloc == "api.semanticscholar.org"
        and p.path == "/graph/v1/paper/search"
        and q == {"query": [TITLE], "limit": ["5"], "fields": [_S2_FIELDS]}
    )


def _arxiv_id(p, q):
    return (
        p.scheme == "http"
        and p.netloc == "export.arxiv.org"
        and p.path == "/api/query"
        and q == {"id_list": [ARXIV_ID]}
    )


def _arxiv_title_search(p, q):
    return (
        p.scheme == "http"
        and p.netloc == "export.arxiv.org"
        and p.path == "/api/query"
        and q == {"search_query": [f'ti:"{TITLE}"'], "max_results": ["5"]}
    )




def test_hit_bodies_reduce_to_true_through_real_clients(hermetic_env, monkeypatch):
    from verification_gate import verify_citation

    transport = FakeTransport([
        (_crossref_doi, _serve("crossref/doi_hit.json")),
        (_openalex_doi, _serve("openalex/doi_hit.json")),
        (_s2_doi, _serve("semantic_scholar/doi_hit.json")),
        (_arxiv_id, _serve("arxiv/id_hit.xml")),
    ])
    monkeypatch.setattr("urllib.request.urlopen", transport)

    outcome = verify_citation(
        _entry(), _real_clients(), ref_slug=REF_SLUG,
        anchor={"kind": "page", "value": "3"},
    )

    assert outcome["lookup_verified"] == "true"
    for resolver in _RESOLVERS:
        assert outcome["resolver_outcomes"][resolver] == {
            "status": "matched", "queried_by": "id", "response_summary": None,
        }, resolver
    assert outcome["citation_key"] == "fixture2026"
    assert outcome["ref_slug"] == REF_SLUG
    assert outcome["anchor_present"] is True
    assert len(transport.requests) == 4


def test_fabricated_ids_reduce_to_false_through_real_clients(hermetic_env, monkeypatch):
    from verification_gate import verify_citation

    transport = FakeTransport([
        (_crossref_doi, _http_error(404, "Not Found")),
        (_crossref_title_search, _serve("crossref/title_search_miss.json")),
        (_openalex_doi, _http_error(404, "Not Found")),
        (_openalex_title_search, _serve("openalex/title_search_miss.json")),
        (_s2_doi, _http_error(404, "Not Found")),
        (_s2_title_search, _serve("semantic_scholar/title_search_miss.json")),
        (_arxiv_id, _serve("arxiv/empty_feed.xml")),
        (_arxiv_title_search, _serve("arxiv/empty_feed.xml")),
    ])
    monkeypatch.setattr("urllib.request.urlopen", transport)

    outcome = verify_citation(_entry(), _real_clients(), ref_slug=REF_SLUG)

    assert outcome["lookup_verified"] == "false"
    for resolver in _RESOLVERS:
        assert outcome["resolver_outcomes"][resolver] == {
            "status": "unmatched", "queried_by": "id", "response_summary": None,
        }, resolver
    assert outcome["anchor_present"] is False
    assert len(transport.requests) == 8


def test_total_outage_reduces_to_unresolvable_through_real_clients(
    hermetic_env, monkeypatch,
):
    from verification_gate import verify_citation

    transport = FakeTransport([
        (_crossref_doi, _http_error(502, "Bad Gateway", "crossref/error_5xx.html")),
        (_openalex_doi, _http_error(
            500, "Internal Server Error", "openalex/error_5xx.json")),
        (_s2_doi, _http_error(
            500, "Internal Server Error", "semantic_scholar/error_5xx.json")),
        (_arxiv_id, _http_error(
            503, "Service Temporarily Unavailable", "arxiv/error_5xx.html")),
    ])
    monkeypatch.setattr("urllib.request.urlopen", transport)

    outcome = verify_citation(_entry(), _real_clients(), ref_slug=REF_SLUG)

    assert outcome["lookup_verified"] == "unresolvable"
    for resolver in _RESOLVERS:
        assert outcome["resolver_outcomes"][resolver] == {
            "status": "unreachable", "queried_by": None, "response_summary": None,
        }, resolver
    assert len(transport.requests) == 4
