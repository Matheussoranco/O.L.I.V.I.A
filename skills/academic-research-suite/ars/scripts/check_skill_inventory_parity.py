#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from _skill_lint import (
    SKILLS_TABLE_ROW_FULL,
    SKILLS_TABLE_ROW_PREFIX,
    heading_section,
    iter_skill_files,
)

SKILLS_DIR = "skills"
CLAUDE_MD = Path(".claude") / "CLAUDE.md"
MARKETPLACE_JSON = Path(".claude-plugin") / "marketplace.json"
PLUGIN_JSON = Path(".claude-plugin") / "plugin.json"
MODE_REGISTRY_MD = Path("MODE_REGISTRY.md")

SKILLS_OVERVIEW_HEADING = "## Skills Overview"
TABLE_ROW_FULL_RE = re.compile(SKILLS_TABLE_ROW_FULL)
TABLE_ROW_ANY_RE = re.compile(r"^\|\s*`([^`]+)`")
CANONICAL_NAME_RE = re.compile(r"[a-z0-9-]+")
TABLE_SEPARATOR_RE = re.compile(r"^\|\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
MANIFEST_SKILL_RE = re.compile(r"\./([a-z0-9-]+)")
COUNT_CLAIM_RE = re.compile(r"\b(\d+) skills\b", re.IGNORECASE)


def _skills_on_disk(root: Path) -> set[str]:
    return {p.parent.name for p in iter_skill_files(root)}


def _skills_dir_entries(root: Path, violations: list[str]) -> set[str]:
    skills_dir = root / SKILLS_DIR
    if not skills_dir.is_dir():
        violations.append(f"{skills_dir}: directory is missing")
        return set()
    names: set[str] = set()
    for entry in sorted(skills_dir.iterdir(), key=lambda p: p.name):
        names.add(entry.name)
        expected = root / entry.name
        if not entry.is_symlink():
            violations.append(
                f"{entry}: must be a symlink to ../{entry.name}, "
                f"found a real {'directory' if entry.is_dir() else 'file'}"
            )
            continue
        try:
            target = entry.resolve(strict=True)
        except (FileNotFoundError, RuntimeError):
            violations.append(f"{entry}: dangling symlink")
            continue
        if target != expected.resolve():
            violations.append(
                f"{entry}: symlink resolves to {target}, expected {expected}"
            )
    return names


def _overview_table_lines(section: str) -> list[str]:
    lines = iter(section.splitlines())
    table: list[str] = []
    for line in lines:
        if line.strip() == "":
            if table:
                break
            continue
        if not line.lstrip().startswith("|"):
            break
        table.append(line)
    return table


def _cell_count(row: str) -> int:
    inner = row.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") else inner
    return len(re.split(r"(?<!\\)\|", inner))


def _claude_table_rows(root: Path, violations: list[str]) -> set[str]:
    claude_md = root / CLAUDE_MD
    if not claude_md.is_file():
        violations.append(f"{claude_md}: file is missing")
        return set()
    text = claude_md.read_text(encoding="utf-8")
    section = heading_section(text, SKILLS_OVERVIEW_HEADING)
    if section is None:
        violations.append(
            f"{claude_md}: '{SKILLS_OVERVIEW_HEADING}' H2 is missing"
        )
        return set()
    rows: set[str] = set()
    table = _overview_table_lines(section)
    if len(table) < 2 or not TABLE_SEPARATOR_RE.match(table[1]):
        violations.append(
            f"{claude_md}: '{SKILLS_OVERVIEW_HEADING}' is not followed by a GFM "
            f"table (header row then a |---| separator row)"
        )
        return set()
    header_cells, separator_cells = _cell_count(table[0]), _cell_count(table[1])
    if header_cells != separator_cells:
        violations.append(
            f"{claude_md}: Skills Overview header has {header_cells} cells but "
            f"its separator row has {separator_cells}; GFM requires them equal"
        )
        return set()
    data_rows = table[2:]
    for line in data_rows:
        any_row = TABLE_ROW_ANY_RE.match(line)
        if any_row is None:
            violations.append(
                f"{claude_md}: Skills Overview data row {line.strip()!r} has no "
                f"backticked skill name in its first cell"
            )
            continue
        name = any_row.group(1)
        if CANONICAL_NAME_RE.fullmatch(name) is None:
            violations.append(
                f"{claude_md}: Skills Overview row names {name!r}, which is not "
                f"a canonical skill directory name ([a-z0-9-]+); both lints "
                f"would otherwise ignore this row"
            )
            continue
        rows.add(name)
        if TABLE_ROW_FULL_RE.match(line) is None:
            violations.append(
                f"{claude_md}: Skills Overview row for '{name}' lacks a "
                f"'vX.Y.Z' token after the name (check_version_consistency.py "
                f"skips such rows, so the version would go unchecked)"
            )
    if not rows:
        violations.append(
            f"{claude_md}: '{SKILLS_OVERVIEW_HEADING}' table has no "
            f"backticked skill rows"
        )
    return rows


def _load_json(path: Path, violations: list[str]) -> dict | None:
    if not path.is_file():
        violations.append(f"{path}: file is missing")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        violations.append(f"{path}: invalid JSON ({exc.msg} at line {exc.lineno})")
        return None
    if not isinstance(data, dict):
        violations.append(f"{path}: top level must be an object")
        return None
    return data


def _marketplace_skills(
    root: Path, violations: list[str]
) -> tuple[set[str], list[str]]:
    path = root / MARKETPLACE_JSON
    data = _load_json(path, violations)
    if data is None:
        return set(), []
    plugins = data.get("plugins")
    if not isinstance(plugins, list) or not plugins:
        violations.append(f"{path}: 'plugins' must be a non-empty list")
        return set(), []
    names: set[str] = set()
    descriptions: list[str] = []
    if isinstance(data.get("description"), str):
        descriptions.append(data["description"])
    for index, plugin in enumerate(plugins):
        if not isinstance(plugin, dict):
            violations.append(f"{path}: plugins[{index}] must be an object")
            continue
        description = plugin.get("description")
        if isinstance(description, str):
            descriptions.append(description)
        skills = plugin.get("skills")
        if not isinstance(skills, list):
            violations.append(
                f"{path}: plugins[{index}].skills must be a list of './<name>' "
                f"paths (symlink-blind importers read this list)"
            )
            continue
        for raw in skills:
            match = MANIFEST_SKILL_RE.fullmatch(raw) if isinstance(raw, str) else None
            if match is None:
                violations.append(
                    f"{path}: plugins[{index}].skills entry {raw!r} must be "
                    f"'./<name>' with a single lowercase path segment"
                )
                continue
            names.add(match.group(1))
    return names, descriptions


def _check_count_claim(
    label: str, text: str, expected: int, violations: list[str]
) -> None:
    for claimed in COUNT_CLAIM_RE.findall(text):
        if int(claimed) != expected:
            violations.append(
                f"{label}: claims '{claimed} skills' but {expected} "
                f"top-level skill directories exist"
            )


def _report_set_diff(
    on_disk: set[str], other: set[str], surface: str, violations: list[str]
) -> None:
    for name in sorted(on_disk - other):
        violations.append(
            f"skill '{name}' exists on disk (top-level {name}/SKILL.md) but "
            f"is not listed in {surface}"
        )
    for name in sorted(other - on_disk):
        violations.append(
            f"{surface} lists skill '{name}' but no top-level {name}/SKILL.md "
            f"exists"
        )


def run_all_checks(root: Path) -> list[str]:
    violations: list[str] = []
    on_disk = _skills_on_disk(root)
    if not on_disk:
        violations.append(
            f"{root}: no top-level <name>/SKILL.md found (wrong --path?)"
        )
        return violations

    symlinked = _skills_dir_entries(root, violations)
    _report_set_diff(on_disk, symlinked, f"{SKILLS_DIR}/ symlinks", violations)

    table = _claude_table_rows(root, violations)
    _report_set_diff(
        on_disk, table, f"{CLAUDE_MD} Skills Overview table", violations
    )

    manifest, market_descriptions = _marketplace_skills(root, violations)
    _report_set_diff(
        on_disk, manifest, f"{MARKETPLACE_JSON} plugins[].skills", violations
    )
    for description in market_descriptions:
        _check_count_claim(
            f"{MARKETPLACE_JSON} description", description, len(on_disk), violations
        )

    plugin = _load_json(root / PLUGIN_JSON, violations)
    if plugin is not None:
        description = plugin.get("description")
        if isinstance(description, str):
            _check_count_claim(
                f"{PLUGIN_JSON} description", description, len(on_disk), violations
            )

    registry = root / MODE_REGISTRY_MD
    if registry.is_file():
        _check_count_claim(
            str(MODE_REGISTRY_MD),
            registry.read_text(encoding="utf-8"),
            len(on_disk),
            violations,
        )
    else:
        violations.append(f"{registry}: file is missing")
    return violations


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--path",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
    )
    args = parser.parse_args()
    violations = run_all_checks(args.path)
    if violations:
        for v in violations:
            print(f"ERROR: {v}")
        print(f"\n{len(violations)} violation(s) found.", file=sys.stderr)
        return 1
    print(
        "OK: skill inventory is identical across top-level directories, "
        "skills/ symlinks, the CLAUDE.md table, and the marketplace manifest."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
