#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

try:
    from _passport_yaml import dump_passport, load_passport
except ImportError:
    from scripts._passport_yaml import dump_passport, load_passport


DEFAULT_TERMINAL_POLICIES = {
    "contamination_triangulation": "advisory",
    "temporal_integrity": "advisory",
}


class PassportShapeError(ValueError):
    pass


def _entry_has_v3_9_0_signals(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    sig = entry.get("contamination_signals")
    if not isinstance(sig, dict):
        return False
    return any(
        k in sig
        for k in ("semantic_scholar_unmatched", "openalex_unmatched", "crossref_unmatched")
    )


def _passport_in_v3_9_0_scope(doc: Any) -> bool:
    corpus = doc.get("literature_corpus")
    if not isinstance(corpus, list) or len(corpus) == 0:
        return True
    return any(_entry_has_v3_9_0_signals(e) for e in corpus)


def migrate_passport(
    path: Path,
    *,
    dry_run: bool,
    verbose: bool = False,
) -> dict[str, Any]:
    doc = load_passport(path)

    report: dict[str, Any] = {
        "in_scope": False,
        "seeded_keys": [],
        "preserved_keys": [],
        "out_of_scope": False,
    }

    def _log(msg: str) -> None:
        if verbose:
            print(f"[{path}] {msg}", file=sys.stderr)

    if doc is None or not isinstance(doc, dict):
        raise PassportShapeError(
            f"{path}: passport YAML must be a mapping "
            f"(got {type(doc).__name__}); cannot seed terminal_policies"
        )

    if not _passport_in_v3_9_0_scope(doc):
        report["out_of_scope"] = True
        _log(
            "out of scope (pre-v3.9.0 — run migrate_literature_corpus_to_v3_9_0.py first)"
        )
        return report

    report["in_scope"] = True

    if "terminal_policies" not in doc:
        new_block = dict(DEFAULT_TERMINAL_POLICIES)
        report["seeded_keys"] = sorted(new_block)
        if not dry_run:
            doc["terminal_policies"] = new_block
        _log(f"seed terminal_policies (whole block absent): {report['seeded_keys']}")
        if not dry_run:
            dump_passport(path, doc)
        return report

    existing = doc["terminal_policies"]
    if isinstance(existing, dict):
        for key, default_value in DEFAULT_TERMINAL_POLICIES.items():
            if key in existing:
                report["preserved_keys"].append(key)
                _log(f"preserve terminal_policies.{key}={existing[key]!r} (already set)")
            else:
                report["seeded_keys"].append(key)
                if not dry_run:
                    existing[key] = default_value
                _log(f"seed terminal_policies.{key}={default_value!r}")
        report["seeded_keys"].sort()
        report["preserved_keys"].sort()
    else:
        raise PassportShapeError(
            f"{path}: existing 'terminal_policies' must be a mapping "
            f"(got {type(existing).__name__}); refusing to overwrite — "
            f"fix the value by hand"
        )

    if report["seeded_keys"] and not dry_run:
        dump_passport(path, doc)

    return report


def _print_report(path: Path, report: dict[str, Any], dry_run: bool) -> None:
    mode = "(DRY RUN) " if dry_run else ""
    if report["out_of_scope"]:
        print(
            f"v3.10 migration {mode}{path}: OUT OF SCOPE "
            f"(pre-v3.9.0 — run migrate_literature_corpus_to_v3_9_0.py first)"
        )
        return
    verb = "would-seed" if dry_run else "seeded"
    print(
        f"v3.10 migration {mode}{path}: "
        f"{verb}={report['seeded_keys']} "
        f"preserved={report['preserved_keys']} "
        f"dry_run={dry_run}"
    )


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Seed passport-level terminal_policies (default advisory) on "
            "v3.9.0-onward literature_corpus passports. Pure local transform; "
            "deep-merge (only absent keys), idempotent. "
            "See docs/design/2026-05-31-ars-v3.10-policy-layer-rescope-spec.md §3 PR-B item 12"
        )
    )
    parser.add_argument("path", type=Path, help="Passport YAML file")
    parser.add_argument(
        "--dry-run", action="store_true", help="Show proposed seed, write nothing"
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Per-key logging to stderr"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv or sys.argv[1:])
    try:
        report = migrate_passport(
            args.path, dry_run=args.dry_run, verbose=args.verbose
        )
    except PassportShapeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    _print_report(args.path, report, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
