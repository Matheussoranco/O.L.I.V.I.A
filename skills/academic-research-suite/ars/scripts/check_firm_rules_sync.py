#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

FIRM_RULES_REL = "shared/references/firm_rules.md"

CLAIM_MANIFEST_PROMPTS = [
    "deep-research/agents/synthesis_agent.md",
    "deep-research/agents/report_compiler_agent.md",
    "academic-paper/agents/draft_writer_agent.md",
]

CLAIM_MANIFEST_SCHEMA = "shared/contracts/passport/claim_intent_manifest.schema.json"

CIM_SECTION_HEADER = "## Claim Intent Manifest Emission"

CONTAMINATION_CONTEXT_FILES = [
    "academic-paper/agents/formatter_agent.md",
    "deep-research/references/crossref_api_protocol.md",
    "deep-research/references/openalex_api_protocol.md",
    "academic-pipeline/agents/pipeline_orchestrator_agent.md",
    "deep-research/agents/bibliography_agent.md",
]

CONTAMINATION_IDS = ("R-L3-2-A", "R-L3-2-B", "R-L3-2-C", "R-L3-2-D", "R-L3-2-E")
CIM_IDS = ("R-CIM-A", "R-CIM-B", "R-CIM-C")

CANONICAL_BLOCK_RE = re.compile(
    r"<!--\s*canonical:(?P<id>[A-Za-z0-9-]+)\s*-->\n(?P<body>.*?)\n<!--\s*/canonical:(?P=id)\s*-->",
    re.DOTALL,
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_canonical_blocks(firm_rules_text: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    for m in CANONICAL_BLOCK_RE.finditer(firm_rules_text):
        blocks[m.group("id")] = _norm(m.group("body"))
    return blocks


AGENT_WILDCARD = r"[A-Za-z]+(?:[- ][A-Za-z]+)?"


def _canonical_to_regex(canonical_clause: str) -> re.Pattern[str]:
    parts = canonical_clause.split("<AGENT>")
    pattern = AGENT_WILDCARD.join(re.escape(p) for p in parts)
    return re.compile(pattern)


def check_claim_manifest_sync(
    cim_patterns: dict[str, re.Pattern[str]],
    prompt_texts: dict[str, str],
    violations: list[str],
) -> None:
    for rel in CLAIM_MANIFEST_PROMPTS:
        text = prompt_texts.get(rel)
        if text is None:
            violations.append(f"missing claim-manifest prompt: {rel}")
            continue
        normed = _norm(text)
        for rid in CIM_IDS:
            pat = cim_patterns.get(rid)
            if pat is None:
                violations.append(f"firm_rules.md missing canonical block: {rid}")
                continue
            if not pat.search(normed):
                violations.append(
                    f"{rel}: {rid} mirror drifted from canonical "
                    f"(canonical operative clause not found, modulo the <AGENT> noun)"
                )


def check_collision_guard(
    root: Path,
    prompt_texts: dict[str, str],
    contamination_texts: dict[str, str],
    violations: list[str],
) -> None:
    for rel in CLAIM_MANIFEST_PROMPTS:
        text = prompt_texts.get(rel)
        if text is None:
            continue
        section = _extract_section(text, CIM_SECTION_HEADER)
        if section is None:
            violations.append(
                f"{rel}: Claim Intent Manifest section header not found "
                f"({CIM_SECTION_HEADER!r}); collision guard cannot run"
            )
            continue
        for bad in CONTAMINATION_IDS:
            if bad in section:
                violations.append(
                    f"{rel}: contamination ID {bad} reappeared inside the "
                    f"Claim Intent Manifest section (collision regression)"
                )

    schema_path = root / CLAIM_MANIFEST_SCHEMA
    if not schema_path.exists():
        violations.append(f"missing collision-guard file: {CLAIM_MANIFEST_SCHEMA}")
    else:
        schema_text = schema_path.read_text(encoding="utf-8")
        for bad in CONTAMINATION_IDS:
            if bad in schema_text:
                violations.append(
                    f"{CLAIM_MANIFEST_SCHEMA}: contamination ID {bad} present "
                    f"(should be R-CIM-* after v3.10 PR-A)"
                )

    for rel in CONTAMINATION_CONTEXT_FILES:
        text = contamination_texts.get(rel)
        if text is None:
            violations.append(f"missing collision-guard file: {rel}")
            continue
        for bad in CIM_IDS:
            if bad in text:
                violations.append(
                    f"{rel}: claim-manifest ID {bad} leaked into a contamination "
                    f"context (collision regression)"
                )


CONTRADICTION_PHRASES = (
    "advisory only",
    "only advisory",
    "purely advisory",
    "never block",
    "never blocks",
    "cannot block",
    "must not block",
    "non-blocking",
    "does not block",
    "retains discretion",
)

_SENTENCE_SPLIT_RE = re.compile(r"(?:[.!?](?=\s|$))|\n")


def check_contradiction_guard(
    contamination_texts: dict[str, str], violations: list[str]
) -> None:
    for rel in CONTAMINATION_CONTEXT_FILES:
        text = contamination_texts.get(rel)
        if text is None:
            continue
        for raw_sentence in _SENTENCE_SPLIT_RE.split(text):
            if "R-L3-2-A" not in raw_sentence:
                continue
            lowered = raw_sentence.lower()
            for phrase in CONTRADICTION_PHRASES:
                if phrase in lowered:
                    violations.append(
                        f"{rel}: the R-L3-2-A reference contains the contradiction "
                        f"phrase {phrase!r} — after the v3.10 reword a strict "
                        f"terminal policy CAN block, so an unqualified "
                        f"non-blocking claim about the contamination signal is "
                        f"stale. Qualify it (e.g. 'advisory by default; strict "
                        f"can promote to a terminal block')."
                    )


_HEADER_LINE_RE = re.compile(r"#{1,2} ")
_FENCE_RE = re.compile(r"\s*(```|~~~)")


def _extract_section(text: str, header: str) -> str | None:
    lines = text.splitlines(keepends=True)
    start = None
    for i, line in enumerate(lines):
        stripped = line.rstrip("\n")
        if stripped == header or (
            stripped.startswith(header) and stripped[len(header):len(header) + 1] == " "
        ):
            start = i + 1
            break
    if start is None:
        return None

    body: list[str] = []
    in_fence = False
    for line in lines[start:]:
        fence = _FENCE_RE.match(line)
        if fence:
            in_fence = not in_fence
            body.append(line)
            continue
        if not in_fence and _HEADER_LINE_RE.match(line):
            break
        body.append(line)
    return "".join(body)


def main() -> int:
    parser = argparse.ArgumentParser(description="firm-rules sync + collision lint")
    parser.add_argument("--root", default=str(REPO_ROOT), help="repo root (for fixtures)")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    firm_rules_path = root / FIRM_RULES_REL
    if not firm_rules_path.exists():
        print(f"ERROR: firm_rules.md not found: {firm_rules_path}", file=sys.stderr)
        return 2

    canon = parse_canonical_blocks(firm_rules_path.read_text(encoding="utf-8"))
    if not canon:
        print("ERROR: no canonical blocks parsed from firm_rules.md", file=sys.stderr)
        return 2

    cim_patterns = {rid: _canonical_to_regex(canon[rid]) for rid in CIM_IDS if rid in canon}
    prompt_texts: dict[str, str] = {}
    for rel in CLAIM_MANIFEST_PROMPTS:
        path = root / rel
        if path.exists():
            prompt_texts[rel] = path.read_text(encoding="utf-8")

    contamination_texts: dict[str, str] = {}
    for rel in CONTAMINATION_CONTEXT_FILES:
        path = root / rel
        if path.exists():
            contamination_texts[rel] = path.read_text(encoding="utf-8")

    violations: list[str] = []
    check_claim_manifest_sync(cim_patterns, prompt_texts, violations)
    check_collision_guard(root, prompt_texts, contamination_texts, violations)
    check_contradiction_guard(contamination_texts, violations)

    if violations:
        print("firm-rules sync/collision lint FAILED:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1

    print("firm-rules sync/collision lint PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
