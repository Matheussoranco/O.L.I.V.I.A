#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENTRY_SCHEMA = REPO_ROOT / "shared/contracts/passport/literature_corpus_entry.schema.json"
DEFAULT_TP_SCHEMA = REPO_ROOT / "shared/contracts/passport/terminal_policies.schema.json"
DEFAULT_FORMATTER = REPO_ROOT / "academic-paper/agents/formatter_agent.md"
DEFAULT_ORCHESTRATOR = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"

_LOOKUP_INDEX_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:openalex|crossref|semantic[-_\s]+scholar)(?![A-Za-z0-9])",
    re.IGNORECASE,
)

V3_10_FINALIZER_HEADER = "## Cite-Time Provenance Finalizer — v3.10 extension"
V3_10_FORMATTER_HEADER = "## Cite-Time Terminal Policy Gate (v3.10)"



_REF_MARKER_RE = re.compile(r"<!--ref:(?P<inner>[^>]*?)-->")
_BASE_STATUS = ("ok", "LOW-WARN", "LOW-WARN-PARTIAL-COVERAGE")


_KV_PREFIXES = ("severity=", "policy=", "reason=", "mode=", "policy_hash=")


class ParsedMarker:

    def __init__(self, *, slug, base_status, advisory_suffix, terminal,
                 severity, policy, reason, mode, policy_hash, unknown_tokens=None,
                 terminal_blocks=None):
        self.slug = slug
        self.base_status = base_status
        self.advisory_suffix = advisory_suffix
        self.terminal = terminal
        self.severity = severity
        self.policy = policy
        self.reason = reason
        self.mode = mode
        self.policy_hash = policy_hash
        self.unknown_tokens = unknown_tokens or []
        self.terminal_blocks = terminal_blocks or []

    @property
    def terminal_block_count(self) -> int:
        return len(self.terminal_blocks)

    @property
    def is_legacy(self) -> bool:
        return self.policy_hash is None and not self.terminal

    @property
    def is_high_block(self) -> bool:
        return self.severity == "HIGH-BLOCK"

    @property
    def is_well_formed(self) -> bool:
        if self.base_status not in _BASE_STATUS:
            return False
        if self.unknown_tokens:
            return False
        if self.terminal:
            for block in self.terminal_blocks:
                if block.get("severity") != "HIGH-BLOCK":
                    return False
                if not all((block.get("policy"), block.get("reason"), block.get("mode"))):
                    return False
            if not self.policy_hash:
                return False
        return True


def parse_ref_marker(text: str) -> ParsedMarker | None:
    m = _REF_MARKER_RE.search(text)
    if not m:
        return None
    return _parse_inner(m.group("inner").strip())


def _parse_inner(inner: str) -> ParsedMarker | None:
    toks = inner.split()
    if not toks:
        return None
    slug = toks[0]
    rest = toks[1:]

    base_status = None
    if rest and rest[0] in _BASE_STATUS:
        base_status = rest[0]
        rest = rest[1:]

    advisory_suffix = None
    if rest and rest[0].startswith("CONTAMINATED-"):
        advisory_suffix = rest[0]
        rest = rest[1:]

    terminal = False
    severity = policy = reason = mode = policy_hash = None
    unknown_tokens: list[str] = []
    terminal_blocks: list[dict[str, str | None]] = []

    for tok in rest:
        if tok == "TERMINAL-BLOCK":
            terminal = True
            terminal_blocks.append(
                {"severity": None, "policy": None, "reason": None, "mode": None}
            )
        elif tok.startswith("severity="):
            severity = tok.split("=", 1)[1]
            if terminal_blocks:
                terminal_blocks[-1]["severity"] = severity
        elif tok.startswith("policy="):
            policy = tok.split("=", 1)[1]
            if terminal_blocks:
                terminal_blocks[-1]["policy"] = policy
        elif tok.startswith("reason="):
            reason = tok.split("=", 1)[1]
            if terminal_blocks:
                terminal_blocks[-1]["reason"] = reason
        elif tok.startswith("mode="):
            mode = tok.split("=", 1)[1]
            if terminal_blocks:
                terminal_blocks[-1]["mode"] = mode
        elif tok.startswith("policy_hash="):
            policy_hash = tok.split("=", 1)[1]
        else:
            unknown_tokens.append(tok)

    return ParsedMarker(
        slug=slug, base_status=base_status, advisory_suffix=advisory_suffix,
        terminal=terminal, severity=severity, policy=policy, reason=reason,
        mode=mode, policy_hash=policy_hash, unknown_tokens=unknown_tokens,
        terminal_blocks=terminal_blocks,
    )


def iter_ref_markers(text: str):
    for m in _REF_MARKER_RE.finditer(text):
        pm = _parse_inner(m.group("inner").strip())
        if pm is not None:
            yield pm


def any_marker_triggers_refusal(text: str) -> bool:
    return any(pm.is_high_block for pm in iter_ref_markers(text))


def marker_triggers_refusal(text: str) -> bool:
    pm = parse_ref_marker(text)
    if pm is None:
        return False
    return pm.is_high_block



def check_entry_schema(entry_schema: dict[str, Any]) -> list[str]:
    fail: list[str] = []
    props = entry_schema.get("properties", {})

    for field in ("venue_type", "venue_type_provenance", "venue_type_source"):
        if field not in props:
            fail.append(f"rule 1: entry schema missing {field}")

    vt_enum = props.get("venue_type", {}).get("enum", [])
    if "unknown" not in vt_enum:
        fail.append("rule 1: venue_type enum missing explicit 'unknown' member")
    expected_vt = {
        "journal-article", "conference-paper", "book", "chapter", "dissertation",
        "preprint", "report", "dataset", "other", "unknown",
    }
    if set(vt_enum) != expected_vt:
        fail.append(f"rule 1: venue_type enum mismatch: {set(vt_enum) ^ expected_vt}")

    prov_enum = props.get("venue_type_provenance", {}).get("enum", [])
    for forbidden in ("openalex_inferred", "crossref_inferred"):
        if forbidden in prov_enum:
            fail.append(f"rule 2: venue_type_provenance must NOT accept {forbidden} (R-L3-2-D)")
    expected_prov = {"adapter_declared", "user_declared", "trusted_source_declared", "unknown"}
    if set(prov_enum) != expected_prov:
        fail.append(f"rule 2: venue_type_provenance enum mismatch: {set(prov_enum) ^ expected_prov}")

    branch_descs = " ".join(
        b.get("description", "") for b in entry_schema.get("allOf", []) if isinstance(b, dict)
    )
    required_branch_markers = [
        ("venue_type present ⟹ venue_type_provenance present", "type⟹provenance forward"),
        ("venue_type_provenance present ⟹ venue_type present", "provenance⟹type reverse"),
        ("venue_type == unknown ⟹ venue_type_provenance == unknown", "unknown one-way"),
        ("venue_type_provenance == trusted_source_declared ⟹ venue_type_source REQUIRED",
         "trusted_source required"),
    ]
    for phrase, label in required_branch_markers:
        if phrase not in branch_descs:
            fail.append(f"rule 3: missing pair-dependency branch ({label}): {phrase!r}")

    if "terminal_policies" in props:
        fail.append(
            "rule 5: terminal_policies MUST NOT appear in literature_corpus_entry.schema.json "
            "(it is passport-level, not entry-level — Invariant 11)"
        )

    return fail


def check_terminal_policies_schema(tp_schema: dict[str, Any]) -> list[str]:
    fail: list[str] = []
    props = tp_schema.get("properties", {})

    ct_enum = props.get("contamination_triangulation", {}).get("enum", [])
    expected_ct = {"advisory", "strict", "strict_articles_only"}
    if set(ct_enum) != expected_ct:
        fail.append(f"rule 9: contamination_triangulation enum mismatch: {set(ct_enum) ^ expected_ct}")

    ti_enum = props.get("temporal_integrity", {}).get("enum", [])
    if set(ti_enum) != {"advisory"}:
        fail.append(
            f"rule 9: temporal_integrity must accept ONLY 'advisory' (Inv. 3); got {ti_enum}"
        )

    ce = props.get("citation_existence", {})
    ce_enum = ce.get("enum", [])
    expected_ce = {"advisory", "strict"}
    if set(ce_enum) != expected_ce:
        fail.append(f"rule 9: citation_existence enum mismatch: {set(ce_enum) ^ expected_ce}")
    if "default" in ce:
        fail.append(
            "rule 9: citation_existence MUST NOT carry a JSON-Schema `default` "
            "(per-key-absence advisory is a runtime evaluator convention; a schema "
            "default is non-operational false safety — R1 P1)"
        )

    if tp_schema.get("additionalProperties") is not False:
        fail.append("rule 9: terminal_policies schema must set additionalProperties: false")

    return fail



def _extract_section(text: str, header: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    in_section = False
    for line in lines:
        if line.startswith(header):
            in_section = True
            out.append(line)
            continue
        if in_section:
            if line.startswith("## "):
                break
            out.append(line)
    return "\n".join(out)


def _strict_promotion_sentence(section: str) -> str | None:
    for line in section.splitlines():
        if "policy=citation_existence" in line and "appends the terminal token" in line:
            return line
    return None


def check_finalizer_prompt(orchestrator_text: str) -> list[str]:
    fail: list[str] = []
    section = _extract_section(orchestrator_text, V3_10_FINALIZER_HEADER)
    if not section:
        fail.append(f"rule 6/4: finalizer v3.10 section not found ({V3_10_FINALIZER_HEADER!r})")
        return fail

    if "TERMINAL-BLOCK" not in section:
        fail.append("rule 6: finalizer section missing the TERMINAL-BLOCK token")
    if "policy_hash" not in section:
        fail.append("rule 6: finalizer section missing policy_hash stamp")
    if "severity=HIGH-BLOCK" not in section:
        fail.append("rule 6: finalizer section missing severity=HIGH-BLOCK token")

    if "MUST NOT infer venue_type" not in section and "MUST NOT infer venue_type from" not in section:
        fail.append(
            "rule 4: finalizer section must forbid inferring venue_type from free-form "
            "venue / index type fields (R-L3-2-D)"
        )

    if "sole policy evaluator" not in section:
        fail.append("rule 6: finalizer section must declare it is the sole policy evaluator")

    if "policy=citation_existence" not in section:
        fail.append(
            "rule 9: finalizer section must document the citation_existence terminal "
            "token (policy=citation_existence) per C-V6(c)"
        )
    if "reason=lookup_verified_false" not in section:
        fail.append(
            "rule 9: finalizer section must carry reason=lookup_verified_false in the "
            "citation_existence terminal token per C-V6(c)"
        )
    if "policy=citation_existence" in section:
        promo = _strict_promotion_sentence(section)
        if promo is None:
            fail.append(
                "rule 9: finalizer section must carry the citation_existence strict "
                "promotion rule in one sentence (`the finalizer appends the terminal "
                "token ... policy=citation_existence`) per C-V6(c)"
            )
        elif ("citation_existence == strict" not in promo
              or "lookup_verified == false" not in promo):
            fail.append(
                "rule 9: the citation_existence strict promotion rule must state the "
                "strict-only gate predicate verbatim IN THAT SAME RULE "
                "(`citation_existence == strict` AND `lookup_verified == false`), so a "
                "prompt edit cannot silently widen the gate while a sibling paragraph "
                "keeps the strings (C-V6(c)/(d))"
            )
    if "Recompute each pass" not in section:
        fail.append(
            "rule 9: finalizer section must document recompute-each-pass / no-cache "
            "for citation_existence per C-V6(h)"
        )

    if "strict_articles_only" in section:
        if "DOI present" not in section:
            fail.append("rule 8: strict_articles_only conjunction must require 'DOI present'")
        if "journal-article, conference-paper" not in section:
            fail.append(
                "rule 8: strict_articles_only must scope to venue_type ∈ "
                "{journal-article, conference-paper}"
            )
        if "STAYS ADVISORY by design" not in section and "by-design false-negative" not in section:
            fail.append(
                "rule 8: strict_articles_only must document the by-design false-negative "
                "(DOI-less / unknown-venue stays advisory) — §4.4 recall-limit disclosure"
            )

    return fail


def check_formatter_prompt(formatter_text: str) -> list[str]:
    fail: list[str] = []
    section = _extract_section(formatter_text, V3_10_FORMATTER_HEADER)
    if not section:
        fail.append(f"rule 7/8: formatter v3.10 section not found ({V3_10_FORMATTER_HEADER!r})")
        return fail

    if "STAMP-ONLY" not in section and "stamp-checking gate" not in section:
        fail.append("rule 8: formatter section must declare STAMP-ONLY (no policy re-evaluation)")
    if "MUST NOT re-evaluate" not in section:
        fail.append("rule 8: formatter section must state it MUST NOT re-evaluate strict logic")

    if "in plain prose" not in formatter_text and "outside any `<!--ref" not in formatter_text:
        fail.append(
            "rule 6: formatter must state a bare-prose HIGH-BLOCK (outside <!--ref-->) "
            "does NOT trigger refusal (anti-false-refuse)"
        )

    if "severity=HIGH-BLOCK" not in formatter_text:
        fail.append("rule 7: formatter rule 11 must key on the generic severity=HIGH-BLOCK token")
    if "Gate 1" not in section or "Gate 2" not in section:
        fail.append("rule 6: formatter two-gate (Gate 1 freshness + Gate 2 refusal) not documented")
    if "STALE-POLICY-EVALUATION" not in section:
        fail.append("rule 6: formatter freshness guard must emit [STALE-POLICY-EVALUATION]")

    ce_section = _extract_section(formatter_text, "## Citation Existence Advisory")
    if not ce_section:
        fail.append(
            "C-V6(b): formatter must document a mandatory provenance_summary "
            "'Citation Existence Advisories' section that lists every advisory "
            "lookup_verified==false row (the advisory's visibility carrier, #333)"
        )
    else:
        if "provenance_summary" not in ce_section:
            fail.append(
                "C-V6(b): the Citation Existence Advisory section must name "
                "provenance_summary.md as its visibility carrier (#333)"
            )
        if "Citation Existence Advisories" not in ce_section:
            fail.append(
                "C-V6(b): the section must reference the exact provenance_summary "
                "label 'Citation Existence Advisories' (the deliverable-visible "
                "section name a consumer greps for, #333)"
            )

    return fail


def check_laundering_guard_doc(entry_schema: dict[str, Any]) -> list[str]:
    fail: list[str] = []
    desc = entry_schema.get("properties", {}).get("venue_type_source", {}).get("description", "")
    if "lookup index" not in desc.lower() and "three lookup" not in desc.lower():
        fail.append(
            "rule 4: venue_type_source description must document the laundering guard "
            "(source must NOT name one of the three lookup indexes)"
        )
    return fail


def assert_venue_type_source_clean(value: str, provenance: str) -> list[str]:
    problems: list[str] = []
    if provenance != "trusted_source_declared":
        return problems
    if not value or not value.strip():
        problems.append("venue_type_source is empty under trusted_source_declared")
        return problems
    m = _LOOKUP_INDEX_RE.search(value)
    if m:
        problems.append(
            f"venue_type_source {value!r} names lookup index {m.group(0)!r} (laundering, R2-P1)"
        )
    return problems



def _load_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    parser = argparse.ArgumentParser(description="v3.10 policy-layer lint")
    parser.add_argument("--entry-schema", default=str(DEFAULT_ENTRY_SCHEMA))
    parser.add_argument("--terminal-policies-schema", default=str(DEFAULT_TP_SCHEMA))
    parser.add_argument("--formatter-path", default=str(DEFAULT_FORMATTER))
    parser.add_argument("--orchestrator-path", default=str(DEFAULT_ORCHESTRATOR))
    args = parser.parse_args()

    paths = {
        "entry schema": Path(args.entry_schema),
        "terminal_policies schema": Path(args.terminal_policies_schema),
        "formatter": Path(args.formatter_path),
        "orchestrator": Path(args.orchestrator_path),
    }
    for label, p in paths.items():
        if not p.exists():
            print(f"ERROR: {label} not found: {p}", file=sys.stderr)
            return 2

    entry_schema = _load_json(Path(args.entry_schema))
    tp_schema = _load_json(Path(args.terminal_policies_schema))
    formatter_text = Path(args.formatter_path).read_text(encoding="utf-8")
    orchestrator_text = Path(args.orchestrator_path).read_text(encoding="utf-8")

    failures: list[str] = []
    failures += check_entry_schema(entry_schema)
    failures += check_terminal_policies_schema(tp_schema)
    failures += check_laundering_guard_doc(entry_schema)
    failures += check_finalizer_prompt(orchestrator_text)
    failures += check_formatter_prompt(formatter_text)

    if failures:
        print("v3.10 policy-layer lint FAILED:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1

    print("v3.10 policy-layer lint OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
