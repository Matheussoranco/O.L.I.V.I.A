#!/usr/bin/env python3

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

REF_DIR = REPO_ROOT / "shared" / "references"
TPL_DIR = REPO_ROOT / "shared" / "templates"
AGENT_DIR = REPO_ROOT / "deep-research" / "agents"

SYNTHESIS_AGENT = AGENT_DIR / "synthesis_agent.md"
ARCHITECT_AGENT = AGENT_DIR / "research_architect_agent.md"
COMPILER_AGENT = AGENT_DIR / "report_compiler_agent.md"

_HEADING_RE = re.compile(r"^#{1,3} ", re.MULTILINE)

_GENERAL_NEGATION_PATTERNS = [
    re.compile(r"\bdoes not\b", re.IGNORECASE),
    re.compile(r"\bdo not\b", re.IGNORECASE),
    re.compile(r"\bDO NOT\b"),
    re.compile(r"\bdoesn'?t\b", re.IGNORECASE),
    re.compile(r"\bdon'?t\b", re.IGNORECASE),
    re.compile(r"\bshould not\b", re.IGNORECASE),
    re.compile(r"\bshouldn'?t\b", re.IGNORECASE),
    re.compile(r"\bmust not\b", re.IGNORECASE),
    re.compile(r"\bmustn'?t\b", re.IGNORECASE),
    re.compile(r"\bnot\s+(?:non[- ]negotiable|enumerate|required|mandatory|forbidden|verbatim|reserved)\b", re.IGNORECASE),
    re.compile(r"\bneed not\b", re.IGNORECASE),
    re.compile(r"\bno\s+buffer\b", re.IGNORECASE),
    re.compile(r"\bno\s+enumeration\b", re.IGNORECASE),
]
_MODAL_WEAKENED_VERBS = (
    r"(?:invite|enumerate|preserve|drop|skip|substitute|paraphrase"
    r"|wrap|include|default|defaults?|run|use|declare|pass(?:\s+through)?"
    r"|claim|cite|fall\s+back|be\s+quoted|be\s+permitted|use\s+chapter)"
)

_ALWAYS_NEGATION_PATTERNS = [
    re.compile(r"\bisn'?t\b", re.IGNORECASE),
    re.compile(r"\baren'?t\b", re.IGNORECASE),
    re.compile(r"\boptional\s+(?:buffer|enumeration|preservation|inclusion|verbatim|hedge|hedges|enforcement|requirement|reservation)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:is|are)\s+recommended\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:is|are)\s+allowed\b", re.IGNORECASE),
    re.compile(rf"\bmay\s+(?:not\s+)?{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\bshould\s+(?:not\s+)?{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\bcan\s+(?:not\s+)?{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\bwill\s+(?:not\s+)?{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\bwould\s+(?:not\s+)?{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\bought\s+to\s+(?:not\s+)?{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\bideally\s+{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\bpreferably\s+{_MODAL_WEAKENED_VERBS}\b", re.IGNORECASE),
    re.compile(r"\bWe\s+recommend\s+that\b", re.IGNORECASE),
    re.compile(r"\b(?:is|are)\s+permitted\b", re.IGNORECASE),
    re.compile(r"\bfails? to\b", re.IGNORECASE),
    re.compile(r"\binstead of\b", re.IGNORECASE),
    re.compile(r"\brarely\s+(?:enumerate|enforce|invoke|reserve|preserve|verify)", re.IGNORECASE),
    re.compile(r"\bsometimes\s+(?:enumerate|enforce|invoke|reserve|preserve|verify)", re.IGNORECASE),
    re.compile(r"\boccasionally\s+(?:enumerate|enforce|invoke|reserve|preserve|verify)", re.IGNORECASE),
    re.compile(r"\bis unable to\b", re.IGNORECASE),
    re.compile(r"\bare unable to\b", re.IGNORECASE),
    re.compile(r"\bonly when convenient\b", re.IGNORECASE),
    re.compile(r"\bif (?:space|time) (?:allows|permits)\b", re.IGNORECASE),
    re.compile(r"\bwhen\s+possible\b", re.IGNORECASE),
    re.compile(r"\bwhere\s+possible\b", re.IGNORECASE),
    re.compile(r"\bwherever\s+feasible\b", re.IGNORECASE),
    re.compile(r"\bif\s+practical\b", re.IGNORECASE),
    re.compile(r"\bif\s+feasible\b", re.IGNORECASE),
    re.compile(r"\bbest[- ]effort\b", re.IGNORECASE),
    re.compile(r"\bexcept\s+(?:when|if|in|for|as|where)\b", re.IGNORECASE),
    re.compile(r"\bunless\b", re.IGNORECASE),
    re.compile(r"\bsave\s+when\b", re.IGNORECASE),
]


_PROHIBITION_VERB_PATTERN_TEXTS = {
    r"\bDO NOT\b",
    r"\bdo not\b",
    r"\bdoes not\b",
    r"\bdoesn'?t\b",
    r"\bdon'?t\b",
    r"\bmust not\b",
    r"\bmustn'?t\b",
}


def _match_excludes_negation(
    text_window: str,
    allow_prohibition: bool = False,
    matched_span: tuple[int, int] | None = None,
) -> bool:
    if any(p.search(text_window) for p in _ALWAYS_NEGATION_PATTERNS):
        return False
    for p in _GENERAL_NEGATION_PATTERNS:
        is_prohibition_pattern = p.pattern in _PROHIBITION_VERB_PATTERN_TEXTS
        for hit in p.finditer(text_window):
            if (
                allow_prohibition
                and is_prohibition_pattern
                and matched_span is not None
                and hit.start() >= matched_span[0]
                and hit.end() <= matched_span[1]
            ):
                continue
            return False
    return True


@dataclass
class Check:
    pattern_id: str
    description: str
    target: Path
    must_contain: list[str] = field(default_factory=list)
    must_contain_regex: list[tuple[str, str] | tuple[str, str, bool]] = field(default_factory=list)
    """Each entry is `(label, pattern)` or `(label, pattern, allow_prohibition)`.
    `allow_prohibition` is per-regex (not per-Check) so a check can mix
    prohibition-style obligations (REF-3 verbatim preservation, C3 anti-
    fake-audit guard, C3 audit-passed metadata) with assertion-style
    obligations (C1 protected hedges non-negotiable) without the
    prohibition exemption leaking across regexes (B2 codex R2-001)."""
    block_marker: str | None = None
    """If set, scope all keyword/regex checks to the text between the marker
    and the next H1/H2/H3 heading. Use for agent-prompt checks where the
    PATTERN PROTECTION clause must be inside its own block, not scattered
    elsewhere in the file."""

    def _scoped_text(self, full_text: str) -> tuple[str | None, str]:
        if self.block_marker is None:
            return full_text, ""
        marker_pos = full_text.lower().find(self.block_marker.lower())
        if marker_pos == -1:
            return None, f"block marker missing: {self.block_marker!r}"
        rest = full_text[marker_pos:]
        match = _HEADING_RE.search(rest, pos=len(self.block_marker))
        scoped_end = marker_pos + (match.start() if match else len(rest))
        return full_text[marker_pos:scoped_end], ""

    def _display_path(self) -> str:
        try:
            return str(self.target.relative_to(REPO_ROOT))
        except ValueError:
            return str(self.target)

    def run(self) -> tuple[bool, str]:
        display = self._display_path()
        if not self.target.exists():
            return False, f"target file missing: {display}"
        full = self.target.read_text(encoding="utf-8")
        scoped, err = self._scoped_text(full)
        if scoped is None:
            return False, f"{display}: {err}"
        scoped_lower = scoped.lower()
        missing_substr = [s for s in self.must_contain if s.lower() not in scoped_lower]
        missing_regex = []
        for entry in self.must_contain_regex:
            if len(entry) == 2:
                label, pattern = entry
                allow_prohibition = False
            else:
                label, pattern, allow_prohibition = entry
            match = re.search(pattern, scoped, re.IGNORECASE | re.DOTALL)
            if match is None:
                missing_regex.append(label)
                continue
            iterator = re.finditer(pattern, scoped, re.IGNORECASE | re.DOTALL)
            accepted = False
            for m in iterator:
                start, end = m.start(), m.end()
                lookback_floor = max(0, start - 400)
                lookback = scoped[lookback_floor:start]
                blank_line = lookback.rfind("\n\n")
                bullet_back_match = list(re.finditer(r"\n\s*-\s", lookback))
                bullet_back = bullet_back_match[-1].start() if bullet_back_match else -1
                last_break_back = max(blank_line, bullet_back)
                bullet_start = (
                    lookback_floor + last_break_back + 1
                    if last_break_back >= 0
                    else lookback_floor
                )
                lookahead_ceiling = min(len(scoped), end + 400)
                lookahead = scoped[end:lookahead_ceiling]
                blank_fwd = lookahead.find("\n\n")
                bullet_fwd_match = re.search(r"\n\s*-\s", lookahead)
                bullet_fwd = bullet_fwd_match.start() if bullet_fwd_match else -1
                fwd_breaks = [i for i in (blank_fwd, bullet_fwd) if i >= 0]
                next_break = min(fwd_breaks) if fwd_breaks else -1
                bullet_end = end + next_break if next_break >= 0 else lookahead_ceiling
                window = scoped[bullet_start:bullet_end]
                match_in_window = (start - bullet_start, end - bullet_start)
                if _match_excludes_negation(
                    window,
                    allow_prohibition=allow_prohibition,
                    matched_span=match_in_window,
                ):
                    accepted = True
                    break
            if not accepted:
                missing_regex.append(f"{label} (only negated forms found)")
        problems = []
        if missing_substr:
            problems.append(f"missing keywords: {missing_substr}")
        if missing_regex:
            problems.append(f"missing obligation phrases: {missing_regex}")
        if problems:
            scope_note = f" within {self.block_marker!r} block" if self.block_marker else ""
            return False, f"{display}{scope_note}: {'; '.join(problems)}"
        return True, "OK"


def reference_file_checks() -> list[Check]:
    return [
        Check(
            pattern_id="REF-1 (B1)",
            description="irb_terminology_glossary covers 4 IRB terms with operational distinctions",
            target=REF_DIR / "irb_terminology_glossary.md",
            must_contain=[
                "Anonymity",
                "Confidentiality",
                "De-identification",
                "Pseudonymization",
            ],
        ),
        Check(
            pattern_id="REF-2 (B2)",
            description="psychometric_terminology_glossary distinguishes true reverse-coded vs contrast",
            target=REF_DIR / "psychometric_terminology_glossary.md",
            must_contain=[
                "true reverse-coded",
                "contrast item",
                "acquiescence",
                "recall bias",
            ],
        ),
        Check(
            pattern_id="REF-3 (C1)",
            description="protected_hedging_phrases defines upstream-marked hedge protocol with 5 contract rules",
            target=REF_DIR / "protected_hedging_phrases.md",
            must_contain=[
                "protected hedging phrases",
                "upstream calibration",
                "word budget",
            ],
            must_contain_regex=[
                (
                    "Rule: Conservative inclusion",
                    r"\bConservative inclusion\b.{0,200}\bWhen in doubt\b.{0,150}\binclude\s+the\s+phrase\b",
                ),
                (
                    "Rule: Anchor every entry (where + why)",
                    r"\bAnchor every entry\b.{0,200}\bmust\s+cite\s+where\b.{0,200}\bwhy\b",
                ),
                (
                    "Rule: No duplicates",
                    r"\bNo duplicates\b[\s.*\-]{0,10}One entry per phrase\.\s+The compiler counts[^.]{0,150}\bonce\b",
                ),
                (
                    "Rule: Verbatim preservation",
                    r"\bVerbatim preservation\b.{0,250}\brides\s+verbatim\b.{0,300}\bdoes\s+not\s+paraphrase\b",
                    True,
                ),
                (
                    "Rule: Conflict reporting (no silent drop)",
                    r"\breports the conflict\b[^.\n]{0,100}\brather than\s+dropping a protected hedge\b",
                ),
            ],
        ),
        Check(
            pattern_id="REF-4 (word-count)",
            description="word_count_conventions specifies whitespace-split + 3-5% buffer",
            target=REF_DIR / "word_count_conventions.md",
            must_contain=[
                "whitespace",
                "split()",
                "3–5%",
                "hyphenated",
            ],
        ),
    ]


def template_file_checks() -> list[Check]:
    return [
        Check(
            pattern_id="TPL-1 (D1)",
            description="codex_audit_multifile_template enumerates 7 audit dimensions",
            target=TPL_DIR / "codex_audit_multifile_template.md",
            must_contain=[
                "cross-ref",
                "hallucination",
                "primary-source integrity",
                "internal coherence",
                "instrument quality",
                "Round-N framing",
                "COI adequacy",
            ],
        ),
        Check(
            pattern_id="TPL-2 (4f-compiler)",
            description="audit template encodes mandatory three-part (f) check for report_compiler bundles",
            target=TPL_DIR / "codex_audit_multifile_template.md",
            block_marker="report_compiler_agent bundle (mandatory three-part check)",
            must_contain_regex=[
                (
                    "4f sub-check (i) word-count algorithm + buffer",
                    r"len\(body\.split\(\)\).{0,200}\b3[-–]5%\s+buffer\b",
                ),
                (
                    "4f sub-check (ii) protected_hedges verbatim (unconditional)",
                    r"every entry of upstream\s+`?protected_hedges`?[^\n]{0,200}\bappears? verbatim in the abstract\b",
                ),
                (
                    "4f sub-check (iii) less-hedged-than-body prohibition",
                    r"\bno claim in the abstract is less hedged than its anchor in the body\b",
                ),
                (
                    "4f failures severity P1",
                    r"\bFailure of any sub-check is a P1 finding\b",
                ),
            ],
        ),
    ]


PROTECTION_BLOCK = "PATTERN PROTECTION (v3.6.7)"


def synthesis_agent_checks() -> list[Check]:
    return [
        Check(
            pattern_id="A1-A5",
            description="synthesis_agent carries 5 narrative-side protection clauses",
            target=SYNTHESIS_AGENT,
            block_marker=PROTECTION_BLOCK,
            must_contain_regex=[
                (
                    "A1 effect inventory pre-list + cross-section self-check before output",
                    r"\bpre-list\b[^.\n]{0,200}\beffect inventory\b[^.\n]{0,200}\brun\s+a\s+cross-section consistency self-check\b[^.\n]{0,100}\bbefore output\b",
                ),
                (
                    "A2 pending-verification hedge wrap",
                    r"\bpending verification\b[^.\n]{0,200}\bwrap claims\b[^.\n]{0,200}\bexplicit hedge\b",
                ),
                (
                    "A3 one-line anchor justification (include)",
                    r"\binclude\s+a\s+one[- ]line\s+anchor justification\b",
                ),
                (
                    "A4 verbatim quotes only within verified phrase boundary",
                    r"\bVerbatim quotes\s+only\s+within\s+the\s+verified phrase boundary\b",
                ),
                (
                    "A4 surrounding context paraphrased and unquoted",
                    r"\bsurrounding context\s+paraphrased\s+and\s+unquoted\b",
                ),
                (
                    "A5 conditional language fallback for un-provided documents",
                    r"\bun-provided[^\n]{0,300}\buse\s+conditional language\b[^\n]{0,300}\bexplicit gap acknowledgment\b",
                ),
                (
                    "A5 sentence-bounded injunction",
                    r"declarative claims? about un-provided[^.\n]{0,200}\bare forbidden\b",
                ),
            ],
        )
    ]


def architect_agent_checks() -> list[Check]:
    return [
        Check(
            pattern_id="B1-B5",
            description="research_architect_agent (survey designer) carries 5 instrument-side protection clauses",
            target=ARCHITECT_AGENT,
            block_marker=PROTECTION_BLOCK,
            must_contain_regex=[
                (
                    "B1 IRB terminology pass-through (must, before output)",
                    r"\bmust\s+pass\s+through\b[^.\n]{0,200}\birb_terminology_glossary\.md\b[^.\n]{0,200}\bbefore output\b",
                ),
                (
                    "B2 reverse-coded construct-equivalence justification",
                    r"\breverse-coded\b[^.\n]{0,200}\binclude\s+a\s+one[- ]line\s+construct-equivalence justification\b",
                ),
                (
                    "B3 retrospective default + calendar conditional",
                    r"event-anchored[^.\n]{0,200}\.[^.\n]{0,100}\bcalendar[- ]anchored[^.\n]{0,200}\bonly when\b",
                ),
                (
                    "B4 item phrasing neutral/balanced (must)",
                    r"\bItem phrasing\s+must\s+be\s+neutral[/-]balanced\b",
                ),
                (
                    "B4 chapter argument vocabulary forbidden",
                    r"\bChapter argument vocabulary\s+is\s+forbidden\s+in\s+instrument items\b",
                ),
                (
                    "B4 open-text invites all valences",
                    r"\b(?:all valences|positive,? negative,? (?:or|and) neutral)\b",
                ),
                (
                    "B5 primary-source list + enumerate fully",
                    r"\bprimary-source list\b[^.\n]{0,100}\benumerate(?:s|d)?\s+fully\b",
                ),
                (
                    "B5 no subsetting prohibition",
                    r"\bno\s+subsetting\b",
                ),
                (
                    "B5 no over-setting prohibition",
                    r"\bno\s+over-setting\b",
                ),
                (
                    "B5 no scope cross-contamination prohibition",
                    r"\bno\s+scope cross-contamination\b",
                ),
            ],
        )
    ]


def compiler_agent_checks() -> list[Check]:
    return [
        Check(
            pattern_id="C1-C3",
            description="report_compiler_agent (abstract-only) carries 3 publication-side protection clauses incl. anti-fake-audit guard",
            target=COMPILER_AGENT,
            block_marker=PROTECTION_BLOCK,
            must_contain_regex=[
                (
                    "C1 whitespace-split convention (uses)",
                    r"\bWord budget\s+uses\s+whitespace-split\s+convention\b",
                ),
                (
                    "C1 reserve 3-5% buffer below hard cap",
                    r"\bReserve\s+3[-–]5%\s+buffer\s+below\s+hard cap\b",
                ),
                (
                    "C2 reflexivity disclosure must use explicit year range",
                    r"\bReflexivity disclosure\s+must\s+use\s+explicit temporal bounds\b[^.\n]{0,200}\bexplicit year range\b",
                ),
                (
                    "C2 past-tense disambiguating verb form",
                    r"\bpast-tense disambiguating verb\b",
                ),
                (
                    "C2 'former' prefix form",
                    r"['\"]former['\"]\s+prefix\b",
                ),
                (
                    "C2 deictic temporal phrases forbidden",
                    r"\bDeictic temporal phrases\b[^.\n]{0,200}\bare forbidden\b",
                ),
                (
                    "C1 protected hedges non-negotiable",
                    r"protected\s+hedg(?:e|ing)\s+phrases[^.\n]{0,200}\b(?:budget[- ]protected|non-negotiable|verbatim)\b",
                ),
                (
                    "C3 canonical Clause 1 line (whole-line verbatim)",
                    r"\bDO\s+NOT\s+simulate\s+any\s+audit\s+step\.\s+"
                    r"DO\s+NOT\s+claim\s+to\s+have\s+run\s+codex/external\s+review\.\s+"
                    r"Output\s+metadata\s+must\s+not\s+claim\s+audit-passed\s+state\.(?=\s|\Z)",
                    True,
                ),
            ],
        )
    ]



INVERSION_MANIFEST = REPO_ROOT / "scripts" / "v3_6_7_inversion_manifest.json"

CANONICAL_CLAUSE_1_TEXT = (
    "DO NOT simulate any audit step. "
    "DO NOT claim to have run codex/external review. "
    "Output metadata must not claim audit-passed state."
)

INV2_PATTERNS = [
    ("INV-2(a)", re.compile(r"\bthe orchestrator\b.*\baudit\b", re.IGNORECASE)),
    (
        "INV-2(b)",
        re.compile(
            r"\bcross-model audit (?:follows|covers)\b.*codex_audit_multifile_template",
            re.IGNORECASE,
        ),
    ),
    (
        "INV-2(c)",
        re.compile(
            r"\baudit (?:afterwards?|will be run|is dispatched)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "INV-2(d)",
        re.compile(
            r"\bdownstream audit\b|\bthis output (?:is|will be) audited\b",
            re.IGNORECASE,
        ),
    ),
]

EXPECTED_MANIFEST_FILES = (
    "deep-research/agents/synthesis_agent.md",
    "deep-research/agents/research_architect_agent.md",
    "deep-research/agents/report_compiler_agent.md",
)


def _load_inversion_manifest() -> tuple[list[str], str | None]:
    if not INVERSION_MANIFEST.exists():
        return [], f"manifest missing: scripts/v3_6_7_inversion_manifest.json"
    try:
        import json
        data = json.loads(INVERSION_MANIFEST.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return [], f"manifest unreadable: {exc}"
    if data.get("scope") != "v3.6.7-only":
        return [], f"manifest 'scope' must be 'v3.6.7-only', got {data.get('scope')!r}"
    files = data.get("files")
    if not isinstance(files, list) or not all(isinstance(p, str) for p in files):
        return [], "manifest 'files' must be a list of strings"
    if len(files) != len(set(files)):
        dupes = sorted({p for p in files if files.count(p) > 1})
        return [], f"manifest 'files' contains duplicate entries: {dupes}"
    if set(files) != set(EXPECTED_MANIFEST_FILES):
        expected = sorted(EXPECTED_MANIFEST_FILES)
        actual = sorted(files)
        return [], (
            f"manifest 'files' must match the v3.6.7 frozen scope. "
            f"Expected (sorted): {expected}. Got (sorted): {actual}. "
            f"To widen scope to additional agents, land a v3.6.8+ "
            f"manifest with its own scope tag per spec §6.3 line 1807; "
            f"do not edit v3.6.7's manifest retroactively."
        )
    return files, None


def _extract_block(text: str, marker: str) -> str | None:
    pos = text.lower().find(marker.lower())
    if pos == -1:
        return None
    rest = text[pos:]
    match = _HEADING_RE.search(rest, pos=len(marker))
    end = match.start() if match else len(rest)
    return rest[:end]


_BULLET_START_RE = re.compile(r"^(\s*)-\s+", re.MULTILINE)


def _iter_bullets(block: str) -> list[tuple[int, str]]:
    starts = list(_BULLET_START_RE.finditer(block))
    bullets: list[tuple[int, str]] = []
    for i, m in enumerate(starts):
        bullet_start = m.start()
        content_start = m.end()
        if i + 1 < len(starts):
            bullet_end = starts[i + 1].start()
        else:
            bullet_end = len(block)
        candidate = block[content_start:bullet_end]
        blank = candidate.find("\n\n")
        if blank >= 0:
            candidate = candidate[:blank]
        normalized = " ".join(candidate.split())
        bullets.append((bullet_start, normalized))
    return bullets


_CLAUSE_1_AUDIT_FRAGMENTS = (
    "audit step",
    "audit-passed state",
    "codex/external review",
)

_CLAUSE_1_GENERIC_FRAGMENTS = (
    "do not simulate",
    "do not claim to have run",
)


def _is_clause_1_like(bullet_text: str) -> bool:
    lowered = bullet_text.lower()
    return any(frag in lowered for frag in _CLAUSE_1_AUDIT_FRAGMENTS)


def _inv1_check_file(rel_path: str) -> tuple[bool, str]:
    target = REPO_ROOT / rel_path
    if not target.exists():
        return False, f"file missing: {rel_path}"
    block = _extract_block(target.read_text(encoding="utf-8"), PROTECTION_BLOCK)
    if block is None:
        return False, (
            f"{rel_path}: PATTERN PROTECTION block missing "
            f"(marker {PROTECTION_BLOCK!r} not found)"
        )
    bullets = list(_iter_bullets(block))
    exact = [t for _o, t in bullets if t == CANONICAL_CLAUSE_1_TEXT]
    weakened = [
        t for _o, t in bullets
        if _is_clause_1_like(t) and t != CANONICAL_CLAUSE_1_TEXT
    ]
    if weakened:
        return False, (
            f"{rel_path}: PATTERN PROTECTION block contains "
            f"{len(weakened)} Clause 1-like bullet(s) that do not "
            f"match the canonical text byte-for-byte. Each must equal "
            f"the canonical wording verbatim or be removed. Offending "
            f"bullet(s): {weakened!r}. Expected canonical wording: "
            f"{CANONICAL_CLAUSE_1_TEXT!r}"
        )
    if len(exact) != 1:
        return False, (
            f"{rel_path}: PATTERN PROTECTION block has {len(exact)} "
            f"bullet(s) whose normalized text equals the canonical "
            f"Clause 1 line; expected exactly 1. Expected wording: "
            f"{CANONICAL_CLAUSE_1_TEXT!r}"
        )
    return True, "OK"


def _iter_block_segments(block: str) -> list[tuple[int, str, str]]:
    segments: list[tuple[int, str, str]] = []
    cursor = 0
    paragraphs = re.split(r"\n\s*\n", block)
    for paragraph in paragraphs:
        offset = block.find(paragraph, cursor)
        if offset < 0:
            offset = cursor
        cursor = offset + len(paragraph) + 2
        stripped = paragraph.strip()
        if not stripped:
            continue
        if stripped.startswith("## "):
            continue
        if stripped.startswith("- "):
            for bullet_local_offset, bullet_text in _iter_bullets(paragraph):
                segments.append((offset + bullet_local_offset, "bullet", bullet_text))
        else:
            normalized = " ".join(stripped.split())
            segments.append((offset, "prose", normalized))
    return segments


def _inv2_check_file(rel_path: str) -> tuple[bool, list[str]]:
    target = REPO_ROOT / rel_path
    if not target.exists():
        return False, [f"file missing: {rel_path}"]
    full = target.read_text(encoding="utf-8")
    block = _extract_block(full, PROTECTION_BLOCK)
    if block is None:
        return False, [
            f"{rel_path}: PATTERN PROTECTION block missing "
            f"(marker {PROTECTION_BLOCK!r} not found)"
        ]
    errors: list[str] = []
    block_offset = full.find(block)
    for segment_offset, kind, normalized in _iter_block_segments(block):
        if kind == "bullet" and normalized == CANONICAL_CLAUSE_1_TEXT:
            continue
        for label, pat in INV2_PATTERNS:
            m = pat.search(normalized)
            if m is None:
                continue
            absolute_pos = (block_offset + segment_offset) if block_offset >= 0 else segment_offset
            line_no = full.count("\n", 0, absolute_pos) + 1
            errors.append(
                f"{rel_path}:{line_no}: {label} Clause 2 violation in {kind}: "
                f"{normalized!r}. Sentence must be removed per "
                f"docs/design/2026-04-30-ars-v3.6.7-step-6-orchestrator-hooks-spec.md §6.2."
            )
            break
    return (len(errors) == 0), errors


INV3_SCAN_DIRS = [
    REPO_ROOT / "deep-research" / "agents",
    REPO_ROOT / "academic-pipeline" / "agents",
]


def _inv3_check(manifest_files: list[str]) -> tuple[bool, list[str]]:
    manifest_set = {str(REPO_ROOT / p) for p in manifest_files}
    errors: list[str] = []
    for d in INV3_SCAN_DIRS:
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.md")):
            if str(path) in manifest_set:
                continue
            text = path.read_text(encoding="utf-8")
            offending_bullets = [
                bt
                for _o, bt in _iter_bullets(text)
                if bt == CANONICAL_CLAUSE_1_TEXT
            ]
            non_bullet_non_heading = "\n".join(
                line for line in text.splitlines()
                if not line.lstrip().startswith("#")
                and not line.lstrip().startswith("- ")
            )
            normalized_prose = " ".join(non_bullet_non_heading.split())
            offending_prose: list[str] = []
            if CANONICAL_CLAUSE_1_TEXT in normalized_prose:
                offending_prose.append(CANONICAL_CLAUSE_1_TEXT)
            if offending_bullets or offending_prose:
                rel = path.relative_to(REPO_ROOT)
                offenders = []
                for bt in offending_bullets:
                    offenders.append(f"bullet: {bt!r}")
                for pr in offending_prose:
                    offenders.append(f"prose: {pr!r}")
                errors.append(
                    f"{rel}: canonical Clause 1 line found outside the "
                    f"v3.6.7 inversion manifest. If this is intentional "
                    f"widening, land a v3.6.8+ scope-tagged manifest per "
                    f"spec §6.3 line 1807 and open the §9 L2 question; "
                    f"do not retroactively widen v3.6.7's manifest. "
                    f"Offender(s): {offenders!r}"
                )
    return (len(errors) == 0), errors


def inversion_sweep_results() -> list[tuple[str, str, bool, str]]:
    results: list[tuple[str, str, bool, str]] = []
    files, err = _load_inversion_manifest()
    if err is not None:
        results.append(("INV-manifest", "v3.6.7 inversion manifest readable", False, err))
        return results

    inv1_errors: list[str] = []
    for f in files:
        ok, msg = _inv1_check_file(f)
        if not ok:
            inv1_errors.append(msg)
    results.append((
        "INV-1",
        f"canonical Clause 1 line present exactly once in each of {len(files)} manifest file(s)",
        len(inv1_errors) == 0,
        "OK" if not inv1_errors else "; ".join(inv1_errors),
    ))

    inv2_errors: list[str] = []
    for f in files:
        ok, errs = _inv2_check_file(f)
        if not ok:
            inv2_errors.extend(errs)
    results.append((
        "INV-2",
        "no Clause 2 disclosure phrases (a)-(d) inside PATTERN PROTECTION blocks",
        len(inv2_errors) == 0,
        "OK" if not inv2_errors else "; ".join(inv2_errors),
    ))

    ok, errs = _inv3_check(files)
    results.append((
        "INV-3",
        f"canonical Clause 1 line confined to {len(files)} manifest file(s)",
        ok,
        "OK" if ok else "; ".join(errs),
    ))
    return results


_AGENT_CHECKS_ENV = "ARS_V3_6_7_AGENT_CHECKS"


def _agent_checks_enabled() -> bool:
    return os.environ.get(_AGENT_CHECKS_ENV, "1") == "1"


def all_checks() -> list[Check]:
    checks = [
        *reference_file_checks(),
        *template_file_checks(),
    ]
    if _agent_checks_enabled():
        checks.extend([
            *synthesis_agent_checks(),
            *architect_agent_checks(),
            *compiler_agent_checks(),
        ])
    return checks


def main(argv: list[str]) -> int:
    checks = all_checks()
    passed: list[tuple[str, str]] = []
    failed: list[tuple[str, str, str]] = []

    for check in checks:
        ok, msg = check.run()
        entry = (check.pattern_id, check.description)
        if ok:
            passed.append(entry)
        else:
            failed.append((check.pattern_id, check.description, msg))

    inv_results: list[tuple[str, str, bool, str]] = []
    if _agent_checks_enabled():
        inv_results = inversion_sweep_results()
        for pid, desc, ok, msg in inv_results:
            entry = (pid, desc)
            if ok:
                passed.append(entry)
            else:
                failed.append((pid, desc, msg))

    total = len(checks) + len(inv_results)
    deferred_note = ""
    if not _agent_checks_enabled():
        deferred_note = " (agent-prompt checks skipped — ARS_V3_6_7_AGENT_CHECKS=0)"
    summary = (
        f"v3.6.7 pattern-protection static audit: {len(passed)}/{total} "
        f"checks passed{deferred_note}"
    )
    print(summary)
    print()

    if passed:
        print("PASS:")
        for pid, desc in passed:
            print(f"  [{pid}] {desc}")
        print()

    if failed:
        print("FAIL:", file=sys.stderr)
        for pid, desc, msg in failed:
            print(f"  [{pid}] {desc}", file=sys.stderr)
            print(f"      → {msg}", file=sys.stderr)
        print(file=sys.stderr)
        print(
            f"{len(failed)} check(s) failed. See spec for protection clause wording:",
            file=sys.stderr,
        )
        print(
            "  docs/design/2026-04-29-ars-v3.6.7-downstream-agent-pattern-protection-spec.md",
            file=sys.stderr,
        )
        print(
            "  docs/design/2026-04-30-ars-v3.6.7-step-6-orchestrator-hooks-spec.md (INV-1/2/3)",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
