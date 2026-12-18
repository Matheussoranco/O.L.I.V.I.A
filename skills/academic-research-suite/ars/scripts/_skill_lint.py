from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

SKILLS_TABLE_ROW_PREFIX = r"^\|\s*`([a-z0-9-]+)`"
SKILLS_TABLE_ROW_FULL = SKILLS_TABLE_ROW_PREFIX + r"\s+v([A-Za-z0-9.\-_+]+)\s*\|"

SKIP_DIRS = frozenset(
    {"shared", "scripts", "docs", ".git", ".github", "examples", ".local-plans", ".claude"}
)


class FrontmatterError(Exception):
    pass


def _uses_codex_workflow_overlay(root: Path) -> bool:
    manifest_path = root.parent / "manifest.json"
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return False
    return isinstance(manifest, dict) and manifest.get("generated_for") == "codex"


def iter_skill_files(root: Path) -> list[Path]:
    results: list[Path] = []
    codex_overlay = _uses_codex_workflow_overlay(root)
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name in SKIP_DIRS:
            continue
        skill_md = child / "SKILL.md"
        if skill_md.is_file():
            results.append(skill_md)
            continue
        workflow_md = child / "WORKFLOW.md"
        if codex_overlay and workflow_md.is_file():
            results.append(workflow_md)
    return results


def parse_frontmatter(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    match = re.match(r"\A---\r?\n(?P<fm>.*?)(?:\r?\n)---(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        raise FrontmatterError(f"{path}: missing closing YAML frontmatter fence")
    fm = match.group("fm")
    try:
        data = yaml.safe_load(fm) or {}
    except yaml.YAMLError as exc:
        raise FrontmatterError(f"{path}: malformed YAML frontmatter: {exc}") from exc
    if not isinstance(data, dict):
        raise FrontmatterError(
            f"{path}: YAML frontmatter must be a mapping/object, got {type(data).__name__}"
        )
    return data


def split_frontmatter(text: str) -> tuple[dict | None, str]:
    if not text.startswith("---"):
        return None, text
    match = re.match(r"\A---\r?\n(?P<fm>.*?)(?:\r?\n)---(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        return None, text
    try:
        data = yaml.safe_load(match.group("fm")) or {}
    except yaml.YAMLError:
        return None, text
    if not isinstance(data, dict):
        return None, text
    return data, text[match.end():]


def check_metadata_field(
    root: Path,
    field: str,
    legal_values: set[str] | frozenset[str],
) -> list[str]:
    violations: list[str] = []
    skills = iter_skill_files(root)
    if not skills:
        violations.append(f"no workflow entry files found under {root}")
        return violations
    for path in skills:
        try:
            fm = parse_frontmatter(path)
        except FrontmatterError as exc:
            violations.append(str(exc))
            continue
        if fm is None:
            violations.append(f"{path}: missing YAML frontmatter")
            continue
        metadata = fm.get("metadata") or {}
        if field not in metadata:
            violations.append(f"{path}: metadata.{field} is missing")
            continue
        value = metadata[field]
        if value not in legal_values:
            violations.append(
                f"{path}: metadata.{field} = {value!r}, "
                f"must be one of {sorted(legal_values)}"
            )
    return violations


def h2_section_body(text: str, heading: str) -> str | None:
    body: list[str] = []
    in_section = False
    for line in text.splitlines():
        if line.startswith(heading):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if in_section:
            body.append(line)
    return "\n".join(body) if in_section else None


def check_section_literals(invariant: int, text: str, heading: str,
                           label: str,
                           literals: dict[str, str]) -> list[str]:
    section = h2_section_body(text, heading)
    if section is None:
        return [f"invariant {invariant}: {label} section '{heading}' missing"]
    return [
        f"invariant {invariant}: {label} section lost the "
        f"{name} literal ({literal!r})"
        for name, literal in literals.items()
        if literal not in section
    ]


def heading_section(text: str, heading: str) -> str | None:
    open_level = len(heading) - len(heading.lstrip("#"))
    stop = re.compile(rf"#{{1,{open_level}}} ")
    fence_re = re.compile(r"[ ]{0,3}(`{3,}|~{3,})")
    fence_close_re = re.compile(r"[ ]{0,3}(`{3,}|~{3,})\s*$")
    fence: str | None = None
    started = False
    body: list[str] = []
    for line in text.splitlines(keepends=True):
        m = fence_re.match(line)
        if fence is not None:
            mc = fence_close_re.match(line)
            if mc and mc.group(1)[0] == fence[0] and len(mc.group(1)) >= len(fence):
                fence = None
            if started:
                body.append(line)
            continue
        if m:
            fence = m.group(1)
            if started:
                body.append(line)
            continue
        if not started:
            if line.rstrip("\n") == heading:
                started = True
            continue
        if stop.match(line):
            break
        body.append(line)
    return "".join(body) if started else None


def norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def read_or_exit2(root: Path, rel: str) -> str:
    p = root / rel
    if not p.is_file():
        print(f"ERROR: required file missing: {rel}", file=sys.stderr)
        raise SystemExit(2)
    return p.read_text(encoding="utf-8")


def run_lint(field: str, legal_values: set[str] | frozenset[str], ok_message: str) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--path",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
    )
    args = parser.parse_args()

    violations = check_metadata_field(args.path, field, legal_values)
    if violations:
        for v in violations:
            print(f"ERROR: {v}")
        print(f"\n{len(violations)} violation(s) found.", file=sys.stderr)
        return 1
    print(ok_message)
    return 0
