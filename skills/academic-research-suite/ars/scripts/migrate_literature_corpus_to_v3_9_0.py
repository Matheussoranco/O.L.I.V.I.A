#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Mapping

try:
    from _passport_yaml import dump_passport, load_passport
except ImportError:
    from scripts._passport_yaml import dump_passport, load_passport


_SKIP_MANUAL = "skipped_manual"
_SKIP_PRE_V3_7_3 = "skipped_pre_v3_7_3"
_SKIP_COMPLETE = "skipped_complete"


def _entry_in_v3_7_3_scope(entry: Mapping[str, Any]) -> bool:
    sig = entry.get("contamination_signals")
    if sig is None:
        return False
    if entry.get("obtained_via") == "manual":
        return True
    return "semantic_scholar_unmatched" in sig


def _is_complete(sig: Mapping[str, Any]) -> bool:
    return "openalex_unmatched" in sig and "crossref_unmatched" in sig


def migrate_passport(
    path: Path,
    *,
    oa_client: Any,
    cr_client: Any,
    dry_run: bool,
    verbose: bool = False,
) -> dict[str, int]:
    import contamination_signals as cs
    from openalex_client import OpenAlexUnavailable
    from crossref_client import CrossrefUnavailable

    doc = load_passport(path)
    corpus = doc.get("literature_corpus") if doc else None
    report: dict[str, int] = {
        "processed": 0,
        "patched": 0,
        _SKIP_MANUAL: 0,
        _SKIP_PRE_V3_7_3: 0,
        _SKIP_COMPLETE: 0,
        "degraded_openalex": 0,
        "degraded_crossref": 0,
    }
    if not corpus:
        return report

    def _log(msg: str) -> None:
        if verbose:
            print(f"[{path}] {msg}", file=sys.stderr)

    degradation_log: list[str] = []
    mutated = False

    for entry in corpus:
        report["processed"] += 1
        key = entry.get("citation_key", "<no-citation-key>")

        if entry.get("obtained_via") == "manual":
            report[_SKIP_MANUAL] += 1
            _log(f"{key}: skip (manual entry)")
            continue

        if not _entry_in_v3_7_3_scope(entry):
            report[_SKIP_PRE_V3_7_3] += 1
            _log(f"{key}: skip (pre-v3.7.3 — run v3.7.3 migration first)")
            continue

        sig = entry.get("contamination_signals", {})

        if _is_complete(sig):
            report[_SKIP_COMPLETE] += 1
            _log(f"{key}: skip (already complete)")
            continue

        entry_changed = False

        def _reconcile(get_result, sig_key, exc_type, label) -> bool:
            try:
                result = get_result()
            except exc_type as e:
                degradation_log.append(
                    f"[CORPUS MIGRATION INCOMPLETE: {label}] {key}: {e}"
                )
                report[f"degraded_{label}"] += 1
                _log(f"{key}: degraded ({label}) — {e}")
                already = (
                    entry.get("contamination_signal_omissions", {})
                    .get(sig_key) == cs.OMISSION_API_DEGRADED
                )
                if already:
                    return False
                if not dry_run:
                    cs.record_signal_omission(entry, sig_key)
                _log(f"{key}: record omission {sig_key}=api_degraded")
                return True
            if result is None:
                return False
            if not dry_run:
                sig[sig_key] = result
                entry["contamination_signals"] = sig
                cs.clear_signal_omission(entry, sig_key)
            _log(f"{key}: fill {sig_key}={result}")
            return True

        need_oa = "openalex_unmatched" not in sig
        need_cr = "crossref_unmatched" not in sig
        if not need_oa:
            _log(f"{key}: preserve openalex_unmatched (already set)")
        if not need_cr:
            _log(f"{key}: preserve crossref_unmatched (already set)")

        if need_oa and need_cr:
            with ThreadPoolExecutor(max_workers=2) as pool:
                oa_future = pool.submit(cs.resolve_openalex_unmatched, entry, oa_client)
                cr_future = pool.submit(cs.resolve_crossref_unmatched, entry, cr_client)
            oa_changed = _reconcile(
                oa_future.result, "openalex_unmatched", OpenAlexUnavailable, "openalex"
            )
            cr_changed = _reconcile(
                cr_future.result, "crossref_unmatched", CrossrefUnavailable, "crossref"
            )
            entry_changed = oa_changed or cr_changed
        elif need_oa:
            entry_changed = _reconcile(
                lambda: cs.resolve_openalex_unmatched(entry, oa_client),
                "openalex_unmatched", OpenAlexUnavailable, "openalex",
            )
        elif need_cr:
            entry_changed = _reconcile(
                lambda: cs.resolve_crossref_unmatched(entry, cr_client),
                "crossref_unmatched", CrossrefUnavailable, "crossref",
            )

        if entry_changed:
            report["patched"] += 1
            mutated = True

    if mutated and not dry_run:
        dump_passport(path, doc)

    if degradation_log:
        for line in degradation_log:
            print(line, file=sys.stderr)

    return report


def _print_report(path: Path, report: dict[str, int], dry_run: bool) -> None:
    mode = "(DRY RUN) " if dry_run else ""
    would = "would-add" if dry_run else "patched"
    print(
        f"v3.9.0 migration {mode}{path}: "
        f"processed={report['processed']} "
        f"{would}={report['patched']} "
        f"skipped_manual={report[_SKIP_MANUAL]} "
        f"skipped_pre_v3_7_3={report[_SKIP_PRE_V3_7_3]} "
        f"skipped_complete={report[_SKIP_COMPLETE]} "
        f"degraded_openalex={report['degraded_openalex']} "
        f"degraded_crossref={report['degraded_crossref']} "
        f"dry_run={dry_run}"
    )


def _build_default_oa_client():
    from openalex_client import OpenAlexClient
    return OpenAlexClient()


def _build_default_cr_client():
    from crossref_client import CrossrefClient
    return CrossrefClient()


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill v3.9.0 openalex_unmatched + crossref_unmatched on "
            "v3.7.3-onward literature_corpus[] entries. "
            "See docs/design/2026-05-17-ars-v3.9.0-cross-index-triangulation-measurement-spec.md §3.7"
        )
    )
    parser.add_argument("path", type=Path, help="Passport YAML file")
    parser.add_argument(
        "--dry-run", action="store_true", help="Show proposed changes, write nothing"
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Per-entry logging to stderr"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv or sys.argv[1:])
    oa_client = _build_default_oa_client()
    cr_client = _build_default_cr_client()
    report = migrate_passport(
        args.path,
        oa_client=oa_client,
        cr_client=cr_client,
        dry_run=args.dry_run,
        verbose=args.verbose,
    )
    _print_report(args.path, report, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
