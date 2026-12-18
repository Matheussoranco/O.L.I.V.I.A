#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _block(text: str, header_re: str) -> str | None:
    m = re.search(header_re, text, re.M)
    if not m:
        return None
    start = m.start()
    rest = text[m.end():]
    in_fence = False
    offset = 0
    for line in rest.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and re.match(r"\#{2,3} ", line):
            return text[start : m.end() + offset]
        offset += len(line)
    return text[start:]


def check() -> list[str]:
    errors: list[str] = []

    dr = _read("academic-paper-reviewer/agents/domain_reviewer_agent.md")
    step5 = _block(dr, r"^### Step 5: Field-Norm Severity Discipline \(#215\)")
    if step5 is None:
        errors.append("domain_reviewer_agent.md: missing '### Step 5: Field-Norm Severity Discipline (#215)' block")
    else:
        for clause in ("MUST NOT", "[FIELD-NORM UNVERIFIED]", "MUST** ground the norm in an external"):
            if clause not in step5:
                errors.append(f"domain_reviewer_agent.md Step 5: missing required clause {clause!r}")
        if "not limited to a literature citation" not in step5:
            errors.append(
                "domain_reviewer_agent.md Step 5: missing the broadened-evidence rule "
                "('not limited to a literature citation')"
            )

    da = _read("academic-paper-reviewer/agents/devils_advocate_reviewer_agent.md")
    dim9 = _block(da, r"^### 9\. Field-Norm Severity Calibration \(#215\)")
    if dim9 is None:
        errors.append("devils_advocate_reviewer_agent.md: missing '### 9. Field-Norm Severity Calibration (#215)' dimension")
    output_fmt = _block(da, r"^## Output Format")
    if output_fmt is None:
        errors.append("devils_advocate_reviewer_agent.md: missing '## Output Format' block")
    else:
        for severity in ("CRITICAL", "MAJOR"):
            sub = re.search(rf"^#### {severity}\n(.*?)(?=^#### |\Z)", output_fmt, re.M | re.S)
            if sub is None:
                errors.append(f"devils_advocate_reviewer_agent.md Output Format: missing '#### {severity}' table")
                continue
            for column in ("Field-Norm Boundary", "Evidence-Crossing Rationale"):
                if column not in sub.group(1):
                    errors.append(
                        f"devils_advocate_reviewer_agent.md Output Format {severity} table: "
                        f"missing required column {column!r}"
                    )
    crit_block = _block(da, r"^### What Constitutes a CRITICAL Finding")
    if crit_block is None:
        errors.append("devils_advocate_reviewer_agent.md: missing '### What Constitutes a CRITICAL Finding' block")
    else:
        for field in ("field_norm_boundary", "evidence_crossing_rationale"):
            if field not in crit_block:
                errors.append(
                    f"devils_advocate_reviewer_agent.md CRITICAL-finding block: missing field "
                    f"definition {field!r}"
                )
        if "[FIELD-NORM UNVERIFIED]" not in crit_block:
            errors.append(
                "devils_advocate_reviewer_agent.md CRITICAL-finding block: missing "
                "'[FIELD-NORM UNVERIFIED]' down-rate label"
            )

    cal = _read("academic-paper-reviewer/references/calibration_mode_protocol.md")
    phase35 = _block(cal, r"^### Phase 3\.5: Severity-miscalibration measurement \(#215\)")
    if phase35 is None:
        errors.append("calibration_mode_protocol.md: missing '### Phase 3.5: Severity-miscalibration measurement (#215)' block")
    else:
        for level in ("low", "med", "high"):
            if f"**`{level}`**" not in phase35:
                errors.append(
                    f"calibration_mode_protocol.md Phase 3.5: missing the {level!r} risk-level definition"
                )
        if "MUST NOT" not in phase35 or "evals/gold/field_norm_severity" not in phase35:
            errors.append(
                "calibration_mode_protocol.md Phase 3.5: missing the anti-circularity grounding "
                "discipline (MUST NOT guess norm-correctness; anchor to evals/gold/field_norm_severity)"
            )

    return errors


def main() -> int:
    errors = check()
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print("215_field_norm: all three reviewer surfaces carry their scoped #215 blocks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
