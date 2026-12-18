#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DA_AGENT = "academic-paper-reviewer/agents/devils_advocate_reviewer_agent.md"
SYNTH_AGENT = "academic-paper-reviewer/agents/editorial_synthesizer_agent.md"

BEGIN_MARKER = "SURFACE-FORM-PARITY-BLOCK:BEGIN"
END_MARKER = "SURFACE-FORM-PARITY-BLOCK:END"

SURFACES = {
    DA_AGENT: {
        "section_header_re": r"^## Surface-Form Parity Self-Check \(#216\)",
        "section_label": "## Surface-Form Parity Self-Check (#216)",
        "clauses": {
            "extract-substance": "Extract the checkable substance first",
            "judge-vs-paper-not-polish": "Judge the claim against the paper, not against the polish",
            "no-down-rate-informal": "Do not down-rate informal or vague wording",
            "unless-truth-conditions": "unless* the ambiguity actually changes the truth conditions or makes the claim unevaluable",
            "no-credit-specificity": "Do not credit technical specificity",
            "still-requires-checking": "still requires checking against the paper before you accept it",
            "opposite-style-counterfactual": "Run the opposite-style counterfactual",
            "would-my-verdict-change": "would my verdict change if this same substantive claim were rewritten in the opposite style",
            "revise-or-mark-ambiguous": "revise the verdict, or mark the claim ambiguous",
            "authorship-not-input": "Authorship (human vs AI origin of a concern) is deliberately **not** a judgment input",
        },
    },
    SYNTH_AGENT: {
        "section_header_re": r"^### Step 1c — Surface-Form Parity Check \(#216\)",
        "section_label": "### Step 1c — Surface-Form Parity Check (#216)",
        "clauses": {
            "judge-substance-not-polish": "Judge the sub-claim's substance against the paper, not against its polish",
            "no-down-rate-informal": "Do not down-rate informal or vague wording",
            "unless-unevaluable": "unless* the ambiguity actually makes the sub-claim unevaluable",
            "no-credit-specificity": "Do not credit technical specificity",
            "needs-paper-evidence": "A precise-sounding sub-claim still needs paper evidence",
            "opposite-style-counterfactual": "Run the opposite-style counterfactual",
            "would-assessment-change": "would this sub-claim's evidentiary assessment change if the same substance were rewritten in the opposite style",
            "reassess-or-unevaluable": "reassess on substance, or mark the sub-claim unevaluable",
            "authorship-not-input": "Authorship (whether a sub-claim originated from a human or an AI reviewer) is **not** a decision input",
        },
    },
}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _section(text: str, header_re: str) -> str | None:
    header_pat = re.compile(header_re, re.M)
    in_fence = False
    pos = 0
    start = None
    header_end = None
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and header_pat.match(line):
            start = pos
            header_end = pos + len(line)
            break
        pos += len(line)
    if start is None or header_end is None:
        return None
    header_line = text[start:].splitlines()[0]
    depth = len(header_line) - len(header_line.lstrip("#"))
    if depth < 1:
        depth = 2
    stop_re = re.compile(r"^\#{1," + str(depth) + r"} ")
    rest = text[header_end:]
    in_fence = False
    offset = 0
    for line in rest.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and stop_re.match(line):
            return text[start : header_end + offset]
        offset += len(line)
    return text[start:]


def _marker_block(text: str) -> str | None:
    in_fence = False
    begin_pos = end_pos = None
    pos = 0
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        else:
            if BEGIN_MARKER in line and not in_fence and begin_pos is None:
                begin_pos = pos + len(line)
            elif END_MARKER in line and not in_fence and end_pos is None and begin_pos is not None:
                end_pos = pos
        pos += len(line)
    if begin_pos is None or end_pos is None or end_pos <= begin_pos:
        return None
    return text[begin_pos:end_pos]


def _strip_fenced(text: str) -> str:
    out = []
    in_fence = False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(line)
    return "".join(out)


def _check_surface(rel: str, spec: dict) -> list[str]:
    errors: list[str] = []
    text = _read(rel)
    label = spec["section_label"]

    section = _section(text, spec["section_header_re"])
    if section is None:
        errors.append(f"{rel}: missing '{label}' section")
        return errors

    if "§F.3.6" not in section:
        errors.append(f"{rel} #216 section: missing the §F.3.6 paper attribution")
    if "specificity correlates with correctness" not in section:
        errors.append(
            f"{rel} #216 section: missing the named root-cause prior "
            f"('specificity correlates with correctness')"
        )

    block = _marker_block(section)
    if block is None:
        errors.append(
            f"{rel}: missing a live '{BEGIN_MARKER}'..'{END_MARKER}' marker block "
            f"INSIDE the '{label}' section (markers absent, out of section, out of order, "
            f"or buried inside a code fence)"
        )
        return errors

    live_block = _strip_fenced(block)
    for name, needle in spec["clauses"].items():
        if needle not in live_block:
            errors.append(f"{rel} #216 parity block: missing load-bearing clause [{name}]")

    if "Epistemic status" not in section:
        errors.append(f"{rel} #216 section: missing the epistemic-status disclaimer")
    if "not a calibration target" not in section:
        errors.append(
            f"{rel} #216 section: missing the 'directional counts are not a calibration target' "
            f"disclaimer (prevents the §F.3.6 29/10 numbers reading as a threshold)"
        )

    return errors


def check() -> list[str]:
    errors: list[str] = []
    for rel, spec in SURFACES.items():
        errors.extend(_check_surface(rel, spec))
    da_section = _section(_read(DA_AGENT), SURFACES[DA_AGENT]["section_header_re"])
    if da_section is not None and "verdict-assignment time" not in da_section and "verdict time" not in da_section:
        errors.append(
            f"{DA_AGENT} #216 section: missing the 'verdict' time-of-application framing "
            f"(the parity gate runs at verdict time, distinct from #215's severity gate)"
        )
    return errors


def main() -> int:
    errors = check()
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print("216_surface_form: DA + editorial synthesizer carry the scoped Surface-Form Parity block")
    return 0


if __name__ == "__main__":
    sys.exit(main())
