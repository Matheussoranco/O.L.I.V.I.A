#!/usr/bin/env python3

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGET = REPO_ROOT / "shared" / "templates" / "codex_audit_multifile_template.md"

SECTION_0_H2 = "## Section 0"
SCOPE_REPORT_HEADER = "## Codex Audit Round N — Scope Report"
SECTION_1_HEADING_EXACT = "## Section 1 — Round metadata"

REQUIRED_FIELDS: list[str] = [
    "**Total entries audited:**",
    "**Entries with retrieved original source:**",
    "**Entries description-only (no retrieved source):**",
    "**Audit scope warning:**",
    "**Affected refcodes (description-only):**",
]

REQUIRED_SPLITS: list[str] = [
    "verified-against-source",
    "description-internally-consistent",
    "unaudited-due-to-missing-source",
]

_SCOPE_REPORT_HEADER_LINE_RE = re.compile(
    rf"^{re.escape(SCOPE_REPORT_HEADER)}[ \t]*(?:\n|\Z)",
    re.MULTILINE,
)

_VERDICT_TOKEN = r"(?:verdict|status|result|final|outcome|overall|summary)"
_VERDICT_KEY = rf"(?:[A-Za-z]{{1,15}}\s+){{0,2}}{_VERDICT_TOKEN}"
_SUMMARY_HEADING = rf"^##\s+(?:[A-Za-z][\w-]*\s+){{0,3}}{_VERDICT_TOKEN}\b[^\n]*"

FORBIDDEN_AGGREGATE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"audit\s+summary[^\n]{0,80}\bPASSED\b", re.IGNORECASE),
    re.compile(rf"^\s*{_VERDICT_KEY}\s*:\s*PASSED\b", re.IGNORECASE | re.MULTILINE),
    re.compile(
        rf"{_SUMMARY_HEADING}.{{0,400}}?\bPASSED\b",
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    ),
]

BARE_VERDICT_BEFORE_SECTION_0_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^##\s+[A-Za-z][^\n]{0,80}\b(Summary|Verdict)\b", re.MULTILINE),
    re.compile(r"^\s*verified-against-source\s*:\s*(PASS|FAIL)\b", re.MULTILINE),
    re.compile(rf"^\s*{_VERDICT_KEY}\s*:\s*(PASS|FAIL|PASSED|FAILED)\b", re.IGNORECASE | re.MULTILINE),
]


def _strip_fenced_blocks(text: str) -> str:

    def _replace(match: re.Match[str]) -> str:
        content = match.group(0)
        return "".join(" " if ch != "\n" else "\n" for ch in content)

    pattern = re.compile(
        r"^([ \t]*)(```|~~~)[^\n]*\n.*?^\1\2[ \t]*$",
        re.DOTALL | re.MULTILINE,
    )
    return pattern.sub(_replace, text)


def _find_section_1_position(text_no_fences: str) -> int:
    line_re = re.compile(
        rf"^{re.escape(SECTION_1_HEADING_EXACT)}[ \t]*(?:\n|\Z)",
        re.MULTILINE,
    )
    match = line_re.search(text_no_fences)
    return match.start() if match else -1


def _format_target_for_report(target: Path) -> str:
    try:
        resolved = target.resolve()
    except (OSError, RuntimeError):
        return str(target)
    try:
        return str(resolved.relative_to(REPO_ROOT))
    except ValueError:
        return str(resolved)


def _section_0_block(text_full: str, text_no_fences: str) -> str:
    import re as _re
    section_0_match = _re.search(
        r"^## Section 0\b", text_no_fences, _re.MULTILINE
    )
    if section_0_match is None:
        return ""
    start = section_0_match.start()
    next_h2 = _re.search(r"^## ", text_no_fences[start + 1 :], _re.MULTILINE)
    end = (start + 1 + next_h2.start()) if next_h2 else len(text_full)
    return text_full[start:end]


def check(target: Path) -> tuple[int, list[str]]:
    if not target.exists():
        return 1, [f"FAIL: target file does not exist: {target}"]

    text = text_full = target.read_text(encoding="utf-8")
    text_no_fences = _strip_fenced_blocks(text)
    section_0_only = _section_0_block(text_full, text_no_fences)

    report: list[str] = [f"[v3.7.1 audit-scope-block] target: {_format_target_for_report(target)}"]
    failed: bool = False

    section_1_pos = _find_section_1_position(text_no_fences)
    if section_1_pos == -1:
        failed = True
        report.append(
            "  FAIL [R5]: Section 1 heading exact bytes "
            f"{SECTION_1_HEADING_EXACT!r} missing or shifted; "
            "Q5 additive-prepend invariant broken (spec §3.2 line 131)."
        )

    section_0_anchors = [
        m.start()
        for m in re.finditer(r"^## Section 0\b", text_no_fences, re.MULTILINE)
    ]
    if not section_0_anchors:
        failed = True
        report.append(
            "  FAIL [R1]: Section 0 Scope Report header missing "
            f"(expected H2 anchor starting with {SECTION_0_H2!r} at top level)."
        )
    elif len(section_0_anchors) > 1:
        failed = True
        report.append(
            f"  FAIL [R1]: multiple Section 0 H2 anchors found at top level "
            f"(positions={section_0_anchors}); duplicate-marker hardening rejects "
            f"more than one (compare issue #77 P1-1)."
        )
    elif section_1_pos != -1 and section_0_anchors[0] >= section_1_pos:
        failed = True
        report.append(
            f"  FAIL [R1]: Section 0 anchor (offset {section_0_anchors[0]}) "
            f"appears at or after Section 1 heading (offset {section_1_pos}); "
            f"spec line 146 firm rule: Scope Report must appear BEFORE any "
            f"pass/fail summary."
        )

    if _SCOPE_REPORT_HEADER_LINE_RE.search(section_0_only) is None:
        failed = True
        report.append(
            f"  FAIL [R1]: Scope Report header line {SCOPE_REPORT_HEADER!r} "
            "missing from Section 0 (spec line 134; must appear as a real "
            "heading line, not a prose mention)."
        )

    ordering_boundary: int | None = None
    section_0_start = section_0_anchors[0] if section_0_anchors else None
    if section_0_start is not None:
        scope_header_in_section_0 = _SCOPE_REPORT_HEADER_LINE_RE.search(section_0_only)
        if scope_header_in_section_0 is not None:
            ordering_boundary = section_0_start + scope_header_in_section_0.start()
    if ordering_boundary is None and section_1_pos != -1:
        ordering_boundary = section_1_pos
    if ordering_boundary is None and section_0_start is not None:
        ordering_boundary = section_0_start
    if ordering_boundary is not None:
        prefix = text_full[:ordering_boundary]
        for pattern in BARE_VERDICT_BEFORE_SECTION_0_PATTERNS:
            match = pattern.search(prefix)
            if match is not None:
                failed = True
                anchor = match.group(0).strip()
                report.append(
                    f"  FAIL [R1]: pass/fail summary detected ahead of Scope Report content "
                    f"(anchor: {anchor!r}); spec line 146 requires Scope Report "
                    f"to appear BEFORE any pass/fail summary."
                )
                break

    for field in REQUIRED_FIELDS:
        if field not in section_0_only:
            failed = True
            report.append(
                f"  FAIL [R2]: required Scope Report field missing from Section 0: "
                f"{field!r} (spec lines 136-140)."
            )

    for split in REQUIRED_SPLITS:
        if split not in section_0_only:
            failed = True
            report.append(
                f"  FAIL [R3]: required aggregate-status split missing from Section 0: "
                f"{split!r} (spec lines 147-150)."
            )

    cap_rule_surface_start = (
        section_0_anchors[0] if section_0_anchors else 0
    )
    cap_rule_surface = text_full[cap_rule_surface_start:]
    bare_passed_re = re.compile(r"\bPASSED\b")
    for match in bare_passed_re.finditer(cap_rule_surface):
        start, end = match.start(), match.end()
        left = cap_rule_surface[start - 1] if start > 0 else ""
        right = cap_rule_surface[end] if end < len(cap_rule_surface) else ""
        is_quoted = (
            (left == '"' and right == '"')
            or (left == "'" and right == "'")
            or (left == "`" and right == "`")
            or (left == "“" and right == "”")
        )
        if is_quoted:
            continue
        failed = True
        ctx_start = max(0, start - 30)
        ctx_end = min(len(cap_rule_surface), end + 30)
        excerpt = cap_rule_surface[ctx_start:ctx_end].replace("\n", " ")
        report.append(
            f"  FAIL [R4]: unquoted PASSED token on post-Section-0 surface "
            f"(spec line 152 cap rule). Context: …{excerpt}… "
            "Use quoted form (\"PASSED\", `PASSED`) for self-explanation only."
        )
        break

    if not failed:
        for pattern in FORBIDDEN_AGGREGATE_PATTERNS:
            match = pattern.search(text_full)
            if match is not None:
                failed = True
                report.append(
                    f"  FAIL [R4]: forbidden combined-aggregate 'PASSED' verb in "
                    f"audit summary context: {match.group(0)!r} "
                    "(spec line 152: combined-aggregate 'PASSED' is forbidden)."
                )

    if failed:
        report.append("[v3.7.1 audit-scope-block] FAILED")
        return 1, report
    report.append("[v3.7.1 audit-scope-block] PASS")
    return 0, report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="ARS v3.7.1 Step 2 — D2 audit Scope Report block lint."
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=DEFAULT_TARGET,
        help="Audit prompt template path (default: shared/templates/codex_audit_multifile_template.md).",
    )
    args = parser.parse_args()

    exit_code, report = check(args.target)
    print("\n".join(report))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
