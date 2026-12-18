#!/usr/bin/env python3

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = (
    REPO_ROOT / "academic-pipeline" / "agents" / "pipeline_orchestrator_agent.md"
)

FINALIZER_HEADING = "## Cite-Time Provenance Finalizer (v3.7.1)"


def _extract_finalizer_block(text: str) -> str | None:
    anchor = re.compile(
        r"(?m)^[ \t]*##[ \t]+Cite-Time Provenance Finalizer \(v3\.7\.1\)[ \t]*$"
    )
    m = anchor.search(text)
    if m is None:
        return None
    start = m.start()
    next_h = re.compile(r"(?m)^[ \t]*#{1,3}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    next_match = next_h.search(text, pos=search_start)
    end = next_match.start() if next_match else len(text)
    return text[start:end]


_REQUIRED_CLAUSES: list[tuple[str, str, str]] = [
    (
        "matrix row 1 (HIGH WARN)",
        "UNVERIFIED CITATION — NO ORIGINAL",
        "Row 1 maps source_acquired=false → "
        "[UNVERIFIED CITATION — NO ORIGINAL]<!--ref:slug--> "
        "(spec §3.3 line 176)",
    ),
    (
        "matrix row 2 (MED WARN)",
        "UNVERIFIED CITATION — AI HAS NOT CROSS-CHECKED",
        "Row 2 maps (acquired=true, verified=false, human=false) → "
        "[UNVERIFIED CITATION — AI HAS NOT CROSS-CHECKED]<!--ref:slug--> "
        "(spec §3.3 line 177)",
    ),
    (
        "matrix row 3 (LOW WARN) — resolved marker form",
        "<!--ref:slug LOW-WARN-->",
        "Row 3 maps (acquired=true, verified=true, human=false) → "
        "<!--ref:slug LOW-WARN--> (spec §3.3 line 178)",
    ),
    (
        "matrix row 3 (LOW WARN) — checklist append clause",
        "per-section pre-finalization checklist",
        "Row 3 must also append the slug to a per-section "
        "pre-finalization checklist artifact (spec §3.3 line 178)",
    ),
    (
        "matrix row 4 (OK) — resolved marker form",
        "<!--ref:slug ok-->",
        "Row 4 maps all-true triple → <!--ref:slug ok--> "
        "(spec §3.3 line 179)",
    ),
    (
        "matrix row 4 (OK) — canonical row clause",
        "**OK**: replace with",
        "Row 4's canonical row clause is `**OK**: replace with "
        "<!--ref:slug ok-->` (spec §3.3 line 179)",
    ),
    (
        "peer-file join reference",
        "human_read_log.yaml",
        "Finalizer joins on `<passport-stem>_human_read_log.yaml` per "
        "spec §3.3 line 172 + §3.6 round-5 R5-003 amend",
    ),
    (
        "idempotency clause",
        "idempotent",
        "Each finalizer pass must be idempotent on its own resolved "
        "markers; re-running on `<!--ref:slug ok-->` is a no-op "
        "(spec §3.3 line 181)",
    ),
    (
        "revision-loop preservation clause",
        "do not invalidate",
        "On revision loops the finalizer re-resolves any newly-emitted "
        "bare `<!--ref:slug-->` comments; resolved markers do not "
        "invalidate (spec §3.3 line 181 + Step 3b acceptance line 457)",
    ),
    (
        "rescind affordance clause",
        "/ars-unmark-read",
        "Spec §3.6 line 302 defines /ars-unmark-read as the rescind "
        "affordance; the canonical block must mention it so demotion "
        "semantics survive prose edits (R2 P1 closure)",
    ),
    (
        "bidirectional matrix re-evaluation clause",
        "demot",
        "R2 P1 closure: the canonical block must explicitly describe "
        "demotion (e.g. `ok` → `LOW-WARN` after /ars-unmark-read) so "
        "the bidirectional contract survives prose edits",
    ),
]


def check_finalizer_subsection(verbose: bool = True) -> int:
    if not ORCHESTRATOR.exists():
        print(
            "[ARS-V3.7.1 STEP-3B LINT ERROR: orchestrator agent file missing "
            f"at {ORCHESTRATOR.relative_to(REPO_ROOT)}]"
        )
        return 1
    text = ORCHESTRATOR.read_text(encoding="utf-8")
    block = _extract_finalizer_block(text)
    if block is None:
        print(
            "[ARS-V3.7.1 STEP-3B LINT ERROR: "
            "academic-pipeline/agents/pipeline_orchestrator_agent.md is "
            f"missing the canonical H2 heading '{FINALIZER_HEADING}'. "
            "Step 3b spec line 449 requires this subsection.]"
        )
        return 1

    failures: list[str] = []
    for label, marker, diagnostic in _REQUIRED_CLAUSES:
        if marker not in block:
            failures.append(
                f"  [{label}] missing canonical phrase {marker!r}. "
                f"{diagnostic}"
            )

    if failures:
        print(
            "[ARS-V3.7.1 STEP-3B LINT ERROR: Cite-Time Provenance Finalizer "
            "subsection missing required clauses]"
        )
        for line in failures:
            print(line)
        return 1

    if verbose:
        rel = ORCHESTRATOR.relative_to(REPO_ROOT)
        print(f"  [{rel}] Step 3b finalizer subsection PASS "
              f"({len(_REQUIRED_CLAUSES)} canonical clauses present)")
        print("[v3.7.1 Step 3b finalizer] PASSED")
    return 0


def main() -> int:
    return check_finalizer_subsection()


if __name__ == "__main__":
    sys.exit(main())
