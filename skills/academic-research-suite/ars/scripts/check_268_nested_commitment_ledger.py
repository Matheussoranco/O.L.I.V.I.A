#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
SEED = REPO / "evals/calibration/commitment_ledger_seed.yaml"
SCHEMA = REPO / "shared/handoff_schemas.md"
RE_REVIEW = REPO / "academic-paper-reviewer/references/re_review_mode_protocol.md"

EXTRACTION_FIELDS = ("commitment_text", "commitment_type", "required_evidence_type")
STATUS_ENUM = {"fulfilled", "partial", "not-fulfilled", "explicitly-rejected-with-rationale"}
NONFULFILLED = STATUS_ENUM - {"fulfilled"}

INDEX_NOTATION = re.compile(r"\b(?:fulfillment_status|unfulfilled_rationale)\s*\[\s*\w+\s*\]")


def _blank_rationale(com: dict) -> bool:
    val = com.get("unfulfilled_rationale")
    return val is None or not str(val).strip()


def check_seed(seed: dict) -> list[str]:
    errors: list[str] = []
    cases = seed.get("cases", [])
    if not cases:
        errors.append("seed carries no cases")
        return errors
    for case in cases:
        cid = case.get("case_id", "<no-id>")

        for legacy in ("expected_fulfillment_status", "expected_unfulfilled_rationale"):
            if legacy in case:
                errors.append(f"N2 {cid}: retired parallel-list key `{legacy}` present")

        commitments = case.get("expected_commitments", [])
        for idx, com in enumerate(commitments):
            where = f"{cid}[{idx}]"
            if not isinstance(com, dict):
                errors.append(f"N1 {where}: commitment entry is not a mapping")
                continue
            for field in EXTRACTION_FIELDS:
                if field not in com:
                    errors.append(f"N1 {where}: missing extraction field `{field}`")

            status = com.get("fulfillment_status")
            has_rationale = "unfulfilled_rationale" in com
            if status is not None:
                if status not in STATUS_ENUM:
                    errors.append(f"N3 {where}: fulfillment_status `{status}` not in enum")
                if status == "fulfilled" and has_rationale:
                    errors.append(
                        f"N3 {where}: fulfilled commitment carries unfulfilled_rationale "
                        "(omit it — no \"\" placeholder in nested shape)"
                    )
                if status in NONFULFILLED and has_rationale and _blank_rationale(com):
                    errors.append(
                        f"N3 {where}: non-fulfilled status `{status}` carries empty "
                        "unfulfilled_rationale (must be non-empty, or omit the key to trigger gap)"
                    )
            elif has_rationale:
                errors.append(
                    f"N3 {where}: unfulfilled_rationale present without fulfillment_status"
                )

        if "expected_commitment_gap" in case:
            expected_gap = case["expected_commitment_gap"]
            if not isinstance(expected_gap, bool):
                errors.append(
                    f"N3b {cid}: expected_commitment_gap must be a boolean, got "
                    f"{type(expected_gap).__name__} ({expected_gap!r})"
                )
            actual_gap = any(
                isinstance(com, dict)
                and com.get("fulfillment_status") in NONFULFILLED
                and _blank_rationale(com)
                for com in commitments
            )
            if isinstance(expected_gap, bool) and actual_gap != expected_gap:
                errors.append(
                    f"N3b {cid}: expected_commitment_gap={expected_gap} "
                    f"contradicts per-commitment shape (actual gap={actual_gap})"
                )
    return errors


def check_index_notation(label: str, text: str) -> list[str]:
    errors: list[str] = []
    for m in INDEX_NOTATION.finditer(text):
        line_no = text.count("\n", 0, m.start()) + 1
        errors.append(f"{label}:{line_no}: surviving index notation `{m.group(0)}`")
    return errors


def main() -> int:
    errors: list[str] = []

    if not SEED.exists():
        errors.append(f"missing seed file: {SEED}")
    else:
        errors += check_seed(yaml.safe_load(SEED.read_text(encoding="utf-8")))

    if not SCHEMA.exists():
        errors.append(f"missing schema file: {SCHEMA}")
    else:
        errors += check_index_notation("N4 shared/handoff_schemas.md", SCHEMA.read_text(encoding="utf-8"))

    if not RE_REVIEW.exists():
        errors.append(f"missing re-review protocol: {RE_REVIEW}")
    else:
        errors += check_index_notation(
            "N5 re_review_mode_protocol.md", RE_REVIEW.read_text(encoding="utf-8")
        )

    if errors:
        print("#268 nested-commitment-ledger lint FAILED:")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("#268 nested-commitment-ledger lint OK (N1-N5)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
