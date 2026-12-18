#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SETUP_EN = REPO_ROOT / "docs/SETUP.md"
SETUP_ZH = REPO_ROOT / "docs/SETUP.zh-TW.md"
CANONICAL = REPO_ROOT / "shared/cross_model_verification.md"

ASSIGNMENT_RE = re.compile(r'ARS_CROSS_MODEL="([^"]+)"')

def canonical_model_ids(canonical_text: str) -> set[str]:
    ids: set[str] = set()
    api_id_col: int | None = None
    for line in canonical_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            api_id_col = None
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if api_id_col is None:
            if any("API ID" in c for c in cells):
                api_id_col = next(i for i, c in enumerate(cells) if "API ID" in c)
            continue
        if len(cells) > api_id_col:
            ids.update(
                tok
                for tok in re.findall(r"`([^`]+)`", cells[api_id_col])
                if "*" not in tok
            )
    return ids


def extract_ids(setup_text: str) -> list[str]:
    return ASSIGNMENT_RE.findall(setup_text)


def check(en_text: str, zh_text: str, canonical_text: str) -> list[str]:
    errors: list[str] = []
    en_ids = extract_ids(en_text)
    zh_ids = extract_ids(zh_text)

    for label, ids in (("docs/SETUP.md", en_ids), ("docs/SETUP.zh-TW.md", zh_ids)):
        if not ids:
            errors.append(
                f"{label}: no ARS_CROSS_MODEL example values found — either the "
                f"quick-setup block was removed or the extraction regex went "
                f"stale. Fail-closed per lint contract."
            )

    if en_ids and zh_ids and set(en_ids) != set(zh_ids):
        errors.append(
            f"SETUP en/zh-TW ARS_CROSS_MODEL example drift: "
            f"en={sorted(set(en_ids))} zh-TW={sorted(set(zh_ids))}. The two "
            f"quick-setup bash blocks must carry the same example values."
        )

    known = canonical_model_ids(canonical_text)
    if not known:
        errors.append(
            "shared/cross_model_verification.md: no ids extracted from any "
            "'API ID' table column — the table format changed and the parser "
            "went stale. Fail-closed per lint contract."
        )
        return errors
    for label, ids in (("docs/SETUP.md", en_ids), ("docs/SETUP.zh-TW.md", zh_ids)):
        for model_id in ids:
            if model_id not in known:
                errors.append(
                    f"{label}: ARS_CROSS_MODEL example {model_id!r} is not in "
                    f"the canonical model tables of "
                    f"shared/cross_model_verification.md (B4-F02 drift class; "
                    f"legacy ids in the accepted-note do not count as "
                    f"recommended). Update the example or the canonical table, "
                    f"in the same PR."
                )
    return errors


def main() -> int:
    errors = check(
        SETUP_EN.read_text(encoding="utf-8"),
        SETUP_ZH.read_text(encoding="utf-8"),
        CANONICAL.read_text(encoding="utf-8"),
    )
    if errors:
        print("SETUP cross-model parity lint FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("SETUP cross-model parity lint PASSED: en/zh-TW examples match and "
          "all values are in the canonical lineup.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
