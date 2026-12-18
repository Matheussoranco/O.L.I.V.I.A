#!/usr/bin/env python3
from __future__ import annotations

from typing import Any, Mapping, MutableMapping, Protocol

try:
    from arxiv_client import ArxivUnavailable
except ImportError:
    from scripts.arxiv_client import ArxivUnavailable


RESOLVER_DECISION_VERSION = "431-v5"


PREPRINT_VENUES = frozenset({
    "arXiv",
    "bioRxiv",
    "medRxiv",
    "SSRN",
    "Research Square",
    "Preprints.org",
    "ChemRxiv",
    "EarthArXiv",
    "OSF Preprints",
    "TechRxiv",
})


_POINTER_VENUE_HINTS: tuple[tuple[str, str], ...] = (
    ("arxiv.org", "arXiv"),
    ("biorxiv.org", "bioRxiv"),
    ("medrxiv.org", "medRxiv"),
    ("ssrn.com", "SSRN"),
    ("papers.ssrn.com", "SSRN"),
    ("researchsquare.com", "Research Square"),
    ("preprints.org", "Preprints.org"),
    ("chemrxiv.org", "ChemRxiv"),
    ("eartharxiv.org", "EarthArXiv"),
    ("osf.io/preprints", "OSF Preprints"),
    ("techrxiv.org", "TechRxiv"),
)


def _infer_venue_from_pointer(source_pointer: str) -> str | None:
    pointer = source_pointer.lower()
    for hint, venue in _POINTER_VENUE_HINTS:
        if hint in pointer:
            return venue
    return None


class SemanticScholarUnavailable(Exception):
    pass


class SemanticScholarClient(Protocol):

    def lookup(self, entry: Mapping[str, Any]) -> Mapping[str, Any]:
        ...


def reset_client_outage_latch(client: SemanticScholarClient) -> None:
    reset = getattr(client, "reset_outage_latch", None)
    if callable(reset):
        reset()


def compute_preprint_signal(entry: Mapping[str, Any]) -> bool:
    year = entry.get("year")
    if not isinstance(year, int) or year < 2024:
        return False
    venue = entry.get("venue")
    if venue in PREPRINT_VENUES:
        return True
    if not isinstance(venue, str):
        pointer = entry.get("source_pointer")
        if isinstance(pointer, str):
            return _infer_venue_from_pointer(pointer) in PREPRINT_VENUES
    return False


def compute_ss_unmatched_signal(
    entry: Mapping[str, Any],
    client: SemanticScholarClient,
    *,
    cache=None,
) -> bool | None:
    if entry.get("obtained_via") == "manual":
        return None
    try:
        return _cached_verdict(
            cache=cache,
            citation_key=entry.get("citation_key"),
            resolver_name="semantic_scholar",
            query_form=_query_form(
                id_label="doi",
                id_value=entry.get("doi"),
                title=entry.get("title", ""),
            ),
            compute=lambda: (
                not bool(client.lookup(entry).get("matched", False)),
                None,
                queried_by_for(entry, id_field="doi"),
            ),
        )
    except SemanticScholarUnavailable:
        return None


def queried_by_for(entry: Mapping[str, Any], *, id_field: str) -> str:
    return "id" if entry.get(id_field) else "title"


def _query_form(*, id_label: str, id_value: str | None, title: str) -> str:
    return f"{id_label}:{id_value or ''}|title:{title}"


def _cached_verdict_detailed(
    *,
    cache,
    citation_key,
    resolver_name: str,
    query_form: str,
    compute,
    bypass_stale: bool = False,
    require_queried_by: bool = True,
) -> tuple[bool, str | None, str | None, bool]:
    if cache is None:
        unmatched, matched_by, queried_by = compute()
        return unmatched, matched_by, queried_by, False
    cached = cache.get(citation_key, resolver_name, query_form)
    if (
        cached is not None
        and "matched" in cached
        and cached.get("decision_version") == RESOLVER_DECISION_VERSION
        and (
            not require_queried_by
            or (
                isinstance(cached.get("matched"), bool)
                and cached.get("queried_by") in ("id", "title")
            )
        )
    ):
        stale_bypassed = False
        if bypass_stale:
            threshold = _stale_advisory_days()
            age = cache.row_age_days(citation_key, resolver_name, query_form)
            stale_bypassed = bool(
                threshold and age is not None and age > threshold
            )
        if not stale_bypassed:
            return (
                not cached["matched"],
                cached.get("matched_by"),
                cached.get("queried_by"),
                True,
            )
    unmatched, matched_by, queried_by = compute()
    cache.put(
        citation_key,
        resolver_name,
        query_form,
        {"matched": not unmatched, "matched_by": matched_by,
         "queried_by": queried_by,
         "decision_version": RESOLVER_DECISION_VERSION},
    )
    return unmatched, matched_by, queried_by, False


def _stale_advisory_days() -> int:
    try:
        from verification_cache import stale_advisory_days
    except ImportError:  # pragma: no cover - dual-path import
        from scripts.verification_cache import stale_advisory_days
    return stale_advisory_days()


def _cached_verdict(
    *,
    cache,
    citation_key,
    resolver_name: str,
    query_form: str,
    compute,
) -> bool | None:
    unmatched, _, _, _ = _cached_verdict_detailed(
        cache=cache,
        citation_key=citation_key,
        resolver_name=resolver_name,
        query_form=query_form,
        compute=compute,
        require_queried_by=False,
    )
    return unmatched


def _resolve_doi_then_title(
    entry: Mapping[str, Any], client,
) -> tuple[bool, str | None, str]:
    title = entry.get("title", "")
    doi = entry.get("doi")
    queried_by = queried_by_for(entry, id_field="doi")
    if doi:
        hit = client.doi_lookup_with_title_check(doi, title)
        if hit is not None:
            return False, "doi", queried_by
    hit = client.title_search(title)
    if hit is not None:
        return False, "title", queried_by
    return True, None, queried_by


def _resolve_by_doi_then_title(
    entry: Mapping[str, Any], client, *, resolver_name: str, cache=None,
) -> bool | None:
    if entry.get("obtained_via") == "manual":
        return None
    title = entry.get("title", "")
    return _cached_verdict(
        cache=cache,
        citation_key=entry.get("citation_key"),
        resolver_name=resolver_name,
        query_form=_query_form(
            id_label="doi", id_value=entry.get("doi"), title=title
        ),
        compute=lambda: _resolve_doi_then_title(entry, client),
    )


def resolve_openalex_unmatched(
    entry: Mapping[str, Any], client, *, cache=None,
) -> bool | None:
    return _resolve_by_doi_then_title(
        entry, client, resolver_name="openalex", cache=cache
    )


def resolve_crossref_unmatched(
    entry: Mapping[str, Any], client, *, cache=None,
) -> bool | None:
    return _resolve_by_doi_then_title(
        entry, client, resolver_name="crossref", cache=cache
    )


def _resolve_arxiv_id_then_title(
    entry: Mapping[str, Any], client,
) -> tuple[bool, str | None, str]:
    title = entry.get("title", "")
    queried_by = queried_by_for(entry, id_field="arxiv_id")
    hit = client.arxiv_id_lookup(entry.get("arxiv_id"), title)
    if hit is not None:
        return False, "arxiv", queried_by
    hit = client.title_search(title)
    if hit is not None:
        return False, "title", queried_by
    return True, None, queried_by


def resolve_arxiv_unmatched(
    entry: Mapping[str, Any], client, *, cache=None,
) -> bool | None:
    if entry.get("obtained_via") == "manual":
        return None
    if not entry.get("arxiv_id"):
        return None
    return _cached_verdict(
        cache=cache,
        citation_key=entry.get("citation_key"),
        resolver_name="arxiv",
        query_form=_query_form(
            id_label="arxiv",
            id_value=entry.get("arxiv_id"),
            title=entry.get("title", ""),
        ),
        compute=lambda: _resolve_arxiv_id_then_title(entry, client),
    )


def build_signals_object(
    entry: Mapping[str, Any],
    client: SemanticScholarClient,
    arxiv_client=None,
    *,
    cache=None,
) -> dict[str, bool]:
    return build_signals_with_omissions(
        entry, client, arxiv_client, cache=cache)[0]



OMISSION_API_DEGRADED = "api_degraded"
_OMISSIONS_FIELD = "contamination_signal_omissions"


def build_signals_with_omissions(
    entry: Mapping[str, Any],
    client: SemanticScholarClient,
    arxiv_client=None,
    *,
    cache=None,
) -> tuple[dict[str, bool], dict[str, str]]:
    obj: dict[str, bool] = {
        "preprint_post_llm_inflection": compute_preprint_signal(entry),
    }
    omissions: dict[str, str] = {}
    if entry.get("obtained_via") == "manual":
        return obj, omissions
    ss = compute_ss_unmatched_signal(entry, client, cache=cache)
    if ss is None:
        omissions["semantic_scholar_unmatched"] = OMISSION_API_DEGRADED
    else:
        obj["semantic_scholar_unmatched"] = ss
    if arxiv_client is not None and entry.get("arxiv_id"):
        try:
            ax = resolve_arxiv_unmatched(entry, arxiv_client, cache=cache)
        except ArxivUnavailable:
            omissions["arxiv_unmatched"] = OMISSION_API_DEGRADED
        else:
            if ax is not None:
                obj["arxiv_unmatched"] = ax
    return obj, omissions


def record_signal_omission(entry: MutableMapping[str, Any], field: str) -> bool:
    omissions = entry.setdefault(_OMISSIONS_FIELD, {})
    if omissions.get(field) == OMISSION_API_DEGRADED:
        return False
    omissions[field] = OMISSION_API_DEGRADED
    return True


def clear_signal_omission(entry: MutableMapping[str, Any], field: str) -> bool:
    omissions = entry.get(_OMISSIONS_FIELD)
    if not isinstance(omissions, dict) or field not in omissions:
        return False
    del omissions[field]
    if not omissions:
        del entry[_OMISSIONS_FIELD]
    return True




def resolve_doi_then_title_detailed(
    entry: Mapping[str, Any], client, *, resolver_name: str, cache=None,
    bypass_stale: bool = False,
) -> tuple[bool, str | None, str | None, bool]:
    return _cached_verdict_detailed(
        cache=cache,
        citation_key=entry.get("citation_key"),
        resolver_name=resolver_name,
        query_form=_query_form(
            id_label="doi", id_value=entry.get("doi"),
            title=entry.get("title", ""),
        ),
        compute=lambda: _resolve_doi_then_title(entry, client),
        bypass_stale=bypass_stale,
    )


def resolve_arxiv_detailed(
    entry: Mapping[str, Any], client, *, cache=None, bypass_stale: bool = False,
) -> tuple[bool, str | None, str | None, bool]:
    return _cached_verdict_detailed(
        cache=cache,
        citation_key=entry.get("citation_key"),
        resolver_name="arxiv",
        query_form=_query_form(
            id_label="arxiv", id_value=entry.get("arxiv_id"),
            title=entry.get("title", ""),
        ),
        compute=lambda: _resolve_arxiv_id_then_title(entry, client),
        bypass_stale=bypass_stale,
    )


def resolve_s2_detailed(
    entry: Mapping[str, Any], client, *, cache=None, bypass_stale: bool = False,
) -> tuple[bool, str | None, str | None, bool]:
    return _cached_verdict_detailed(
        cache=cache,
        citation_key=entry.get("citation_key"),
        resolver_name="semantic_scholar",
        query_form=_query_form(
            id_label="doi", id_value=entry.get("doi"),
            title=entry.get("title", ""),
        ),
        compute=lambda: (
            not bool(client.lookup(entry).get("matched", False)),
            None,
            queried_by_for(entry, id_field="doi"),
        ),
        bypass_stale=bypass_stale,
    )
