#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

FLAG_TOKEN = "ARS_PASSPORT_RESET"
PROTOCOL_TOKEN = "passport_as_reset_boundary"
PROTOCOL_FILENAME = "passport_as_reset_boundary.md"
PROTOCOL_PARENT_DIRNAME = "references"

SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "dist",
    "build",
    ".gstack",
    ".context",
    ".codex-rounds",
}


def _is_under_skip_dir(path: Path, root: Path) -> bool:
    try:
        rel = path.relative_to(root)
    except ValueError:
        return False
    return any(part in SKIP_DIRS for part in rel.parts)


def _read_text_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def _is_protocol_doc(path: Path) -> bool:
    return path.name == PROTOCOL_FILENAME and path.parent.name == PROTOCOL_PARENT_DIRNAME


def scan(root: Path) -> list[str]:
    violations: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if _is_under_skip_dir(path, root):
            continue

        content = _read_text_or_none(path)
        if content is None or FLAG_TOKEN not in content:
            continue

        if _is_protocol_doc(path):
            continue

        if PROTOCOL_TOKEN not in content:
            rel = path.relative_to(root).as_posix()
            violations.append(
                f"{rel}: mentions {FLAG_TOKEN} but does not reference "
                f"{PROTOCOL_TOKEN} (co-location required by ARS v3.6.3 contract)"
            )

    return violations


_FENCED_YAML_RE = re.compile(
    r"```ya?ml[ \t]*\r?\n(.*?)\r?\n```",
    re.DOTALL,
)


def scan_duplicate_option_values(root: Path) -> list[str]:
    violations: list[str] = []
    for path in sorted(root.rglob("*.md")):
        if not path.is_file():
            continue
        if _is_under_skip_dir(path, root):
            continue

        content = _read_text_or_none(path)
        if content is None or "pending_decision" not in content:
            continue

        rel = path.relative_to(root).as_posix()
        for match in _FENCED_YAML_RE.finditer(content):
            block_text = match.group(1)
            if "pending_decision" not in block_text:
                continue

            try:
                data = yaml.safe_load(block_text)
            except yaml.YAMLError:
                continue

            if not isinstance(data, dict):
                continue

            entries = data.get("reset_boundary", [])
            if not isinstance(entries, list):
                continue

            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                pd = entry.get("pending_decision")
                if not isinstance(pd, dict):
                    continue
                options = pd.get("options", [])
                if not isinstance(options, list):
                    continue

                seen: set[str] = set()
                duplicates: set[str] = set()
                for opt in options:
                    if not isinstance(opt, dict):
                        continue
                    val = opt.get("value")
                    if val is None:
                        continue
                    if val in seen:
                        duplicates.add(str(val))
                    seen.add(str(val))

                entry_hash = entry.get("hash", "<unknown>")
                for dup in sorted(duplicates):
                    violations.append(
                        f"{rel}: pending_decision.options[] in entry "
                        f"hash={entry_hash} contains duplicate value "
                        f"'{dup}'. Values must be unique within each options "
                        f"array (ARS v3.6.3 contract)."
                    )

    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Enforce the ARS v3.6.3 passport-reset co-location contract: every "
            f"file mentioning {FLAG_TOKEN} must also reference {PROTOCOL_TOKEN}."
        )
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Repo root to scan (default: current directory).",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"error: --root {args.root} is not a directory", file=sys.stderr)
        return 2

    violations = scan(root)
    violations += scan_duplicate_option_values(root)
    if violations:
        print("Passport reset contract lint FAILED:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
