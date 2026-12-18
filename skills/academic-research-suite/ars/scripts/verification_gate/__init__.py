#!/usr/bin/env python3
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

try:
    from citation_verification_summary import (
        STATUS_MATCHED,
        STATUS_SKIPPED,
        STATUS_UNMATCHED,
        STATUS_UNREACHABLE,
        reduce_lookup_verified,
    )
    from crossref_client import CrossrefUnavailable
    from openalex_client import OpenAlexUnavailable
    from arxiv_client import ArxivUnavailable
    from contamination_signals import (
        SemanticScholarUnavailable,
        _resolve_arxiv_id_then_title,
        _resolve_doi_then_title,
        queried_by_for,
        resolve_arxiv_detailed,
        resolve_doi_then_title_detailed,
        resolve_s2_detailed,
    )
    from verification_cache import stale_advisory_days
except ImportError:  # pragma: no cover - dual-path import
    from scripts.citation_verification_summary import (
        STATUS_MATCHED,
        STATUS_SKIPPED,
        STATUS_UNMATCHED,
        STATUS_UNREACHABLE,
        reduce_lookup_verified,
    )
    from scripts.crossref_client import CrossrefUnavailable
    from scripts.openalex_client import OpenAlexUnavailable
    from scripts.arxiv_client import ArxivUnavailable
    from scripts.contamination_signals import (
        SemanticScholarUnavailable,
        _resolve_arxiv_id_then_title,
        _resolve_doi_then_title,
        queried_by_for,
        resolve_arxiv_detailed,
        resolve_doi_then_title_detailed,
        resolve_s2_detailed,
    )
    from scripts.verification_cache import stale_advisory_days

_ANCHOR_PRESENT_KINDS = frozenset({"quote", "page", "section", "paragraph"})

_UNSET = object()


def _default_cache():
    try:
        from verification_cache import VerificationCache
    except ImportError:  # pragma: no cover - dual-path import
        from scripts.verification_cache import VerificationCache
    return VerificationCache()


def _resolve_cache_args(cache, revalidate_stale):
    import os
    if cache is _UNSET:
        cache = _default_cache()
    if revalidate_stale is _UNSET:
        revalidate_stale = os.environ.get("ARS_CACHE_REVALIDATE") == "1"
    return cache, revalidate_stale


def _is_valid_ref_slug(ref_slug: Any) -> bool:
    return isinstance(ref_slug, str) and bool(ref_slug)


def _outcome(status: str, queried_by: str | None,
             response_summary: str | None = None) -> dict[str, Any]:
    return {"status": status, "queried_by": queried_by,
            "response_summary": response_summary}


def _ran_outcome(unmatched: bool, queried_by: str | None) -> dict[str, Any]:
    return _outcome(STATUS_UNMATCHED if unmatched else STATUS_MATCHED, queried_by)


def _run_doi_then_title(
    entry, client, unavailable_exc, *, resolver_name=None, cache=None,
    bypass_stale=False,
) -> tuple[dict[str, Any], bool]:
    try:
        if cache is not None:
            unmatched, _mb, queried_by, from_cache = (
                resolve_doi_then_title_detailed(
                    entry, client, resolver_name=resolver_name, cache=cache,
                    bypass_stale=bypass_stale))
        else:
            unmatched, _mb, queried_by = _resolve_doi_then_title(entry, client)
            from_cache = False
    except unavailable_exc:
        return _outcome(STATUS_UNREACHABLE, None), False
    return _ran_outcome(unmatched, queried_by), from_cache


def _run_semantic_scholar(
    entry, client, *, cache=None, bypass_stale=False,
) -> tuple[dict[str, Any], bool]:
    queried_by = queried_by_for(entry, id_field="doi")
    try:
        if cache is not None:
            unmatched, _mb, queried_by, from_cache = resolve_s2_detailed(
                entry, client, cache=cache, bypass_stale=bypass_stale)
            return _ran_outcome(unmatched, queried_by), from_cache
        matched = bool(client.lookup(entry).get("matched", False))
    except SemanticScholarUnavailable:
        return _outcome(STATUS_UNREACHABLE, None), False
    return _ran_outcome(not matched, queried_by), False


def _run_arxiv(
    entry, client, *, cache=None, bypass_stale=False,
) -> tuple[dict[str, Any], bool]:
    if not entry.get("arxiv_id"):
        return _outcome(STATUS_SKIPPED, None), False
    try:
        if cache is not None:
            unmatched, _mb, queried_by, from_cache = resolve_arxiv_detailed(
                entry, client, cache=cache, bypass_stale=bypass_stale)
        else:
            unmatched, _mb, queried_by = _resolve_arxiv_id_then_title(
                entry, client)
            from_cache = False
    except ArxivUnavailable:
        return _outcome(STATUS_UNREACHABLE, None), False
    return _ran_outcome(unmatched, queried_by), from_cache


def _anchor_present(anchor: Any) -> bool:
    if not isinstance(anchor, Mapping):
        return False
    return anchor.get("kind") in _ANCHOR_PRESENT_KINDS


def verify_citation(
    entry: Mapping[str, Any],
    clients: Mapping[str, Any],
    *,
    ref_slug: str,
    anchor: Mapping[str, Any] | None = None,
    cache=_UNSET,
    revalidate_stale=_UNSET,
) -> dict[str, Any]:
    cache, revalidate_stale = _resolve_cache_args(cache, revalidate_stale)
    if not _is_valid_ref_slug(ref_slug):
        raise ValueError(
            f"ref_slug must be a non-empty string (the writer-prose join key), "
            f"got {ref_slug!r}; corpus entries do not carry ref_slug (#332)"
        )
    if entry.get("obtained_via") == "manual":
        resolver_outcomes = {
            r: _outcome(STATUS_SKIPPED, None)
            for r in ("crossref", "openalex", "semantic_scholar", "arxiv")
        }
        any_from_cache = False
    else:
        ran = {
            "crossref": _run_doi_then_title(
                entry, clients["crossref"], CrossrefUnavailable,
                resolver_name="crossref", cache=cache,
                bypass_stale=revalidate_stale),
            "openalex": _run_doi_then_title(
                entry, clients["openalex"], OpenAlexUnavailable,
                resolver_name="openalex", cache=cache,
                bypass_stale=revalidate_stale),
            "semantic_scholar": _run_semantic_scholar(
                entry, clients["semantic_scholar"], cache=cache,
                bypass_stale=revalidate_stale),
            "arxiv": _run_arxiv(
                entry, clients["arxiv"], cache=cache,
                bypass_stale=revalidate_stale),
        }
        resolver_outcomes = {name: oc for name, (oc, _fc) in ran.items()}
        any_from_cache = any(fc for _oc, fc in ran.values())
    summary = {
        "citation_key": entry.get("citation_key"),
        "ref_slug": ref_slug,
        "lookup_verified": reduce_lookup_verified(resolver_outcomes),
        "anchor_present": _anchor_present(anchor),
        "verification_timestamp": datetime.now(timezone.utc).isoformat(),
        "resolver_outcomes": resolver_outcomes,
    }
    if cache is not None and any_from_cache:
        age = cache.entry_age_days(entry.get("citation_key"))
        if age is not None:
            rounded = round(age, 1)
            threshold = stale_advisory_days()
            summary["cache_age_days"] = rounded
            summary["cache_stale_advisory"] = bool(
                threshold and rounded > threshold)
    return summary


def verify_passport(
    passport: Mapping[str, Any],
    clients: Mapping[str, Any],
    *,
    ref_slug_by_key: Mapping[str, str],
    anchors: Mapping[str, Mapping[str, Any]] | None = None,
    cache=_UNSET,
    revalidate_stale=_UNSET,
) -> list[dict[str, Any]]:
    cache, revalidate_stale = _resolve_cache_args(cache, revalidate_stale)
    corpus = passport.get("literature_corpus") or []
    anchors = anchors or {}
    outcomes: list[dict[str, Any]] = []
    for entry in corpus:
        citation_key = entry.get("citation_key")
        ref_slug = ref_slug_by_key.get(citation_key)
        if not _is_valid_ref_slug(ref_slug):
            raise ValueError(
                f"no valid ref_slug joined for citation_key {citation_key!r} "
                f"(got {ref_slug!r}): the citation_key→ref_slug prose join must "
                "cover every corpus entry with a non-empty string "
                "(corpus entries do not carry ref_slug; #332)"
            )
        outcomes.append(verify_citation(
            entry, clients, ref_slug=ref_slug,
            anchor=anchors.get(ref_slug), cache=cache,
            revalidate_stale=revalidate_stale))
    return outcomes
