#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FORMATTER = REPO_ROOT / "academic-paper/agents/formatter_agent.md"
DEFAULT_ORCHESTRATOR = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"

V3_9_0_SECTION_HEADER = "## Cite-Time Provenance Finalizer — v3.9.0 extension"

EXPECTED_NEW_V3_9_0_SUFFIXES = {
    "CONTAMINATED-COVERAGE-NOISE",
    "CONTAMINATED-PARTIAL-UNMATCH",
    "CONTAMINATED-TRIANGULATION-UNMATCHED",
}


EXPECTED_ALLOWLIST_TOKENS = {
    "CONTAMINATED-PREPRINT",
    "CONTAMINATED-UNMATCHED",
    "CONTAMINATED-PREPRINT+UNMATCHED",
    "CONTAMINATED-COVERAGE-NOISE",
    "CONTAMINATED-PARTIAL-UNMATCH",
    "CONTAMINATED-TRIANGULATION-UNMATCHED",
    "CONTAMINATED-PREPRINT+COVERAGE-NOISE",
    "CONTAMINATED-PREPRINT+PARTIAL-UNMATCH",
    "CONTAMINATED-PREPRINT+TRIANGULATION-UNMATCHED",
    "CONTAMINATED-ARXIV-UNMATCHED",
    "CONTAMINATED-QUADRANGULATION-UNMATCHED",
    "CONTAMINATED-PREPRINT+ARXIV-UNMATCHED",
    "CONTAMINATED-PREPRINT+QUADRANGULATION-UNMATCHED",
}



def extract_v3_9_0_finalizer_subsection(orchestrator_text: str) -> str:
    lines = orchestrator_text.splitlines()
    in_section = False
    collected: list[str] = []
    for line in lines:
        if line.startswith(V3_9_0_SECTION_HEADER):
            in_section = True
            collected.append(line)
            continue
        if in_section:
            if line.startswith("## "):
                break
            collected.append(line)
    return "\n".join(collected)


EXPECTED_DELTA1_ROWS = {
    "CONTAMINATED-ARXIV-UNMATCHED": "| 1 | 1 |",
    "CONTAMINATED-PREPRINT+ARXIV-UNMATCHED": "| 1 | 1 |",
    "CONTAMINATED-QUADRANGULATION-UNMATCHED": "| 4 | 4 |",
    "CONTAMINATED-PREPRINT+QUADRANGULATION-UNMATCHED": "| 4 | 4 |",
}


def check_marker_syntax(subsection_text: str) -> list[str]:
    table_rows = [ln for ln in subsection_text.splitlines() if "|" in ln]
    table_text = "\n".join(table_rows)
    row_tokens = set(re.findall(r"`(CONTAMINATED-[A-Z+\-]+)`", table_text))
    failures = []
    missing = EXPECTED_NEW_V3_9_0_SUFFIXES - row_tokens
    if missing:
        failures.append(
            f"rule 1 (marker syntax): missing v3.9.0 markers in finalizer "
            f"suffix-table rows: {sorted(missing)}"
        )
    for token, cell in EXPECTED_DELTA1_ROWS.items():
        on_correct_row = any(
            f"`{token}`" in ln and cell in ln for ln in table_rows
        )
        if not on_correct_row:
            failures.append(
                f"rule 1 (matrix row): `{token}` is not on a suffix-table row "
                f"carrying its required {cell} (k, k_max) cell"
            )
    return failures


def check_preprint_composition_order(subsection_text: str) -> list[str]:
    tokens = re.findall(r"`(CONTAMINATED-[A-Z+\-]+)`", subsection_text)
    failures = []
    for tok in tokens:
        body = tok[len("CONTAMINATED-"):]
        if "PREPRINT" in body and "+" in body:
            parts = body.split("+")
            if parts[0] != "PREPRINT":
                failures.append(
                    f"rule 2 (preprint composition order): {tok} has non-leading PREPRINT"
                )
    return failures


def check_legacy_compat(subsection_text: str) -> list[str]:
    failures = []
    seen_bare_legacy = False
    seen_preprint_legacy = False
    for line in subsection_text.splitlines():
        if "semantic_scholar_unmatched" not in line or "| 1 | 1 |" not in line:
            continue
        is_preprint = "| true |" in line
        if is_preprint:
            seen_preprint_legacy = True
            if "`CONTAMINATED-PREPRINT+UNMATCHED`" not in line:
                failures.append(
                    f"rule 3 (legacy compat — preprint variant): k=1 k_max=1 "
                    f"semantic_scholar_unmatched preprint=true row does NOT preserve "
                    f"`CONTAMINATED-PREPRINT+UNMATCHED` legacy suffix"
                )
            if "`CONTAMINATED-PREPRINT+COVERAGE-NOISE`" in line:
                failures.append(
                    f"rule 3 (legacy compat — preprint drift): preprint legacy row contains "
                    f"`CONTAMINATED-PREPRINT+COVERAGE-NOISE` (should be "
                    f"`CONTAMINATED-PREPRINT+UNMATCHED`)"
                )
        else:
            seen_bare_legacy = True
            if "`CONTAMINATED-UNMATCHED`" not in line:
                failures.append(
                    f"rule 3 (legacy compat — bare variant): k=1 k_max=1 "
                    f"semantic_scholar_unmatched preprint=false row does NOT preserve "
                    f"`CONTAMINATED-UNMATCHED` legacy suffix"
                )
            if "`CONTAMINATED-COVERAGE-NOISE`" in line:
                failures.append(
                    f"rule 3 (legacy compat — bare drift): bare legacy row contains "
                    f"`CONTAMINATED-COVERAGE-NOISE` (should be `CONTAMINATED-UNMATCHED`)"
                )
    if not seen_bare_legacy:
        failures.append(
            "rule 3 (legacy compat): bare k=1 k_max=1 semantic_scholar_unmatched legacy row is "
            "MISSING from the v3.9.0 finalizer subsection "
            "(CONTAMINATED-UNMATCHED legacy coverage required)"
        )
    if not seen_preprint_legacy:
        failures.append(
            "rule 3 (legacy compat): preprint k=1 k_max=1 semantic_scholar_unmatched legacy row is "
            "MISSING from the v3.9.0 finalizer subsection "
            "(CONTAMINATED-PREPRINT+UNMATCHED legacy coverage required)"
        )
    return failures


def check_no_high_block(subsection_text: str) -> list[str]:
    block_tokens = re.findall(r"`([A-Z]+(?:-[A-Z]+)*-BLOCK)`", subsection_text)
    if block_tokens:
        return [
            f"rule 4 (no HIGH-BLOCK): backtick-quoted *-BLOCK token in v3.9.0 subsection: "
            f"{block_tokens}"
        ]
    return []



def extract_allowlist_tokens(formatter_text: str) -> set[str]:
    anchor = "DO NOT trigger refusal"
    idx = formatter_text.find(anchor)
    if idx < 0:
        return set()
    paren_start = formatter_text.rfind("(", 0, idx)
    paren_end = formatter_text.find(")", paren_start) if paren_start >= 0 else -1
    if paren_start < 0 or paren_end < 0:
        return set()
    parenthetical = formatter_text[paren_start:paren_end]
    pattern = re.compile(r"`(CONTAMINATED-[A-Z+\-]+)`")
    return set(pattern.findall(parenthetical))


def extract_refusal_rule_tokens(formatter_text: str) -> set[str]:
    anchor_idx = formatter_text.find("DO NOT trigger refusal")
    if anchor_idx < 0:
        return set()
    pre = formatter_text[:anchor_idx]
    rule_pattern = re.compile(r"^\d+\.\s.*$", re.MULTILINE)
    rule_lines = rule_pattern.findall(pre)
    if not rule_lines:
        return set()
    contam_pattern = re.compile(r"`(CONTAMINATED-[A-Z+\-]+)`")
    found = set()
    for line in rule_lines[-15:]:
        found |= set(contam_pattern.findall(line))
    return found



def main() -> int:
    parser = argparse.ArgumentParser(description="v3.9.0 triangulation spec lint")
    parser.add_argument(
        "--formatter-path",
        default=str(DEFAULT_FORMATTER),
        help="Path to formatter_agent.md (for test fixtures)",
    )
    parser.add_argument(
        "--orchestrator-path",
        default=str(DEFAULT_ORCHESTRATOR),
        help="Path to pipeline_orchestrator_agent.md (for test fixtures)",
    )
    args = parser.parse_args()

    formatter_path = Path(args.formatter_path)
    orchestrator_path = Path(args.orchestrator_path)

    if not formatter_path.exists():
        print(f"ERROR: formatter not found: {formatter_path}", file=sys.stderr)
        return 2
    if not orchestrator_path.exists():
        print(f"ERROR: orchestrator not found: {orchestrator_path}", file=sys.stderr)
        return 2

    formatter_text = formatter_path.read_text(encoding="utf-8")
    orchestrator_text = orchestrator_path.read_text(encoding="utf-8")
    subsection = extract_v3_9_0_finalizer_subsection(orchestrator_text)

    failures: list[str] = []

    failures += check_marker_syntax(subsection)
    failures += check_preprint_composition_order(subsection)
    failures += check_legacy_compat(subsection)
    failures += check_no_high_block(subsection)

    allowlist = extract_allowlist_tokens(formatter_text)
    missing = EXPECTED_ALLOWLIST_TOKENS - allowlist
    extra = allowlist - EXPECTED_ALLOWLIST_TOKENS
    if missing:
        failures.append(f"rule 5 (allowlist missing tokens): {sorted(missing)}")
    if extra:
        failures.append(f"rule 5 (allowlist extra tokens): {sorted(extra)}")

    in_refusal = extract_refusal_rule_tokens(formatter_text)
    if in_refusal:
        failures.append(
            f"rule 6 (R-L3-2-E violation — CONTAMINATED-* in refusal rules): {sorted(in_refusal)}"
        )

    if failures:
        print("v3.9.0 triangulation lint FAILED:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1

    print("v3.9.0 triangulation lint OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
