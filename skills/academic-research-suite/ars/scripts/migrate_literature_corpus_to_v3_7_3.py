#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping

try:
    import contamination_signals as cs
    from _passport_yaml import dump_passport, load_passport
    from adapters._common import now_iso
except ImportError:
    from scripts import contamination_signals as cs
    from scripts._passport_yaml import dump_passport, load_passport
    from scripts.adapters._common import now_iso


_SKIP_ALREADY_MIGRATED = "skipped_already_migrated"
_SKIP_INSUFFICIENT_DATA = "skipped_insufficient_data"
_MANUAL_UNMATCHED_OMITTED = "manual_unmatched_omitted"


def discover_passports(directory: Path) -> Iterable[Path]:
    return [p for p in directory.iterdir() if p.is_file() and p.suffix == ".yaml"]


def _is_complete(signals: Mapping[str, Any], entry: Mapping[str, Any]) -> bool:
    if "preprint_post_llm_inflection" not in signals:
        return False
    if entry.get("obtained_via") == "manual":
        return True
    return "semantic_scholar_unmatched" in signals


def _is_insufficient(entry: Mapping[str, Any]) -> bool:
    return not isinstance(entry.get("year"), int)


def migrate_passport(
    path: Path,
    *,
    ss_client: cs.SemanticScholarClient,
    dry_run: bool,
    verbose: bool = False,
) -> dict[str, int]:
    doc = load_passport(path)
    corpus = doc.get("literature_corpus") if doc else None
    report = {
        "processed": 0,
        "patched": 0,
        _SKIP_ALREADY_MIGRATED: 0,
        _SKIP_INSUFFICIENT_DATA: 0,
        _MANUAL_UNMATCHED_OMITTED: 0,
    }
    if not corpus:
        return report

    def _log(msg: str) -> None:
        if verbose:
            print(f"[{path}] {msg}", file=sys.stderr)

    mutated = False
    for entry in corpus:
        report["processed"] += 1
        key = entry.get("citation_key", "<no-citation-key>")
        existing = entry.get("contamination_signals")
        if existing is not None and _is_complete(existing, entry):
            report[_SKIP_ALREADY_MIGRATED] += 1
            _log(f"{key}: skip (already migrated)")
            continue
        if _is_insufficient(entry):
            report[_SKIP_INSUFFICIENT_DATA] += 1
            _log(f"{key}: skip (insufficient data — missing year)")
            continue
        signals, omissions = cs.build_signals_with_omissions(entry, ss_client)
        if existing is not None:
            added_any = False
            for sig_key, value in signals.items():
                if sig_key not in existing:
                    existing[sig_key] = value
                    cs.clear_signal_omission(entry, sig_key)
                    added_any = True
            for field in omissions:
                if field not in existing and cs.record_signal_omission(
                        entry, field):
                    added_any = True
            if not added_any:
                report[_SKIP_ALREADY_MIGRATED] += 1
                _log(f"{key}: skip (partial entry, no new fields computable)")
                continue
            if "contamination_signals_backfilled_at" not in entry:
                entry["contamination_signals_backfilled_at"] = now_iso()
            _log(f"{key}: patch (partial-fill recovery, fields added)")
        else:
            entry["contamination_signals"] = signals
            for field in omissions:
                cs.record_signal_omission(entry, field)
            entry["contamination_signals_backfilled_at"] = now_iso()
            _log(f"{key}: patch (signals={dict(signals)})")
        report["patched"] += 1
        if entry.get("obtained_via") == "manual":
            report[_MANUAL_UNMATCHED_OMITTED] += 1
        mutated = True

    if mutated and not dry_run:
        dump_passport(path, doc)
    return report


def migrate_directory(
    directory: Path,
    *,
    ss_client: cs.SemanticScholarClient,
    dry_run: bool,
    verbose: bool = False,
) -> dict[str, int]:
    agg = {"files_processed": 0, "entries_processed": 0, "entries_patched": 0}
    for path in discover_passports(directory):
        agg["files_processed"] += 1
        r = migrate_passport(
            path, ss_client=ss_client, dry_run=dry_run, verbose=verbose
        )
        agg["entries_processed"] += r["processed"]
        agg["entries_patched"] += r["patched"]
        cs.reset_client_outage_latch(ss_client)
    return agg


def _build_default_ss_client() -> cs.SemanticScholarClient:
    from semantic_scholar_client import SemanticScholarClient
    return SemanticScholarClient()


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill v3.7.3 contamination_signals on pre-v3.7.3 "
            "literature_corpus[] entries. See "
            "docs/migration/v3.7.3-contamination-signals-backfill.md"
        )
    )
    parser.add_argument("path", type=Path, help="Passport YAML file or directory")
    parser.add_argument(
        "--dry-run", action="store_true", help="Show proposed changes, write nothing"
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Per-entry logging to stderr"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv or sys.argv[1:])
    try:
        client = _build_default_ss_client()
    except NotImplementedError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.path.is_dir():
        agg = migrate_directory(
            args.path,
            ss_client=client,
            dry_run=args.dry_run,
            verbose=args.verbose,
        )
        print(
            f"files_processed={agg['files_processed']} "
            f"entries_processed={agg['entries_processed']} "
            f"entries_patched={agg['entries_patched']} "
            f"dry_run={args.dry_run}"
        )
    else:
        report = migrate_passport(
            args.path,
            ss_client=client,
            dry_run=args.dry_run,
            verbose=args.verbose,
        )
        print(
            f"processed={report['processed']} patched={report['patched']} "
            f"skipped_already_migrated={report[_SKIP_ALREADY_MIGRATED]} "
            f"skipped_insufficient_data={report[_SKIP_INSUFFICIENT_DATA]} "
            f"dry_run={args.dry_run}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
