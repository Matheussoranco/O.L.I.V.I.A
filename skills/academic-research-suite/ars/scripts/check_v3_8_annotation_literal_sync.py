from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FINALIZER_MODULE = REPO_ROOT / "scripts" / "claim_audit_finalizer.py"
FORMATTER_AGENT = REPO_ROOT / "academic-paper" / "agents" / "formatter_agent.md"

_HEADING_AFTER_REFUSE = re.compile(r"(?m)^#{1,2}[ \t]+")


def _extract_refuse_block(formatter_text: str) -> str | None:
    marker = "**REFUSE to emit final output**"
    start = formatter_text.find(marker)
    if start == -1:
        return None
    nm = _HEADING_AFTER_REFUSE.search(formatter_text, start + len(marker))
    end = nm.start() if nm else len(formatter_text)
    return formatter_text[start:end]


def _annotation_match_token(annotation_literal: str) -> str:
    earliest = len(annotation_literal)
    for terminator in ("{", " (", " —"):
        idx = annotation_literal.find(terminator)
        if idx != -1 and idx < earliest:
            earliest = idx
    if earliest < len(annotation_literal):
        return annotation_literal[:earliest].rstrip()
    return annotation_literal


_annotation_prefix = _annotation_match_token


def _extract_finalizer_high_warn_constants(source: str) -> dict[str, str]:
    ns: dict[str, object] = {}
    sys.path.insert(0, str(REPO_ROOT))
    try:
        from scripts import claim_audit_finalizer  # noqa: F401  (import for side effect: load constants)

        for name in dir(claim_audit_finalizer):
            if name.startswith("ANNOTATION_HIGH_WARN_"):
                ns[name] = getattr(claim_audit_finalizer, name)
    finally:
        sys.path.remove(str(REPO_ROOT))
    return {name: value for name, value in ns.items() if isinstance(value, str)}


def main() -> int:
    if not FINALIZER_MODULE.exists():
        print(f"[v3.8 annotation-sync] FAIL: missing {FINALIZER_MODULE}")
        return 1
    if not FORMATTER_AGENT.exists():
        print(f"[v3.8 annotation-sync] FAIL: missing {FORMATTER_AGENT}")
        return 1

    constants = _extract_finalizer_high_warn_constants(FINALIZER_MODULE.read_text())
    if len(constants) != 5:
        print(
            f"[v3.8 annotation-sync] FAIL: expected exactly 5 ANNOTATION_HIGH_WARN_* "
            f"constants in claim_audit_finalizer.py; found {len(constants)}: "
            f"{sorted(constants)}"
        )
        return 1

    formatter_text = FORMATTER_AGENT.read_text()
    refuse_block = _extract_refuse_block(formatter_text)
    if refuse_block is None:
        print(
            f"[v3.8 annotation-sync] FAIL: REFUSE-list marker "
            f"'**REFUSE to emit final output**' not found in {FORMATTER_AGENT.name}; "
            f"cannot scope the sync check to the gate rules."
        )
        return 1

    missing: list[tuple[str, str]] = []
    for name, literal in sorted(constants.items()):
        token = _annotation_match_token(literal)
        if token.endswith("]"):
            present = token in refuse_block
        else:
            present = any(
                f"{token}{boundary}" in refuse_block
                for boundary in (" ", "]", "`")
            )
        if not present:
            missing.append((name, token))

    if missing:
        print(
            f"[v3.8 annotation-sync] FAIL: {len(missing)} HIGH-WARN annotation "
            f"literal(s) missing from formatter REFUSE list (spec §5 + §1 "
            f"deliverable 5):"
        )
        for name, prefix in missing:
            print(f"  - {name}: prefix {prefix!r} not found in {FORMATTER_AGENT.name}")
        return 1

    print(
        f"[v3.8 annotation-sync] PASS: all {len(constants)} HIGH-WARN annotation "
        f"prefixes present in formatter_agent.md REFUSE list"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
