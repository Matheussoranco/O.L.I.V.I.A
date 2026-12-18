#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

from _markdown_lint_util import (
    NON_RELATIVE_LINK_PREFIXES,
    RelativeLinkFailure,
    extract_link_targets,
    github_slug,
    links_to,
    relative_link_failure,
    strip_non_rendering,
)

DOC_RELPATH = Path("docs/CONTROL_AVAILABILITY.md")
SETUP_RELPATH = Path("docs/SETUP.md")
INBOUND_LINK_SURFACES = (Path("README.md"), SETUP_RELPATH)

_METHOD_HEADING_RE = re.compile(r"^###\s+Method\b.*$", re.MULTILINE)


def check_links_resolve(root: Path) -> list[str]:
    errors: list[str] = []
    doc_path = root / DOC_RELPATH
    text = doc_path.read_text(encoding="utf-8")
    for target in extract_link_targets(text):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        path_part, _, fragment = target.partition("#")
        failure = relative_link_failure(root, doc_path, target)
        if failure is RelativeLinkFailure.ESCAPES_REPOSITORY:
            errors.append(
                f"CA-1: link target '{path_part}' escapes the repository "
                f"(from {DOC_RELPATH})"
            )
        elif failure is RelativeLinkFailure.DOES_NOT_EXIST:
            errors.append(
                f"CA-1: link target '{path_part}' does not exist "
                f"(from {DOC_RELPATH})"
            )
        elif failure is RelativeLinkFailure.ANCHOR_ON_NON_MARKDOWN:
            errors.append(
                f"CA-1: anchor on non-markdown target '{target}'"
            )
        elif failure is RelativeLinkFailure.ANCHOR_NOT_FOUND:
            if not path_part:
                errors.append(
                    f"CA-1: intra-doc anchor '{target}' has no matching "
                    f"heading in {DOC_RELPATH}"
                )
            else:
                errors.append(
                    f"CA-1: anchor '#{fragment}' not found in "
                    f"'{path_part}' (heading renamed or removed?)"
                )
    return errors


def check_method_coverage(root: Path) -> list[str]:
    errors: list[str] = []
    setup_path = (root / SETUP_RELPATH).resolve()
    setup_text = setup_path.read_text(encoding="utf-8")
    doc_path = root / DOC_RELPATH
    doc_text = doc_path.read_text(encoding="utf-8")
    linked_fragments = set()
    for target in extract_link_targets(doc_text):
        if target.startswith(NON_RELATIVE_LINK_PREFIXES):
            continue
        path_part, _, fragment = target.partition("#")
        if not fragment:
            continue
        if (doc_path.parent / path_part).resolve() == setup_path:
            linked_fragments.add(fragment)
    for match in _METHOD_HEADING_RE.finditer(strip_non_rendering(setup_text)):
        heading = match.group(0).lstrip("#").strip()
        slug = github_slug(heading)
        if slug not in linked_fragments:
            errors.append(
                f"CA-2: SETUP heading '{heading}' has no link from "
                f"{DOC_RELPATH} — new or renamed install method missing "
                f"from the channel table"
            )
    return errors


def check_inbound_links(root: Path) -> list[str]:
    errors: list[str] = []
    doc_abs = (root / DOC_RELPATH).resolve()
    for rel in INBOUND_LINK_SURFACES:
        surface = root / rel
        text = surface.read_text(encoding="utf-8")
        if not links_to(text, surface.parent, doc_abs):
            errors.append(
                f"CA-3: {rel} no longer links to {DOC_RELPATH.name} "
                f"(#757 acceptance criterion)"
            )
    return errors


def run_all_checks(root: Path) -> list[str]:
    doc_path = root / DOC_RELPATH
    if not doc_path.exists():
        return [f"CA-1: {DOC_RELPATH} is missing"]
    errors: list[str] = []
    errors.extend(check_links_resolve(root))
    errors.extend(check_method_coverage(root))
    errors.extend(check_inbound_links(root))
    return errors


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    errors = run_all_checks(root)
    if errors:
        for line in errors:
            print(f"ERROR: {line}", file=sys.stderr)
        print(
            f"check_control_availability: {len(errors)} violation(s)",
            file=sys.stderr,
        )
        return 1
    print("check_control_availability: OK (CA-1..CA-3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
