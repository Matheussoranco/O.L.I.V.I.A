#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import yaml

from _skill_lint import SKILLS_TABLE_ROW_FULL, parse_frontmatter, FrontmatterError


TABLE_TOKEN_RE = re.compile(SKILLS_TABLE_ROW_FULL, re.MULTILINE)
SUITE_TOKEN_RE = re.compile(
    r"^\s*-\s*\*\*Suite version\*\*:\s*([A-Za-z0-9.\-_+]+)", re.MULTILINE
)
CHANGELOG_TOKEN_RE = re.compile(r"^##\s*\[([A-Za-z0-9.\-_+]+)\]", re.MULTILINE)
SEMVER_STRICT_RE = re.compile(r"^\d+(?:\.\d+){2,3}$")

_VSEG = r"(\d+(?:\.\d+){2,3})"
README_BADGE_RE = re.compile(r"badge/version-v" + _VSEG + r"(?!\.?\d)", re.IGNORECASE)
DOCS_VERSION_RE = re.compile(r"(?<![\w.])v" + _VSEG + r"(?![\d.\-+A-Za-z])")
H2_RE = re.compile(r"^##\s+(.*?)\s*$", re.MULTILINE)
H2_VERSION_RE = re.compile(r"(?<![\w.])v" + _VSEG + r"(?![\d.\-A-Za-z])")

NON_VERSION_CHANGELOG_TOKENS = frozenset({"Unreleased"})

AGENT_CLAIM_RE = re.compile(r"(\d+)(?:-agent\b|\s+prompt\s+roles\b)")

CHANGELOG_BODY_MIN_CHARS = 100
CHANGELOG_DATE_RE = re.compile(r"\]\s*-\s*(\d{4}-\d{2}-\d{2})(?!\d)")
LAST_UPDATED_RE = re.compile(
    r"^\s*-\s*\*\*Last Updated\*\*:\s*(\S+)", re.MULTILINE
)
LAST_UPDATED_MAX_DAYS = 7
KEY_ADDITIONS_RE = re.compile(
    r"^##\s+v(\d+(?:\.\d+){1,3})\s+Key Additions", re.MULTILINE
)
NEXT_ENTRY_RE = re.compile(r"##\s+\[")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
POSITIONING_VERSION_RE = re.compile(r"\(Version\s+([^)]*)\)")

PIPELINE_SKILL_NAME = "academic-pipeline"


def _parse_iso_date(raw: str) -> date | None:
    if not ISO_DATE_RE.match(raw):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _version_tuple(token: str) -> tuple[int, ...]:
    return tuple(int(p) for p in token.split("."))


def _version_le(a: str, b: str) -> bool:
    ta, tb = _version_tuple(a), _version_tuple(b)
    n = max(len(ta), len(tb))
    return ta + (0,) * (n - len(ta)) <= tb + (0,) * (n - len(tb))


def _is_strict_semver(token: str) -> bool:
    return bool(SEMVER_STRICT_RE.match(token))


def _parse_table_versions(
    claude_md_text: str,
) -> tuple[dict[str, str], list[tuple[str, str]]]:
    valid: dict[str, str] = {}
    invalid: list[tuple[str, str]] = []
    for skill, raw in TABLE_TOKEN_RE.findall(claude_md_text):
        if _is_strict_semver(raw):
            valid[skill] = raw
        else:
            invalid.append((skill, raw))
    return valid, invalid


def _parse_suite_version(claude_md_text: str) -> tuple[str | None, str | None]:
    m = SUITE_TOKEN_RE.search(claude_md_text)
    if m is None:
        return None, None
    raw = m.group(1)
    if _is_strict_semver(raw):
        return raw, None
    return None, raw


def _parse_changelog_latest(
    changelog_text: str,
) -> tuple[str | None, str | None, str | None, str]:
    for m in CHANGELOG_TOKEN_RE.finditer(changelog_text):
        raw = m.group(1)
        if raw in NON_VERSION_CHANGELOG_TOKENS:
            continue
        if not _is_strict_semver(raw):
            return None, raw, None, ""
        line_end = changelog_text.find("\n", m.end())
        if line_end == -1:
            line_end = len(changelog_text)
        heading_line = changelog_text[m.start():line_end]
        date_m = CHANGELOG_DATE_RE.search(heading_line)
        body = changelog_text[line_end : _next_entry_offset(changelog_text, line_end)]
        return raw, None, date_m.group(1) if date_m else None, body
    return None, None, None, ""


def _next_entry_offset(text: str, start: int) -> int:
    in_fence = False
    i = start
    n = len(text)
    while i < n:
        line_end = text.find("\n", i)
        if line_end == -1:
            line_end = n
        line = text[i:line_end]
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
        elif not in_fence and NEXT_ENTRY_RE.match(line):
            return i
        i = line_end + 1
    return n


def check(root: Path, tag: str | None = None) -> list[str]:
    errors: list[str] = []

    claude_md = root / ".claude" / "CLAUDE.md"
    if not claude_md.is_file():
        errors.append(f"{claude_md}: not found")
        return errors
    claude_text = claude_md.read_text(encoding="utf-8")

    table_versions, invalid_table_rows = _parse_table_versions(claude_text)
    if not table_versions and not invalid_table_rows:
        errors.append(
            f"{claude_md}: Skills Overview table has no parseable "
            "`<skill>` vX.Y.Z rows"
        )
    for skill, raw in invalid_table_rows:
        errors.append(
            f"{claude_md}: table row {skill!r} has invalid version "
            f"token v{raw!r} (expected canonical N.N.N or N.N.N.N)"
        )

    suite_version, invalid_suite_token = _parse_suite_version(claude_text)
    if suite_version is None and invalid_suite_token is None:
        errors.append(
            f"{claude_md}: missing '**Suite version**: X.Y.Z' line"
        )
    elif invalid_suite_token is not None:
        errors.append(
            f"{claude_md}: Suite version token {invalid_suite_token!r} is "
            "not a canonical N.N.N or N.N.N.N version"
        )

    changelog = root / "CHANGELOG.md"
    latest_date: str | None = None
    latest: str | None = None
    if not changelog.is_file():
        errors.append(f"{changelog}: not found")
    else:
        latest, invalid_latest, latest_date, latest_body = (
            _parse_changelog_latest(changelog.read_text(encoding="utf-8"))
        )
        if latest is None and invalid_latest is None:
            errors.append(f"{changelog}: no '## [X.Y.Z]' entry found")
        elif invalid_latest is not None:
            errors.append(
                f"{changelog}: latest entry token {invalid_latest!r} is "
                "not a canonical N.N.N or N.N.N.N version"
            )
        elif suite_version is not None and latest != suite_version:
            errors.append(
                f"{claude_md}: Suite version {suite_version!r} does not match "
                f"CHANGELOG latest entry {latest!r}"
            )
        if latest is not None:
            body_len = len(latest_body.strip())
            if body_len < CHANGELOG_BODY_MIN_CHARS:
                errors.append(
                    f"{changelog}: latest entry [{latest}] body is {body_len} "
                    f"chars — release notes must be >= "
                    f"{CHANGELOG_BODY_MIN_CHARS} chars"
                )

    if latest is not None:
        errors.extend(
            _check_last_updated_freshness(
                claude_md, claude_text, changelog, latest_date
            )
        )

    for skill_name, table_version in sorted(table_versions.items()):
        skill_md = root / skill_name / "SKILL.md"
        if not skill_md.is_file():
            errors.append(
                f"{claude_md}: table lists {skill_name!r} v{table_version} "
                f"but {skill_md} does not exist"
            )
            continue
        try:
            fm = parse_frontmatter(skill_md)
        except FrontmatterError as exc:
            errors.append(str(exc))
            continue
        if fm is None:
            errors.append(f"{skill_md}: missing YAML frontmatter")
            continue
        metadata = fm.get("metadata") or {}
        declared = metadata.get("version")
        if declared is None:
            errors.append(f"{skill_md}: metadata.version is missing")
            continue
        declared_str = str(declared)
        if declared_str != table_version:
            errors.append(
                f"{claude_md}: {skill_name!r} listed as v{table_version} but "
                f"{skill_md} metadata.version is {declared_str!r}"
            )

    if suite_version is not None:
        pipeline_in_table = table_versions.get(PIPELINE_SKILL_NAME)
        if pipeline_in_table is not None and pipeline_in_table != suite_version:
            errors.append(
                f"{claude_md}: {PIPELINE_SKILL_NAME} listed as "
                f"v{pipeline_in_table} but suite version is {suite_version!r} "
                "(pipeline tracks the suite release)"
            )

    if suite_version is not None:
        errors.extend(_check_plugin_manifests(root, suite_version))
        errors.extend(_check_readme_badge(root, suite_version))
        errors.extend(_check_docs_versions(root, suite_version))
        errors.extend(_check_key_additions(claude_md, claude_text, suite_version))
        errors.extend(_check_citation_surfaces(root, suite_version, latest_date))

    if tag is not None:
        tag_version = tag[1:] if tag.startswith("v") else tag
        if suite_version is None:
            errors.append(
                f"tag {tag!r} cannot be verified: .claude/CLAUDE.md has no "
                "usable Suite version to compare against (fix the suite "
                "version before tagging)"
            )
        elif tag_version != suite_version:
            errors.append(
                f"tag {tag!r} does not match suite version "
                f"{suite_version!r} (CHANGELOG latest entry / "
                ".claude/CLAUDE.md must be promoted before tagging)"
            )

    errors.extend(_check_zhtw_heading_parity(root))

    errors.extend(_check_agent_count_claim(root))

    return errors


def _check_plugin_manifests(root: Path, suite_version: str) -> list[str]:
    errors: list[str] = []

    plugin_json = root / ".claude-plugin" / "plugin.json"
    if not plugin_json.is_file():
        errors.append(f"{plugin_json}: not found")
    else:
        try:
            data = json.loads(plugin_json.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, ValueError) as exc:
            errors.append(f"{plugin_json}: invalid JSON ({exc})")
        else:
            v = data.get("version")
            if v is None:
                errors.append(f"{plugin_json}: missing 'version' key")
            elif str(v) != suite_version:
                errors.append(
                    f"{plugin_json}: version {str(v)!r} does not match suite "
                    f"version {suite_version!r}"
                )

    marketplace = root / ".claude-plugin" / "marketplace.json"
    if not marketplace.is_file():
        errors.append(f"{marketplace}: not found")
    else:
        try:
            data = json.loads(marketplace.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, ValueError) as exc:
            errors.append(f"{marketplace}: invalid JSON ({exc})")
        else:
            plugins = data.get("plugins")
            if not isinstance(plugins, list) or not plugins:
                errors.append(f"{marketplace}: 'plugins' is missing or empty")
            else:
                for i, entry in enumerate(plugins):
                    v = (entry or {}).get("version") if isinstance(entry, dict) else None
                    if v is None:
                        errors.append(
                            f"{marketplace}: plugins[{i}] missing 'version' key"
                        )
                    elif str(v) != suite_version:
                        errors.append(
                            f"{marketplace}: plugins[{i}] version {str(v)!r} does "
                            f"not match suite version {suite_version!r}"
                        )

    return errors


def _check_readme_badge(root: Path, suite_version: str) -> list[str]:
    errors: list[str] = []
    readme = root / "README.md"
    if not readme.is_file():
        errors.append(f"{readme}: not found")
        return errors
    text = readme.read_text(encoding="utf-8")
    matches = README_BADGE_RE.findall(text)
    if not matches:
        errors.append(f"{readme}: no `badge/version-vX.Y.Z` version badge found")
        return errors
    for raw in matches:
        if raw != suite_version:
            errors.append(
                f"{readme}: version badge v{raw} does not match suite "
                f"version {suite_version!r}"
            )
    return errors


def _check_docs_versions(root: Path, suite_version: str) -> list[str]:
    errors: list[str] = []
    docs = root / "docs"
    if not docs.is_dir():
        return errors
    for md in sorted(docs.rglob("*.md")):
        if "superpowers" in md.relative_to(docs).parts:
            continue
        text = md.read_text(encoding="utf-8")
        for raw in DOCS_VERSION_RE.findall(text):
            if not _is_strict_semver(raw):
                continue
            if not _version_le(raw, suite_version):
                errors.append(
                    f"{md}: cites v{raw} which is ABOVE suite version "
                    f"{suite_version!r} (forward/unknown reference)"
                )
    return errors


def _version_bearing_headings(text: str) -> Counter:
    out: Counter = Counter()
    for h in H2_RE.findall(text):
        m = H2_VERSION_RE.search(h)
        if m:
            out[m.group(1)] += 1
    return out


def _check_zhtw_heading_parity(root: Path) -> list[str]:
    errors: list[str] = []
    docs = root / "docs"
    if not docs.is_dir():
        return errors
    for zh in sorted(docs.rglob("*.zh-TW.md")):
        en = zh.with_name(zh.name.replace(".zh-TW.md", ".md"))
        if not en.is_file():
            errors.append(f"{zh}: no English sibling {en.name}")
            continue
        en_vers = _version_bearing_headings(en.read_text(encoding="utf-8"))
        zh_vers = _version_bearing_headings(zh.read_text(encoding="utf-8"))
        for v, n in sorted((en_vers - zh_vers).items()):
            errors.append(
                f"{zh.name}: missing {n} version-bearing heading(s) for v{v} "
                f"present in {en.name}"
            )
        for v, n in sorted((zh_vers - en_vers).items()):
            errors.append(
                f"{zh.name}: has {n} heading(s) citing v{v} not present in "
                f"{en.name} — version drift"
            )
    return errors


def _check_last_updated_freshness(
    claude_md: Path,
    claude_text: str,
    changelog: Path,
    latest_date: str | None,
) -> list[str]:
    m = LAST_UPDATED_RE.search(claude_text)
    if m is None:
        return [
            f"{claude_md}: missing '- **Last Updated**: YYYY-MM-DD' line"
        ]
    raw = m.group(1)
    last_updated = _parse_iso_date(raw)
    if last_updated is None:
        return [
            f"{claude_md}: Last Updated {raw!r} is not a valid YYYY-MM-DD date"
        ]
    if latest_date is None:
        return [
            f"{changelog}: latest entry has no '- YYYY-MM-DD' date — cannot "
            "check Last Updated freshness against it"
        ]
    changelog_date = _parse_iso_date(latest_date)
    if changelog_date is None:
        return [
            f"{changelog}: latest entry date {latest_date!r} is not a valid "
            "YYYY-MM-DD date"
        ]
    delta = abs((last_updated - changelog_date).days)
    if delta > LAST_UPDATED_MAX_DAYS:
        return [
            f"{claude_md}: Last Updated {raw} is {delta} days from the "
            f"CHANGELOG latest entry date {latest_date} (must be within "
            f"±{LAST_UPDATED_MAX_DAYS} days)"
        ]
    return []


def _check_key_additions(
    claude_md: Path, claude_text: str, suite_version: str
) -> list[str]:
    versions = KEY_ADDITIONS_RE.findall(claude_text)
    if not versions:
        return [
            f"{claude_md}: no '## vX.Y… Key Additions' heading found — the "
            "release's Key Additions section is missing"
        ]
    newest = max(versions, key=_version_tuple)
    newest_t = _version_tuple(newest)
    if _version_tuple(suite_version)[: len(newest_t)] != newest_t:
        return [
            f"{claude_md}: newest Key Additions heading cites v{newest} but "
            f"the suite version is {suite_version!r}"
        ]
    return []


def _check_agent_count_claim(root: Path) -> list[str]:
    plugin_json = root / ".claude-plugin" / "plugin.json"
    if not plugin_json.is_file():
        return []
    try:
        data = json.loads(plugin_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError):
        return []
    description = data.get("description")
    if not isinstance(description, str):
        return []
    claims = [int(m.group(1)) for m in AGENT_CLAIM_RE.finditer(description)]
    if not claims:
        return []
    actual = len({
        p.resolve()
        for p in root.rglob("*_agent.md")
        if ".git" not in p.parts
        and p.relative_to(root).parts[0] != "agents"
    })
    return [
        f"{plugin_json}: description claims an agent count of {claimed} "
        f"but the tree has {actual} unique *_agent.md files (agents/ "
        f"mirror aliases excluded, symlinks deduplicated)"
        for claimed in claims
        if claimed != actual
    ]


def _check_citation_surfaces(
    root: Path, suite_version: str, latest_date: str | None
) -> list[str]:
    errors: list[str] = []
    cff = root / "CITATION.cff"
    if not cff.is_file():
        errors.append(f"{cff}: not found")
    else:
        try:
            data = yaml.safe_load(cff.read_text(encoding="utf-8"))
        except (yaml.YAMLError, ValueError):
            data = None
        if not isinstance(data, dict):
            errors.append(f"{cff}: not parseable as a YAML mapping")
        else:
            raw = data.get("version")
            if raw is None:
                errors.append(f"{cff}: no 'version' key found")
            else:
                token = str(raw)
                if not _is_strict_semver(token):
                    errors.append(
                        f"{cff}: version token {token!r} is not a canonical "
                        "N.N.N or N.N.N.N version"
                    )
                elif token != suite_version:
                    errors.append(
                        f"{cff}: version {token!r} does not match suite "
                        f"version {suite_version!r}"
                    )
            released = data.get("date-released")
            if released is None:
                errors.append(f"{cff}: no 'date-released' key found")
            elif latest_date is not None:
                base = _parse_iso_date(latest_date)
                if isinstance(released, datetime):
                    rel = None
                elif isinstance(released, date):
                    rel = released
                else:
                    rel = _parse_iso_date(str(released))
                if rel is None:
                    errors.append(
                        f"{cff}: date-released {str(released)!r} is not a "
                        "strict YYYY-MM-DD date"
                    )
                elif (
                    base is not None
                    and abs((rel - base).days) > LAST_UPDATED_MAX_DAYS
                ):
                    errors.append(
                        f"{cff}: date-released {rel.isoformat()} is more than "
                        f"{LAST_UPDATED_MAX_DAYS} days from the latest "
                        f"CHANGELOG entry date {latest_date} (stale release "
                        "metadata)"
                    )
    positioning = root / "POSITIONING.md"
    if positioning.is_file():
        for raw_token in POSITIONING_VERSION_RE.findall(
            positioning.read_text(encoding="utf-8")
        ):
            token = raw_token.strip()
            if not _is_strict_semver(token):
                errors.append(
                    f"{positioning}: citation prose token {token!r} is not a "
                    "canonical N.N.N or N.N.N.N version"
                )
            elif token != suite_version:
                errors.append(
                    f"{positioning}: citation prose cites Version {token} but "
                    f"suite version is {suite_version!r}"
                )
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--path",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
    )
    parser.add_argument(
        "--tag",
        help="git tag ref (e.g. v3.14.0, leading 'v' optional); must equal "
        "the suite version — used by the tag-version-match workflow",
    )
    args = parser.parse_args()

    errors = check(args.path, tag=args.tag)
    if errors:
        print("Version consistency check failed:")
        for err in errors:
            print(f"- {err}")
        return 1
    print("Version consistency check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
