#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

REF_PATTERN = re.compile(r"<!--ref:([A-Za-z][A-Za-z0-9_:-]*)\s*([^-]*?)-->")
ANCHOR_PATTERN = re.compile(
    r"<!--anchor:(quote|page|section|paragraph|none):([^>]*?)-->"
)
ANY_ANCHOR_PATTERN = re.compile(r"<!--anchor:")
VALID_KINDS = {"quote", "page", "section", "paragraph", "none"}
QUOTE_WORD_CAP = 25


def _strip_fenced_code_blocks(text: str) -> str:
    out_lines = []
    in_fence = False
    fence_char = None
    for line in text.split("\n"):
        stripped = line.lstrip()
        if not in_fence:
            if stripped.startswith("```") or stripped.startswith("~~~"):
                in_fence = True
                fence_char = stripped[:3]
                out_lines.append(line)
                continue
            out_lines.append(line)
        else:
            if stripped.startswith(fence_char):
                in_fence = False
                fence_char = None
                out_lines.append(line)
                continue
            out_lines.append("")
    return "\n".join(out_lines)


def _check_quote_premature_terminator(text: str, path: Path) -> list[str]:
    violations: list[str] = []
    pos = 0
    open_marker = "<!--anchor:quote:"
    while True:
        start = text.find(open_marker, pos)
        if start == -1:
            break
        first_close = text.find("-->", start + len(open_marker))
        if first_close == -1:
            pos = start + len(open_marker)
            continue
        after_close = first_close + 3
        next_open = text.find("<!--", after_close)
        if next_open == -1:
            next_open = len(text)
        trailing = text[after_close:next_open]
        if "-->" in trailing:
            line_no = text.count("\n", 0, start) + 1
            violations.append(
                f"{path}:{line_no}: quote anchor contains unencoded "
                f"`-->` (HTML comment terminator) inside its value, "
                f"causing premature comment close at byte {first_close}; "
                f"v3.7.3 F10 — percent-encode `-` as `%2D` per F1 rule"
            )
        pos = after_close
    return violations


def lint_file(path: Path) -> list[str]:
    if not path.exists():
        return [f"{path}: file does not exist"]
    raw_text = path.read_text(encoding="utf-8")
    text = _strip_fenced_code_blocks(raw_text)
    violations: list[str] = []

    violations.extend(_check_quote_premature_terminator(text, path))

    ref_anchor_pattern = re.compile(
        r"<!--ref:[A-Za-z][A-Za-z0-9_:-]*"
        r"(?:\s+[\w-]+(?:\+[\w-]+)*){0,2}"
        r"\s*-->"
        r"(\s*<!--anchor:([^:>]*):([^>]*?)-->)?"
    )
    for m in ref_anchor_pattern.finditer(text):
        line_no = text.count("\n", 0, m.start()) + 1
        anchor_match = m.group(1)
        if anchor_match is None:
            violations.append(
                f"{path}:{line_no}: ref marker without trailing anchor "
                f"(v3.7.3 R-L3-1-A): {m.group(0)!r}"
            )
            continue
        kind = m.group(2)
        value = m.group(3)
        if kind not in VALID_KINDS:
            violations.append(
                f"{path}:{line_no}: invalid anchor kind {kind!r}; "
                f"must be one of {sorted(VALID_KINDS)}"
            )
            continue
        if kind != "none" and unquote(value).strip() == "":
            violations.append(
                f"{path}:{line_no}: empty anchor value for kind "
                f"{kind!r} (decoded; v3.7.3 F9+F19); only `none` may "
                f"have an empty value, every other kind requires a "
                f"non-empty locator payload"
            )
            continue
        if kind == "quote":
            decoded = unquote(value)
            word_count = len(decoded.split())
            if word_count > QUOTE_WORD_CAP:
                violations.append(
                    f"{path}:{line_no}: quote anchor exceeds {QUOTE_WORD_CAP} "
                    f"words by whitespace split (got {word_count}); "
                    f"v3.7.3 R-L3-1-B — replace with page or section locator"
                )
            if "--" in value:
                violations.append(
                    f"{path}:{line_no}: quote anchor contains raw `--` "
                    f"in URL-encoded value; v3.7.3 F1 requires `-` to be "
                    f"percent-encoded as `%2D` to prevent premature HTML "
                    f"comment termination"
                )

    strict_ref_ranges: list[tuple[int, int]] = []
    for m in ref_anchor_pattern.finditer(text):
        ref_open = m.start()
        ref_close = text.find("-->", ref_open) + 3
        strict_ref_ranges.append((ref_open, ref_close))
    broad_ref_pattern = re.compile(r"<!--ref:([^>]*?)-->")
    for m in broad_ref_pattern.finditer(text):
        start = m.start()
        covered = any(s <= start < e for (s, e) in strict_ref_ranges)
        if not covered:
            line_no = text.count("\n", 0, start) + 1
            violations.append(
                f"{path}:{line_no}: malformed ref marker — does not "
                f"match the v3.7.3 ref shape "
                f"(slug + 0-2 status tokens): {m.group(0)!r}; "
                f"v3.7.3 F14 — fix the ref or remove it"
            )

    orphan_pattern = re.compile(
        r"<!--anchor:([^:>]*):([^>]*?)-->"
    )
    for m in orphan_pattern.finditer(text):
        preceding = text[: m.start()]
        if not re.search(
            r"<!--ref:[A-Za-z][A-Za-z0-9_:-]*(?:\s+[\w-]+(?:\+[\w-]+)*){0,2}\s*-->\s*$",
            preceding,
        ):
            line_no = text.count("\n", 0, m.start()) + 1
            violations.append(
                f"{path}:{line_no}: orphan anchor marker without preceding "
                f"ref marker: {m.group(0)!r}"
            )

    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="markdown files to lint",
    )
    args = parser.parse_args()

    total_violations: list[str] = []
    for p in args.paths:
        total_violations.extend(lint_file(p))

    if total_violations:
        print("\n".join(total_violations), file=sys.stderr)
        print(
            f"\n[v3.7.3 three-layer-citation lint] FAILED "
            f"({len(total_violations)} violation(s))",
            file=sys.stderr,
        )
        return 1

    print(
        f"[v3.7.3 three-layer-citation lint] PASSED "
        f"({len(args.paths)} file(s) scanned)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
