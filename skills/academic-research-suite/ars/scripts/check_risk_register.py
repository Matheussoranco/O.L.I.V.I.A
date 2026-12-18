#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _markdown_lint_util import (  # noqa: E402
    NON_RELATIVE_LINK_PREFIXES,
    RelativeLinkFailure,
    code_spans,
    link_targets,
    links_to,
    relative_link_failure,
    strip_non_rendering,
)
from check_stage_capability_matrix import (  # noqa: E402
    _BEHAVIORAL_STATUSES,
    _load,
    _status,
)

DOC_RELPATH = Path("docs/RISK_REGISTER.md")
MATRIX_RELPATH = Path("shared/contracts/capability/stage_capability_matrix.json")
README_RELPATH = Path("README.md")

_CITE_RE = re.compile(
    r"`([A-Za-z_]+)`\s*\((?:capability matrix row\s+`([A-Za-z0-9_.]+)`"
    r"|asserted here; no capability-matrix row)\)"
)
_CITE_PHRASES = ("capability matrix row", "asserted here")
_EVIDENCE_BULLET_PREFIX = "- **Evidence status**:"
_SEGMENT_RE = re.compile(r"\n(?=- \*\*|#)")

_ASSERTED_ALLOWED = frozenset({"DESIGNED", "NOT_RUN", "OUT_OF_SCOPE"})

_EXPECTED_MATRIX_ROW_CITATIONS = frozenset(
    {
        "retrieval.citation_existence_gate",
        "integrity_check.claim_verification",
        "revision.claim_drift_guard",
        "review.calibration",
    }
)


def _doc_text(root: Path) -> str:
    return strip_non_rendering(
        (root / DOC_RELPATH).read_text(encoding="utf-8")
    )


def _looks_like_repo_path(token: str) -> bool:
    if "/" not in token or token.startswith("/"):
        return False
    if "://" in token:
        return False
    return True


def referenced_paths(doc_text: str) -> tuple[list[str], list[str]]:
    links = []
    for target in link_targets(doc_text):
        if target.startswith(NON_RELATIVE_LINK_PREFIXES):
            continue
        links.append(target)
    spans = [
        token
        for token in code_spans(doc_text)
        if _looks_like_repo_path(token)
    ]
    return links, spans


def check_pointer_integrity(root: Path) -> list[str]:
    errors: list[str] = []
    root_abs = root.resolve()
    doc_dir = (root / DOC_RELPATH).parent
    links, spans = referenced_paths(_doc_text(root))
    for target in links:
        path_part, _, fragment = target.partition("#")
        failure = relative_link_failure(root, root / DOC_RELPATH, target)
        if failure is RelativeLinkFailure.ESCAPES_REPOSITORY:
            errors.append(
                f"RR-1: {DOC_RELPATH} links to {target!r}, which escapes "
                "the repository root"
            )
        elif failure is RelativeLinkFailure.DOES_NOT_EXIST:
            errors.append(
                f"RR-1: {DOC_RELPATH} links to {target!r}, which does not "
                f"exist relative to {doc_dir.name}/"
            )
        elif failure is RelativeLinkFailure.ANCHOR_ON_NON_MARKDOWN:
            errors.append(
                f"RR-1: {DOC_RELPATH} links to {target!r}, an anchor "
                "on a non-markdown target"
            )
        elif failure is RelativeLinkFailure.ANCHOR_NOT_FOUND:
            errors.append(
                f"RR-1: {DOC_RELPATH} links to {target!r}, but no "
                f"heading in {path_part!r} has id {fragment!r}"
            )
    for token in spans:
        resolved = (root / token).resolve()
        if not resolved.is_relative_to(root_abs) or not resolved.exists():
            errors.append(
                f"RR-1: {DOC_RELPATH} cites repo path `{token}`, which does "
                "not exist"
            )
    return errors


def check_status_mirroring(root: Path) -> list[str]:
    errors: list[str] = []
    doc_text = _doc_text(root)
    try:
        matrix = _load(root / MATRIX_RELPATH)
    except ValueError as exc:
        return [f"RR-2: cannot load {MATRIX_RELPATH}: {exc}"]
    rows = {row.get("row_id"): _status(row) for row in matrix.get("rows", [])}

    cited_matrix_rows: set[str] = set()
    for segment in _SEGMENT_RE.split(doc_text):
        first_line = segment.strip().split("\n", 1)[0]
        is_evidence_bullet = segment.strip().startswith(_EVIDENCE_BULLET_PREFIX)
        cites = _CITE_RE.findall(segment)

        consumed = _CITE_RE.sub("", segment)
        for phrase in _CITE_PHRASES:
            if phrase in consumed:
                errors.append(
                    f"RR-2: {phrase!r} appears outside a well-formed "
                    f"citation in segment starting {first_line!r}"
                )

        if is_evidence_bullet and not cites:
            errors.append(
                f"RR-2: evidence-status bullet carries no recognized "
                f"citation: {first_line!r}"
            )

        for status, row_id in cites:
            if status not in _BEHAVIORAL_STATUSES:
                errors.append(
                    f"RR-2: status {status!r} not in matrix vocabulary "
                    f"{_BEHAVIORAL_STATUSES}"
                )
            if row_id:
                if is_evidence_bullet:
                    cited_matrix_rows.add(row_id)
                if row_id not in rows:
                    errors.append(
                        f"RR-2: capability matrix row {row_id!r} does not "
                        f"exist in {MATRIX_RELPATH}"
                    )
                elif rows[row_id] != status:
                    errors.append(
                        f"RR-2: register states {status!r} for matrix row "
                        f"{row_id!r} but the matrix records {rows[row_id]!r}"
                    )
            elif status in _BEHAVIORAL_STATUSES and status not in _ASSERTED_ALLOWED:
                errors.append(
                    f"RR-2: asserted-here citation may not claim {status!r}; "
                    "the matrix is the sole authority for measurement "
                    "statuses"
                )

    for row_id in sorted(_EXPECTED_MATRIX_ROW_CITATIONS - cited_matrix_rows):
        errors.append(
            f"RR-2: expected matrix-row citation {row_id!r} is no longer "
            "present in an Evidence-status bullet; update "
            "_EXPECTED_MATRIX_ROW_CITATIONS in the same commit if intentional"
        )
    return errors


def check_inbound_link(root: Path) -> list[str]:
    doc_abs = (root / DOC_RELPATH).resolve()
    surface = root / README_RELPATH
    if links_to(surface.read_text(encoding="utf-8"), surface.parent, doc_abs):
        return []
    return [
        f"RR-3: {README_RELPATH} carries no rendered link to {DOC_RELPATH}"
    ]


def run_all_checks(root: Path) -> list[str]:
    if not (root / DOC_RELPATH).exists():
        return [f"RR-1: {DOC_RELPATH} is missing"]
    errors: list[str] = []
    errors.extend(check_pointer_integrity(root))
    errors.extend(check_status_mirroring(root))
    errors.extend(check_inbound_link(root))
    return errors


def main() -> int:
    root = _SCRIPTS_DIR.parent
    errors = run_all_checks(root)
    if errors:
        for line in errors:
            print(f"ERROR: {line}", file=sys.stderr)
        print(
            f"check_risk_register: {len(errors)} violation(s)",
            file=sys.stderr,
        )
        return 1
    print("check_risk_register: OK (RR-1..RR-3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
