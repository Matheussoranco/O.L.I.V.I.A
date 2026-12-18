#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import json
import sys
from pathlib import Path

import yaml

try:
    from verification_gate import verify_passport
except ImportError:  # pragma: no cover
    from scripts.verification_gate import verify_passport


def _real_clients() -> dict:
    try:
        from crossref_client import CrossrefClient
        from openalex_client import OpenAlexClient
        from arxiv_client import ArxivClient
        from semantic_scholar_client import SemanticScholarClient
    except ImportError:  # pragma: no cover - exercised via `python -m`
        from scripts.crossref_client import CrossrefClient
        from scripts.openalex_client import OpenAlexClient
        from scripts.arxiv_client import ArxivClient
        from scripts.semantic_scholar_client import SemanticScholarClient
    return {
        "crossref": CrossrefClient(),
        "openalex": OpenAlexClient(),
        "semantic_scholar": SemanticScholarClient(),
        "arxiv": ArxivClient(),
    }


def run(argv: list[str] | None = None, *, clients_factory=_real_clients) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_passport",
        description="Verify citation existence across a Material Passport.",
    )
    parser.add_argument("passport", help="Path to the passport YAML file.")
    parser.add_argument(
        "--synthetic-ref-slug", choices=["citation_key"], default=None,
        help="Synthesize ref_slug from each entry's citation_key for DIAGNOSTIC "
             "output (the tool refuses by default; this is not a real prose "
             "join, #332).")
    parser.add_argument(
        "--no-cache", action="store_true",
        help="#541: run fully live, bypassing the persistent verification "
             "cache. Default: cache-through is ON (rows served/populated at "
             "~/.cache/ars/verification.db or ARS_VERIFICATION_CACHE_PATH), "
             "and summaries carry cache_age_days/cache_stale_advisory when "
             "served from cache. ARS_CACHE_REVALIDATE=1 additionally "
             "re-verifies stale rows live (cost scales with stale-row count).")
    args = parser.parse_args(argv)

    path = Path(args.passport)
    if not path.is_file():
        print(f"[verify_passport ERROR] passport not found: {path}",
              file=sys.stderr)
        return 1
    try:
        passport = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        print(f"[verify_passport ERROR] could not parse YAML: {e}",
              file=sys.stderr)
        return 1

    corpus = passport.get("literature_corpus") or []
    if args.synthetic_ref_slug is None:
        print(
            "[verify_passport ERROR] cannot emit citation_verification_summary "
            "from a passport alone: ref_slug is a prose-sourced join "
            "(<!--ref:slug--> markers) that a passport does not carry. Run the "
            "Stage 4->5 pipeline (which supplies the prose join), or pass "
            "--synthetic-ref-slug citation_key for diagnostic output.",
            file=sys.stderr)
        return 2

    ref_slug_by_key = {
        e.get("citation_key"): e.get("citation_key") for e in corpus
    }
    print(
        "[verify_passport WARNING] --synthetic-ref-slug citation_key: ref_slug "
        "synthesized from citation_key. Output is DIAGNOSTIC, not a real prose "
        "join — do NOT feed it to a consumer that expects prose-joined ref_slugs.",
        file=sys.stderr)

    cache = None
    if not args.no_cache:
        try:
            from verification_cache import VerificationCache
        except ImportError:  # pragma: no cover - dual-path import
            from scripts.verification_cache import VerificationCache
        cache = VerificationCache()
    revalidate = os.environ.get("ARS_CACHE_REVALIDATE") == "1"
    outcomes = verify_passport(
        passport, clients=clients_factory(), ref_slug_by_key=ref_slug_by_key,
        cache=cache, revalidate_stale=revalidate)
    print(json.dumps(outcomes, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(run())
