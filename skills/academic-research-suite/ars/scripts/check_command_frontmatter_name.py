from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

COMMANDS_GLOB = "commands/*.md"

NAME_LIKE = re.compile(r"""^\s*(?:name|"name"|'name')\s*:""")
CANONICAL = re.compile(r"^name: (?P<value>.*)$")


def check_file(path: Path) -> list[str]:
    rel = path.as_posix()
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return [f"{rel}: missing frontmatter block (file must start with '---')"]
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return [f"{rel}: unterminated frontmatter block (no closing '---')"]

    name_like = [line for line in lines[1:end] if NAME_LIKE.match(line)]
    if not name_like:
        return [f"{rel}: frontmatter has no `name:` key (required since #633)"]
    if len(name_like) > 1:
        return [
            f"{rel}: {len(name_like)} name-like keys in frontmatter — a "
            f"YAML-equivalent duplicate could override the canonical value"
        ]

    match = CANONICAL.match(name_like[0])
    if match is None:
        return [
            f"{rel}: non-canonical name key spelling {name_like[0]!r} — "
            f"only the exact form `name: <stem>` is accepted"
        ]

    expected = path.stem
    value = match.group("value")
    if value != expected:
        return [
            f"{rel}: frontmatter `name: {value}` != filename stem "
            f"`{expected}` (bare-alias exposure would advertise the wrong "
            f"command)"
        ]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="repository root containing commands/ (default: script's parent repo)",
    )
    args = parser.parse_args(argv)

    command_files = sorted(args.repo_root.glob(COMMANDS_GLOB))
    if not command_files:
        print(
            f"ERROR: no files matched {COMMANDS_GLOB} under {args.repo_root} "
            f"(wrong --repo-root, or the inventory moved?)"
        )
        return 1

    violations: list[str] = []
    for path in command_files:
        violations.extend(check_file(path))

    if violations:
        print(f"check_command_frontmatter_name: {len(violations)} violation(s)")
        for v in violations:
            print(f"  - {v}")
        return 1

    print(
        f"check_command_frontmatter_name: OK "
        f"({len(command_files)} command files, all `name:` == filename stem)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
