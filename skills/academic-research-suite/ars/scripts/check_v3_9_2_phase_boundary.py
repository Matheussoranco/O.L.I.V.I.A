#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

BUCKET_A_AGENTS = [
    "deep-research/agents/research_question_agent.md",
    "deep-research/agents/research_architect_agent.md",
    "deep-research/agents/bibliography_agent.md",
    "deep-research/agents/source_verification_agent.md",
    "deep-research/agents/synthesis_agent.md",
    "deep-research/agents/timeline_extraction_agent.md",
    "deep-research/agents/editor_in_chief_agent.md",
    "deep-research/agents/ethics_review_agent.md",
    "deep-research/agents/risk_of_bias_agent.md",
    "deep-research/agents/meta_analysis_agent.md",
    "academic-paper/agents/literature_strategist_agent.md",
    "academic-paper/agents/structure_architect_agent.md",
    "academic-paper/agents/draft_writer_agent.md",
    "academic-paper/agents/citation_compliance_agent.md",
    "academic-paper/agents/abstract_bilingual_agent.md",
    "academic-paper/agents/peer_reviewer_agent.md",
    "academic-paper/agents/formatter_agent.md",
    "academic-paper-reviewer/agents/eic_agent.md",
    "academic-paper-reviewer/agents/methodology_reviewer_agent.md",
    "academic-paper-reviewer/agents/domain_reviewer_agent.md",
    "academic-paper-reviewer/agents/perspective_reviewer_agent.md",
    "academic-paper-reviewer/agents/devils_advocate_reviewer_agent.md",
    "academic-paper-reviewer/agents/editorial_synthesizer_agent.md",
]

BUCKET_BCD_AGENTS = [
    "deep-research/agents/devils_advocate_agent.md",
    "deep-research/agents/report_compiler_agent.md",
    "academic-paper/agents/argument_builder_agent.md",
    "academic-paper/agents/visualization_agent.md",
    "deep-research/agents/socratic_mentor_agent.md",
    "academic-paper/agents/socratic_mentor_agent.md",
    "deep-research/agents/monitoring_agent.md",
    "academic-paper/agents/revision_coach_agent.md",
    "academic-pipeline/agents/integrity_verification_agent.md",
    "academic-pipeline/agents/collaboration_depth_agent.md",
    "academic-pipeline/agents/claim_ref_alignment_audit_agent.md",
    "shared/agents/compliance_agent.md",
    "academic-paper/agents/intake_agent.md",
    "academic-pipeline/agents/pipeline_orchestrator_agent.md",
    "academic-pipeline/agents/state_tracker_agent.md",
    "academic-paper-reviewer/agents/field_analyst_agent.md",
]

PHASE_BOUNDARY_RE = re.compile(r"## Phase Boundary \(v3\.9\.(2|4)\)")
ENFORCEMENT_RE = re.compile(r"Enforcement \(v3\.9\.(?:2|4)\)")

CANONICAL_ENFORCEMENT = {
    "2": (
        "**Enforcement (v3.9.2):** prompt-level fence + advisory verifier "
        "(`scripts/check_pipeline_integrity.py`). Since the #134 rescope (PR #294), "
        "a deterministic PreToolUse write-scope guard enforces the WRITE clause "
        "where a hook runs; where none runs, this fence is the enforcement layer."
    ),
    "4": (
        "**Enforcement (v3.9.4):** prompt-level fence + advisory verifier "
        "(`scripts/check_pipeline_integrity.py` v3.9.4 extension). Since the #134 rescope (PR #294), "
        "a deterministic PreToolUse write-scope guard enforces the WRITE clause "
        "where a hook runs; where none runs, this fence is the enforcement layer."
    ),
}

H2_RE = re.compile(r"^## ", re.MULTILINE)

REQUIRED_PHRASES = [
    "MUST NOT",
    "MAY READ",
]


def extract_block(text: str) -> str | None:
    m = PHASE_BOUNDARY_RE.search(text)
    if m is None:
        return None
    start = m.start()
    after_block_start = m.end()
    next_h2 = H2_RE.search(text, after_block_start)
    end = next_h2.start() if next_h2 else len(text)
    return text[start:end]


def check_bucket_a(path: Path) -> list[str]:
    errors: list[str] = []
    if not path.is_file():
        errors.append(f"{path.relative_to(REPO_ROOT)}: file not found")
        return errors

    text = path.read_text(encoding="utf-8")
    block = extract_block(text)
    if block is None:
        errors.append(
            f"{path.relative_to(REPO_ROOT)}: missing '## Phase Boundary (v3.9.2|v3.9.4)' "
            f"block (Bucket A agents MUST carry this block per "
            f"docs/design/2026-05-18-ars-v3.9.2-agent-phase-classification.md)"
        )
        return errors

    for phrase in REQUIRED_PHRASES:
        if phrase not in block:
            errors.append(
                f"{path.relative_to(REPO_ROOT)}: Phase Boundary block missing "
                f"required phrase: {phrase!r} (falsifiability discipline: phrase "
                f"must appear inside the H2 block, not elsewhere in the file)"
            )
    if not ENFORCEMENT_RE.search(block):
        errors.append(
            f"{path.relative_to(REPO_ROOT)}: Phase Boundary block missing "
            f"required phrase: 'Enforcement (v3.9.2|v3.9.4)' (falsifiability "
            f"discipline: phrase must appear inside the H2 block)"
        )
    version = PHASE_BOUNDARY_RE.search(block).group(1)
    canonical = CANONICAL_ENFORCEMENT[version]
    if canonical not in block:
        errors.append(
            f"{path.relative_to(REPO_ROOT)}: enforcement paragraph has drifted "
            f"from the canonical sentence (#491 defrift lock, v3.9.{version} "
            f"variant). It must contain CANONICAL_ENFORCEMENT from "
            f"{Path(__file__).name} verbatim (per-file tail after the sentence "
            f"stays free). If the enforcement reality legitimately changed, "
            f"update the constant and sweep all {len(BUCKET_A_AGENTS)} Bucket A "
            f"files in the same PR; the `agents/` mirrors follow via "
            f"check_agents_mirror_sync.py."
        )
    return errors


def check_bucket_bcd(path: Path) -> list[str]:
    errors: list[str] = []
    if not path.is_file():
        errors.append(f"{path.relative_to(REPO_ROOT)}: file not found")
        return errors

    text = path.read_text(encoding="utf-8")
    if PHASE_BOUNDARY_RE.search(text):
        errors.append(
            f"{path.relative_to(REPO_ROOT)}: unexpected '## Phase Boundary "
            f"(v3.9.2|v3.9.4)' block on Bucket B/C/D agent. These agents are "
            f"multi-phase (B), phase-orthogonal (C), or cross-phase meta (D) by "
            f"design — adding a single-phase fence would either falsely block "
            f"legitimate cross-phase work or defeat orchestration. See "
            f"docs/design/2026-05-18-ars-v3.9.2-agent-phase-classification.md."
        )
    return errors


def main() -> int:
    errors: list[str] = []

    for rel_path in BUCKET_A_AGENTS:
        errors.extend(check_bucket_a(REPO_ROOT / rel_path))

    for rel_path in BUCKET_BCD_AGENTS:
        errors.extend(check_bucket_bcd(REPO_ROOT / rel_path))

    if len(BUCKET_A_AGENTS) != 23:
        errors.append(
            f"BUCKET_A_AGENTS has {len(BUCKET_A_AGENTS)} entries but "
            f"classification doc requires 23 (v3.9.4 added timeline_extraction_agent)"
        )
    if len(BUCKET_BCD_AGENTS) != 16:
        errors.append(
            f"BUCKET_BCD_AGENTS has {len(BUCKET_BCD_AGENTS)} entries but "
            f"classification doc requires 16"
        )

    if errors:
        print("v3.9.2 Phase Boundary lint FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"v3.9.2/v3.9.4 Phase Boundary lint PASSED: "
          f"{len(BUCKET_A_AGENTS)} Bucket A agents have block, "
          f"{len(BUCKET_BCD_AGENTS)} Bucket B/C/D agents excluded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
