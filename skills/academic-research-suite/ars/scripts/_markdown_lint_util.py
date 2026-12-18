#!/usr/bin/env python3
from __future__ import annotations

import re
from enum import Enum
from pathlib import Path

_LINK_RE = re.compile(r"(?<!\!)\[[^\]]*\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")

_CODE_SPAN_RE = re.compile(r"`([^`\n]+)`")

_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_QUOTE_PREFIX_RE = re.compile(r"^(\s{0,3}>\s?)+")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$", re.MULTILINE)
_FENCE_OPEN_RE = re.compile(r"`{3,}|~{3,}")

NON_RELATIVE_LINK_PREFIXES = ("http://", "https://", "mailto:", "#")


class RelativeLinkFailure(str, Enum):

    ESCAPES_REPOSITORY = "escapes_repository"
    DOES_NOT_EXIST = "does_not_exist"
    ANCHOR_ON_NON_MARKDOWN = "anchor_on_non_markdown"
    ANCHOR_NOT_FOUND = "anchor_not_found"


def _strip_fenced_code(md_text: str) -> str:
    kept: list[str] = []
    fence: str | None = None
    for line in md_text.split("\n"):
        content = _QUOTE_PREFIX_RE.sub("", line).lstrip(" ")
        if fence is None:
            opener = _FENCE_OPEN_RE.match(content)
            if opener:
                fence = opener.group(0)
                continue
        else:
            if re.match(rf"{re.escape(fence[0])}{{{len(fence)},}}\s*$", content):
                fence = None
            continue
        kept.append(line)
    return "\n".join(kept)


def _strip_html_comments(md_text: str) -> str:
    kept: list[str] = []
    lines = md_text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        content = _QUOTE_PREFIX_RE.sub("", line)
        stripped = content.lstrip(" ")
        indent = len(content) - len(stripped)
        if indent <= 3 and stripped.startswith("<!--"):
            while i < len(lines) and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        kept.append(line)
        i += 1
    return _HTML_COMMENT_RE.sub("", "\n".join(kept))


def strip_non_rendering(md_text: str) -> str:
    return _strip_html_comments(_strip_fenced_code(md_text))


def github_slug(heading: str) -> str:
    text = heading.strip().lower()
    text = re.sub(r"[*_`]", "", text)
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def heading_slugs(md_text: str) -> set[str]:
    return {
        github_slug(match.group(1))
        for match in _HEADING_RE.finditer(strip_non_rendering(md_text))
    }


def anchor_resolves(md_text: str, fragment: str) -> bool:
    return fragment in heading_slugs(md_text)


def link_targets(text: str) -> list[str]:
    return _LINK_RE.findall(text)


def code_spans(text: str) -> list[str]:
    return _CODE_SPAN_RE.findall(text)


def extract_link_targets(md_text: str) -> list[str]:
    return link_targets(_CODE_SPAN_RE.sub("", strip_non_rendering(md_text)))


def links_to(md_text: str, surface_dir: Path, target_abs: Path) -> bool:
    for target in extract_link_targets(md_text):
        if target.startswith(NON_RELATIVE_LINK_PREFIXES):
            continue
        path_part = target.partition("#")[0]
        if path_part and (surface_dir / path_part).resolve() == target_abs:
            return True
    return False


def relative_link_failure(
    repo_root: Path,
    source_path: Path,
    target: str,
) -> RelativeLinkFailure | None:
    root_abs = repo_root.resolve()
    path_part, separator, fragment = target.partition("#")
    resolved = (
        source_path.resolve()
        if not path_part
        else (source_path.parent / path_part).resolve()
    )

    if not resolved.is_relative_to(root_abs):
        return RelativeLinkFailure.ESCAPES_REPOSITORY
    if not resolved.exists():
        return RelativeLinkFailure.DOES_NOT_EXIST

    checks_anchor = bool(fragment) or (bool(separator) and not path_part)
    if not checks_anchor:
        return None
    if resolved.suffix.lower() != ".md":
        return RelativeLinkFailure.ANCHOR_ON_NON_MARKDOWN
    if not anchor_resolves(resolved.read_text(encoding="utf-8"), fragment):
        return RelativeLinkFailure.ANCHOR_NOT_FOUND
    return None
