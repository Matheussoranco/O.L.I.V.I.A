from __future__ import annotations

import re

SENTINEL_MANIFEST_ID = "M-0000-00-00T00:00:00Z-0000"

INV6_RATIONALE_PREFIX = "v3.7.3 R-L3-1-A violation"

INV14_FAULT_CLASS_TAGS: tuple[str, ...] = (
    "judge_timeout",
    "judge_api_error",
    "judge_parse_error",
    "cache_corruption",
    "retrieval_api_error",
    "retrieval_timeout",
    "retrieval_network_error",
)

SAMPLING_STRATEGY = "stratified_buckets_v1"

SUBCLAIM_VERDICTS: frozenset[str] = frozenset({"SUPPORTED", "UNSUPPORTED", "AMBIGUOUS"})
SUBCLAIM_NON_SUPPORTED: frozenset[str] = frozenset({"UNSUPPORTED", "AMBIGUOUS"})


def is_true_partial_breakdown(breakdown: object) -> bool:
    if not isinstance(breakdown, list) or len(breakdown) < 2:
        return False
    verdicts = [item.get("sub_verdict") for item in breakdown if isinstance(item, dict)]
    has_supported = any(v == "SUPPORTED" for v in verdicts)
    has_non_supported = any(v in SUBCLAIM_NON_SUPPORTED for v in verdicts)
    return has_supported and has_non_supported


def _is_schema_shaped_item(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    text = item.get("sub_claim_text")
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        return False
    if item.get("sub_verdict") not in SUBCLAIM_VERDICTS:
        return False
    if "evidence_pointer" in item:
        ep = item["evidence_pointer"]
        if ep is not None and (not isinstance(ep, str) or len(ep) > 1000):
            return False
    return True


def is_emittable_partial_breakdown(breakdown: object) -> bool:
    if not is_true_partial_breakdown(breakdown):
        return False
    return all(_is_schema_shaped_item(item) for item in breakdown)

UNCITED_RULE_VERSION = "D4-c-v1"
DRIFT_RULE_VERSION = "D4-a-v1"
UAF_RULE_VERSION = "D4-c-v1-uaf-v1"

JUDGE_PROMPT_VERSION = "step0-decomp-v1"

JUDGE_PROMPT_SHA256 = "cdd5ba2d681ea6d6422a017fb122f36a9d62edb32f9d27bd98dbaad1f807b058"

RE_NC_CONSTRAINT = re.compile(r"^NC-C([0-9]{3,})-([0-9]+)$")
RE_MNC_CONSTRAINT = re.compile(r"^MNC-([0-9]+)$")
RE_CLAIM_ID = re.compile(r"^C-([0-9]{3,})$")

RE_NC_INNER_HYPHEN = re.compile(r"^NC-C-[0-9]+-[0-9]+$")


UNCITED_EMPIRICAL_VERBS: frozenset[str] = frozenset(
    {"showed", "demonstrated", "observed", "proved", "confirmed"}
)

UNCITED_FUZZY_QUANTIFIERS: frozenset[str] = frozenset(
    {"most", "several", "two-thirds"}
)

RE_NUMERIC_QUANTIFIER = re.compile(
    r"\b\d+(?:\.\d+)?%"
    r"|\b\d+(?:\.\d+)?\s+of\s+\d+\b"
    r"|\b\d+(?:\.\d+)*\b"
)

RE_BARE_NUMERIC_YEAR = re.compile(r"^(19|20)\d{2}$")
RE_DOTTED_TRIPLE_OR_MORE = re.compile(r"^\d+(?:\.\d+){2,}$")
RE_DOTTED_PAIR = re.compile(r"^\d+\.\d+$")
RE_SECTION_CUE = re.compile(
    r"(?:section|chapter|figure|table|fig\.|tbl\.|step|appendix|§)\s*$",
    re.IGNORECASE,
)
RE_VERSION_PREFIX = re.compile(r"v\s*$", re.IGNORECASE)
RE_NUMERIC_LEFT_ATTACHED = re.compile(r"\d+\.$")

RE_REF_MARKER = re.compile(r"<!--\s*ref:[^\s>][^>]*?-->")

UNCITED_DEFINITION_PHRASES: tuple[str, ...] = (
    "refers to",
    "is defined as",
    "we define",
    "for the purposes of",
)
