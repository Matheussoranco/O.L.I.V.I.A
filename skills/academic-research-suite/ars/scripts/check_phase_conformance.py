#!/usr/bin/env python3
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_panel_synthesis as panel  # noqa: E402
import recompute_receipts as recompute  # noqa: E402

EXIT_PASS = 0
EXIT_CONTRACT = 2
EXIT_CONFORMANCE = 3
_METADATA_KEYS = frozenset({"title", "field", "word_count"})
_FIELD_PATTERNS = {
    "dimension_id": re.compile(r"^dimension_id: (?P<value>D\d+)$"),
    "what_to_look_for": re.compile(r"^what_to_look_for: (?P<value>\S.*)$"),
    "what_triggers_block": re.compile(
        r"^what_triggers_block: (?P<value>\S.*)$"
    ),
    "what_triggers_warn": re.compile(
        r"^what_triggers_warn: (?P<value>\S.*)$"
    ),
    "what_triggers_fatal": re.compile(
        r"^what_triggers_fatal: (?P<value>\S.*)$"
    ),
}
_DISSENT_DIM_RE = re.compile(r"^dimension_id: (?P<dim>D\d+)\s*$")
_DISSENT_RATIONALE_RE = re.compile(r"^rationale: (?P<text>\S.*)\s*$")
_SEVERITY_RE = re.compile(
    r"(?:^|\|\s*)\s*(?:[-*]\s*)?\*\*Severity\*\*:\s*"
    r"(?P<severity>Critical|Major|Minor)\b"
)
_ANCHOR_RE = re.compile(
    r"(?:^|\|\s*)\s*(?:[-*]\s*)?\*\*Evidence Anchor\*\*:\s*"
    r"(?P<value>[^|]+)"
)
_SEVERITY_DECL_RE = re.compile(
    r"\*\*Severity(?:\*\*)?\s*:",
    re.IGNORECASE,
)
_ANCHOR_DECL_RE = re.compile(
    r"\*\*Evidence Anchor(?:\*\*)?\s*:",
    re.IGNORECASE,
)
_FINDING_H3_RE = re.compile(r"^W[1-9]\d*: \S.*$")
_RECEIPT_SECTION = "Arithmetic Receipts"
_RECEIPT_H3_RE = re.compile(r"^AR[1-9]\d*$")
_RECEIPT_PROCEDURES = frozenset(
    {"p_from_test_statistic", "grim", "grimmer", "n_from_df"}
)
_RECEIPT_STATUSES = frozenset(
    {"consistent", "mismatch", "not_computable", "not_applicable"}
)
_NOT_COMPUTABLE_REASONS = frozenset({
    "missing_reported_value",
    "test_family_ambiguous",
    "tail_ambiguous",
    "nonstandard_p_procedure",
    "inequality_unresolvable",
    "rounding_rule_ambiguous",
    "rounding_boundary_ambiguous",
    "scale_granularity_unknown",
    "scale_support_unknown",
    "analytic_n_ambiguous",
    "aggregation_or_weighting_unknown",
    "sd_convention_unknown",
    "mean_grim_inconsistent",
    "df_identity_ambiguous",
    "model_correction_or_pooling",
    "reachability_not_completed",
})
_TAIL_CONVENTIONS = frozenset(
    {"two-tailed", "one-tailed", "upper-tail", "unstated"}
)


def _receipt_field_re(key: str) -> re.Pattern[str]:
    return re.compile(
        rf"^(?:[-*] )?(?:{key}|\*\*{key}\*\*): (?P<value>\S.*?)\s*$"
    )


_RECEIPT_FIELD_RES = {
    key: _receipt_field_re(key)
    for key in (
        "procedure_id",
        "evidence_anchor",
        "reported_inputs",
        "assumptions",
        "derivation",
        "derived_value_or_range",
        "comparison_rule",
        "status",
        "not_computable_reason",
        "finding_ref",
        "tail_convention",
        "rounding_interval",
        "nearest_achievable",
        "df_identity",
    )
}
_RECEIPT_ATTESTATION_RE = _receipt_field_re("no_recomputable_statistics")
_RECEIPT_ATTESTATION_ADVISORY = (
    "[RECEIPT-ATTESTATION: declaration-only — applicability not "
    "machine-verified; adjudication judges the attestation]"
)
_RECEIPT_FIELD_SHAPE_NAMES = frozenset(
    "".join(char for char in key if char.isalpha())
    for key in (*_RECEIPT_FIELD_RES, "no_recomputable_statistics")
)
_FINDING_REF_VALUE_RE = re.compile(r"^W[1-9]\d*$")
_RECEIPT_BACKREF_RE = re.compile(
    r"(?:^|\|\s*)\s*(?:[-*]\s*)?\*\*Arithmetic Receipt\*\*:\s*"
    r"(?P<value>AR[1-9]\d*)\s*(?=\||$)"
)
_RECEIPT_BACKREF_SHAPE_NAME = "arithmeticreceipt"
_TAIL_LABEL_RES = {
    label: re.compile(rf"(?<![a-z]){label}[\s‐-―-]?tailed(?![a-z])")
    for label in ("two", "one")
}
_RECEIPT_VERDICT_STATUSES = frozenset({"consistent", "mismatch"})
_PROCEDURE_FIELDS = {
    "p_from_test_statistic": ("tail_convention",),
    "grim": ("rounding_interval", "nearest_achievable"),
    "grimmer": ("rounding_interval", "nearest_achievable"),
    "n_from_df": ("df_identity",),
}
_PROCEDURE_FIELD_OWNERS = {
    field: tuple(
        procedure
        for procedure, fields in _PROCEDURE_FIELDS.items()
        if field in fields
    )
    for fields in _PROCEDURE_FIELDS.values()
    for field in fields
}
_ALWAYS_REQUIRED_PROCEDURE_FIELDS = frozenset({"tail_convention"})
_DISSENT_FIELD_NAMES = frozenset({"dimensionid", "rationale"})
_MARKUP_SPAN_RE = re.compile(
    r"<[^>]*>|\]\((?:[^()]|\([^()]*\))*\)|\]\[[^\]]*\]|\[[ xX]?\]"
)
_DISSENT_RAW_HTML_RE = re.compile(
    r"<(?:(?:/?[A-Za-z][A-Za-z0-9-]*)(?=[\s/>]|$)|![A-Za-z]|!\[CDATA\[|\?)",
    re.IGNORECASE,
)
def _container_prefix(ordered: str) -> str:
    return rf"(?:(?:[-*+]|{ordered}) {{1,4}}|> {{0,4}})*"


_CLOSES_PARAGRAPH_RE = re.compile(
    r"^ {0,3}(?:"
    r"#{1,6}(?:[ \t].*)?$"
    r"|(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|(?:-[ \t]*){3,}$"
    r"|-[ \t]*$"
    r")"
)
_SETEXT_UNDERLINE_RE = re.compile(r"^ {0,3}(?:=+|-{2,})[ \t]*$")
_EMPTY_LIST_ITEM_RE = re.compile(r"^ {0,3}(?:[*+]|\d{1,9}[.)])[ \t]*$")
_ANY_ORDERED_MARKER = r"\d{1,9}[.)]"
_PARAGRAPH_INTERRUPTING_MARKER = r"1[.)]"
_COMMENT_OPENER_RE = re.compile(
    rf"^ {{0,3}}{_container_prefix(_ANY_ORDERED_MARKER)}<!--"
)
_PARAGRAPH_OPENER_RE = re.compile(
    rf"^ {{0,3}}{_container_prefix(_PARAGRAPH_INTERRUPTING_MARKER)}<!--"
)


class ConformanceError(Exception):
    pass


@dataclass
class PhaseOnePlan:
    commitments: dict[str, dict[str, str]]
    warnings: list[str]


@dataclass
class DissentSpan:

    lines: list[str]
    hidden_by_comment: list[str]
    raw_html: list[str]


@dataclass
class DissentParse:
    dimensions: set[str]
    diagnostics: list[str]


def _normalise(text: str) -> str:
    return " ".join(text.casefold().split())


def _is_dissent_field_shaped(line: str) -> bool:
    stripped = _MARKUP_SPAN_RE.sub(
        "", unicodedata.normalize("NFKC", line).casefold()
    )
    head, separator, _ = stripped.partition(":")
    label = "".join(char for char in head if char.isalpha())
    return bool(separator) and label in _DISSENT_FIELD_NAMES


def _display_fold(line: str) -> str:
    return unicodedata.normalize("NFKC", html.unescape(line)).casefold()


_ESCAPED_PIPE_RE = re.compile(r"\\\|")
_ESCAPED_BACKTICK_RE = re.compile(r"\\[\\`]")


def _blank_code_spans(line: str) -> str:
    line = _ESCAPED_BACKTICK_RE.sub("  ", line)
    out: list[str] = []
    index, length = 0, len(line)
    while index < length:
        if line[index] != "`":
            out.append(line[index])
            index += 1
            continue
        run_end = index
        while run_end < length and line[run_end] == "`":
            run_end += 1
        run = run_end - index
        scan, close = run_end, -1
        while scan < length:
            if line[scan] != "`":
                scan += 1
                continue
            candidate_end = scan
            while candidate_end < length and line[candidate_end] == "`":
                candidate_end += 1
            if candidate_end - scan == run:
                close = scan
                break
            scan = candidate_end
        if close >= 0:
            out.append(" " * (close + run - index))
            index = close + run
        else:
            out.append(line[index:run_end])
            index = run_end
    return "".join(out)


def _cell_split_form(line: str) -> str:
    blanked = _MARKUP_SPAN_RE.sub(" ", line)
    blanked = _blank_code_spans(blanked)
    return _ESCAPED_PIPE_RE.sub(" ", blanked)


def _is_receipt_field_shaped(line: str) -> bool:
    stripped = _MARKUP_SPAN_RE.sub("", _display_fold(line))
    head, separator, _ = stripped.partition(":")
    label = "".join(char for char in head if char.isalpha())
    return bool(separator) and label in _RECEIPT_FIELD_SHAPE_NAMES


def _receipt_shape_candidates(line: str) -> list[str]:
    if "|" not in line:
        return [line]
    return [line, *_cell_split_form(line).split("|")]


def _tail_value_shown(derived_fold: str, label_re: re.Pattern[str]) -> bool:
    return any(
        label_re.search(segment)
        and any(char.isdigit() for char in segment)
        for segment in derived_fold.split(";")
    )


def _is_backref_shaped(line: str) -> bool:
    stripped = _MARKUP_SPAN_RE.sub("", _display_fold(line))
    head, separator, _ = stripped.partition(":")
    label = "".join(char for char in head if char.isalpha())
    return bool(separator) and label == _RECEIPT_BACKREF_SHAPE_NAME


def _strip_inline_comment_spans(
    line: str, open_: bool
) -> tuple[str, list[str], bool]:
    visible_parts: list[str] = []
    hidden_segments: list[str] = []
    index, state = 0, open_
    while True:
        token = "-->" if state else "<!--"
        position = line.find(token, index)
        if position < 0:
            if state:
                hidden_segments.append(line[index:])
            else:
                visible_parts.append(line[index:])
            return "".join(visible_parts), hidden_segments, state
        if state:
            hidden_segments.append(line[index:position])
        else:
            visible_parts.append(line[index:position])
        state, index = not state, position + len(token)


def _backref_declared_count(line: str) -> int:
    if "|" not in line:
        return 1 if _is_backref_shaped(line) else 0
    return sum(
        1 for cell in _cell_split_form(line).split("|")
        if _is_backref_shaped(cell)
    )


def _lines_with_fence_state(text: str):
    fence_char, fence_len, fence_indent = None, 0, 0
    for line in panel._COMMONMARK_LINE_END_RE.split(text):
        if fence_char is not None:
            if match := panel._FENCE_CLOSE_RE.fullmatch(line):
                token = match.group("fence")
                if token[0] == fence_char and len(token) >= fence_len:
                    fence_char, fence_len, fence_indent = None, 0, 0
                    continue
            leading = len(line) - len(line.lstrip(" "))
            yield line[min(fence_indent, leading):], True
            continue
        if match := panel._FENCE_OPEN_RE.fullmatch(line):
            token, info = match.group("fence"), match.group("info")
            if token[0] != "`" or "`" not in info:
                fence_char, fence_len = token[0], len(token)
                fence_indent = len(line) - len(line.lstrip(" "))
                continue
        yield line, False


def _opens_comment(line: str, *, paragraph_open: bool) -> bool:
    pattern = _PARAGRAPH_OPENER_RE if paragraph_open else _COMMENT_OPENER_RE
    return bool(pattern.match(line.expandtabs(4)))


def _comment_state_after(
    line: str, *, commented: bool, paragraph_open: bool = False
) -> bool:
    index = 0
    if not commented:
        if not _opens_comment(line, paragraph_open=paragraph_open):
            return False
        commented, index = True, line.find("<!--") + 2
    while True:
        token = "-->" if commented else "<!--"
        position = line.find(token, index)
        if position < 0:
            return commented
        commented, index = not commented, position + len(token)


def _inline_comment_state_after(line: str, *, commented: bool) -> bool:
    index = 0
    while True:
        token = "-->" if commented else "<!--"
        position = line.find(token, index)
        if position < 0:
            return commented
        commented = not commented
        index = position + (2 if commented else len(token))


def _lines_with_hidden_state(text: str):
    commented = False
    paragraph_open = False
    for line, fenced in _lines_with_fence_state(text):
        entered_commented = commented
        opens_comment = not fenced and _opens_comment(
            line, paragraph_open=paragraph_open
        )
        if not fenced:
            commented = _comment_state_after(
                line, commented=commented, paragraph_open=paragraph_open
            )
        expanded = line.expandtabs(4)
        code_indented = (
            not fenced
            and not paragraph_open
            and bool(line.strip(" \t"))
            and expanded.startswith("    ")
        )
        state_dependent = (
            _SETEXT_UNDERLINE_RE if paragraph_open else _EMPTY_LIST_ITEM_RE
        )
        closes_paragraph = bool(
            _CLOSES_PARAGRAPH_RE.match(expanded)
            or state_dependent.match(expanded)
        )
        paragraph_open = (
            not fenced
            and bool(line.strip(" \t"))
            and not closes_paragraph
            and not (entered_commented or opens_comment)
            and not code_indented
        )
        yield line, fenced, entered_commented or opens_comment, code_indented


def _raw_dissent_span(text: str) -> DissentSpan:
    span, hidden_by_comment, raw_html = [], [], []
    inside, commented = False, False
    paragraph_open = False
    span_inline = False
    code_parity_suspect = False
    for line, fenced in _lines_with_fence_state(text):
        entered_commented = commented
        entered_inline = span_inline
        opens_comment = not fenced and _opens_comment(
            line, paragraph_open=paragraph_open
        )
        if not fenced:
            commented = _comment_state_after(
                line, commented=commented, paragraph_open=paragraph_open
            )
        if not fenced and (match := panel._H2_RE.fullmatch(line)):
            title = match.group(1)
            if inside and _is_dissent_field_shaped(title):
                span.append(title)
            else:
                inside = title == "Scoring Plan Dissent"
            paragraph_open = False
            span_inline = False
            code_parity_suspect = False
            continue
        expanded = line.expandtabs(4)
        state_dependent = (
            _SETEXT_UNDERLINE_RE if paragraph_open else _EMPTY_LIST_ITEM_RE
        )
        closes_paragraph = bool(
            _CLOSES_PARAGRAPH_RE.match(expanded)
            or state_dependent.match(expanded)
        )
        paragraph_open = (
            not fenced
            and bool(line.strip(" \t"))
            and not closes_paragraph
            and not (entered_commented or opens_comment)
        )
        if inside:
            if not line.strip(" \t"):
                code_parity_suspect = False
            opens_inline = False
            blanked = None
            if (not fenced and not entered_commented and not entered_inline
                    and not opens_comment):
                escaped = _ESCAPED_BACKTICK_RE.sub("  ", line)
                blanked = (
                    escaped if code_parity_suspect
                    else _blank_code_spans(line)
                )
                opens_inline = "<!--" in blanked
                if len(re.findall(r"`+", escaped)) % 2:
                    code_parity_suspect = True
            if not fenced:
                html_scan = (
                    _ESCAPED_BACKTICK_RE.sub("  ", line)
                    if code_parity_suspect
                    else _blank_code_spans(line)
                )
                if _DISSENT_RAW_HTML_RE.search(html_scan):
                    raw_html.append(line)
            if (entered_commented or opens_comment or entered_inline
                    or opens_inline):
                span.append(line.replace("<!--", " ").replace("-->", " "))
            else:
                span.append(line)
            if entered_commented or entered_inline:
                hidden_by_comment.append(line)
            if not fenced and (entered_inline or opens_inline):
                span_inline = _inline_comment_state_after(
                    blanked if blanked is not None
                    else _blank_code_spans(line),
                    commented=entered_inline,
                )
    return DissentSpan(span, hidden_by_comment, raw_html)


def _empty_dissent_section_diagnostic(raw_span: list[str]) -> str:
    non_blank = sum(1 for line in raw_span if line.strip())
    return (
        "[DISSENT-EMPTY-SECTION: ## Scoring Plan Dissent spells no dissent "
        "field; read as no dissent, with full Phase 1 trigger binding "
        f"enforced on every dimension; {non_blank} non-blank line(s) present "
        "— read the archived response if any narrate a deviation]"
    )


def _one_field(
    lines: list[str],
    field: str,
    path: str,
    *,
    required: bool,
    dimension_id: str,
) -> str | None:
    hits = [match.group("value") for line in lines
            if (match := _FIELD_PATTERNS[field].fullmatch(line))]
    expected = "exactly one" if required else "at most one"
    if (required and len(hits) != 1) or (not required and len(hits) > 1):
        raise ConformanceError(
            f"[PHASE1-GRAMMAR: {path}: expected {expected} canonical "
            f"{field}: line for dimension {dimension_id}, found {len(hits)}]"
        )
    return hits[0] if hits else None


def parse_phase1(
    path: str, text: str, contract: dict, role: str
) -> PhaseOnePlan:
    lines = panel.strip_fences(text)
    sections, dupes = panel.split_sections(lines)
    if "Scoring Plan" in dupes or "Scoring Plan" not in sections:
        raise ConformanceError(
            f"[PHASE1-GRAMMAR: {path}: exactly one ## Scoring Plan required]"
        )
    if "Contract Paraphrase" in dupes or "Contract Paraphrase" \
            not in sections:
        raise ConformanceError(
            f"[PHASE1-GRAMMAR: {path}: exactly one ## Contract Paraphrase "
            "required]"
        )
    raw_tail = next(
        (line for line in reversed(text.splitlines())
         if line.strip()), "")
    fenced_tail = next(
        (line for line in reversed(lines) if line.strip()), "")
    if raw_tail.rstrip() != "[CONTRACT-ACKNOWLEDGED]" or \
            fenced_tail.rstrip() != "[CONTRACT-ACKNOWLEDGED]":
        raise ConformanceError(
            f"[PHASE1-GRAMMAR: {path}: final nonblank line must be "
            "[CONTRACT-ACKNOWLEDGED]]"
        )
    h2_titles = [line[3:].strip() for line in lines
                 if line.startswith("## ")]
    if h2_titles != ["Contract Paraphrase", "Scoring Plan"]:
        raise ConformanceError(
            f"[PHASE1-GRAMMAR: {path}: H2 sections must be exactly "
            "## Contract Paraphrase then ## Scoring Plan, found "
            f"{h2_titles!r}]"
        )
    dimensions = {d["id"]: d for d in contract["acceptance_dimensions"]}
    separator = re.compile(
        r"#{1,6}(\s|$)"
        r"|([-*_])(\s*\2){2,}$"
        r"|<!--.*-->$"
        r"|[-*+]$"
    )
    paragraphs, in_paragraph, in_comment = 0, False, False
    for line in sections["Contract Paraphrase"]:
        stripped = line.strip()
        if in_comment:
            if "-->" in stripped:
                in_comment = False
            in_paragraph = False
            continue
        if stripped.startswith("<!--") and "-->" not in stripped:
            in_comment = True
            in_paragraph = False
            continue
        if stripped and not separator.match(stripped):
            if not in_paragraph:
                paragraphs += 1
                in_paragraph = True
        else:
            in_paragraph = False
    minimum = contract.get("measurement_procedure", {}).get(
        "paraphrase_minimum_dimensions")
    required = len(dimensions) if minimum == "all" else (
        minimum if isinstance(minimum, int) else 0)
    if paragraphs < required:
        raise ConformanceError(
            f"[PHASE1-GRAMMAR: {path}: Contract Paraphrase has "
            f"{paragraphs} paragraph(s), fewer than the {required} "
            "required]"
        )
    eligible = {
        did for did, dim in dimensions.items()
        if role in dim["eligible_roles"]
    }
    subsections, subsection_dupes = panel.split_subsections(
        sections["Scoring Plan"]
    )
    if subsection_dupes:
        raise ConformanceError(
            f"[PHASE1-GRAMMAR: {path}: duplicate scoring-plan subsection: "
            f"{', '.join(sorted(subsection_dupes))}]"
        )
    commitments: dict[str, dict[str, str]] = {}
    warnings: list[str] = []
    for title, sublines in subsections.items():
        match = panel._DIM_H3_RE.fullmatch(title)
        if not match or match.group("dim") not in dimensions:
            raise ConformanceError(
                f"[PHASE1-GRAMMAR: {path}: invalid subsection '### {title}']"
            )
        did = match.group("dim")
        if did not in eligible:
            raise ConformanceError(
                f"[PHASE1-OUT-OF-ROLE: {path}: role {role} planned {did}]"
            )
        if match.group("name") != dimensions[did]["name"]:
            raise ConformanceError(
                f"[PHASE1-GRAMMAR: {path}: {did} name mismatch]"
            )
        fields = {
            field: _one_field(
                sublines,
                field,
                path,
                required=True,
                dimension_id=did,
            )
            for field in (
                "dimension_id", "what_to_look_for",
                "what_triggers_block", "what_triggers_warn",
            )
        }
        mandatory = dimensions[did]["priority"] == "mandatory"
        fields["what_triggers_fatal"] = _one_field(
            sublines,
            "what_triggers_fatal",
            path,
            required=mandatory,
            dimension_id=did,
        )
        if not mandatory and fields["what_triggers_fatal"] is not None:
            raise ConformanceError(
                f"[PHASE1-GRAMMAR: {path}: what_triggers_fatal is forbidden "
                f"on non-mandatory dimension {did}]"
            )
        if fields["dimension_id"] != did:
            raise ConformanceError(
                f"[PHASE1-GRAMMAR: {path}: heading {did} disagrees with "
                f"dimension_id={fields['dimension_id']}]"
            )
        triggers = [
            fields["what_triggers_block"],
            fields["what_triggers_warn"],
        ]
        if mandatory:
            triggers.append(fields["what_triggers_fatal"])
        if len({_normalise(value) for value in triggers}) != len(triggers):
            raise ConformanceError(
                f"[PHASE1-TRIGGER-COLLISION: {path}: {did} trigger "
                "commitments must be pairwise distinct]"
            )
        for field in (
            "what_triggers_block", "what_triggers_warn",
            "what_triggers_fatal",
        ):
            value = fields[field]
            if value is not None and len(value.split()) < 8:
                warnings.append(
                    f"[PHASE1-TRIGGER-SHORT: {path}: {did} {field} "
                    "has fewer than 8 words]"
                )
        commitments[did] = fields
    if set(commitments) != eligible:
        raise ConformanceError(
            f"[PHASE1-SCOPE: {path}: planned={sorted(commitments)}, "
            f"eligible={sorted(eligible)}]"
        )
    return PhaseOnePlan(commitments, warnings)


def _flatten_metadata_values(value) -> list[str]:
    if isinstance(value, dict):
        return [
            item
            for nested in value.values()
            for item in _flatten_metadata_values(nested)
        ]
    if isinstance(value, list):
        return [
            item
            for nested in value
            for item in _flatten_metadata_values(nested)
        ]
    if isinstance(value, (str, int, float, bool)):
        return [str(value)]
    return []


def validate_metadata_envelope(metadata) -> None:
    if not isinstance(metadata, dict) or set(metadata) != _METADATA_KEYS:
        actual = (
            sorted(metadata)
            if isinstance(metadata, dict)
            else type(metadata).__name__
        )
        raise panel.ContractError(
            "[METADATA-INVALID: expected exact title/field/word_count "
            f"envelope, got {actual}]"
        )
    if (
        not isinstance(metadata["title"], str)
        or not metadata["title"].strip()
        or not isinstance(metadata["field"], str)
        or not metadata["field"].strip()
        or isinstance(metadata["word_count"], bool)
        or not isinstance(metadata["word_count"], int)
        or metadata["word_count"] < 0
    ):
        raise panel.ContractError(
            "[METADATA-INVALID: title and field must be non-empty strings; "
            "word_count must be a non-negative integer]"
        )


def check_manuscript_leakage(
    phase1_text: str, manuscript_text: str, metadata: dict, contract: dict
) -> None:
    validate_metadata_envelope(metadata)
    phase1_norm = _normalise(phase1_text)
    words = _normalise(manuscript_text).split()
    exemption_haystacks = [
        _normalise(value) for value in _flatten_metadata_values(metadata)
    ]
    exemption_haystacks.append(_normalise(json.dumps(
        contract, ensure_ascii=False, sort_keys=True
    )))
    for index in range(max(0, len(words) - 11)):
        shingle = " ".join(words[index:index + 12])
        if shingle not in phase1_norm:
            continue
        if any(shingle in haystack for haystack in exemption_haystacks):
            continue
        raise ConformanceError(
            "[PHASE1-MANUSCRIPT-LEAK: 12-word manuscript shingle appears "
            "in Phase 1 outside metadata/contract exemptions]"
        )


def parse_dissent_dimensions(text: str) -> DissentParse:
    lines = panel.strip_fences(text)
    sections, dupes = panel.split_sections(lines)
    if "Scoring Plan Dissent" in dupes:
        raise ConformanceError(
            "[DISSENT-GRAMMAR: duplicate ## Scoring Plan Dissent]"
        )
    if "Scoring Plan Dissent" not in sections:
        return DissentParse(set(), [])
    body = sections["Scoring Plan Dissent"]
    span = _raw_dissent_span(text)
    raw_span = span.lines
    outstanding = Counter(span.hidden_by_comment)
    visible = []
    for line in body:
        if outstanding.get(line):
            outstanding[line] -= 1
            continue
        visible.append(line)
    parsed = Counter(
        line for line in visible
        if _DISSENT_DIM_RE.fullmatch(line)
        or _DISSENT_RATIONALE_RE.fullmatch(line)
    )
    dims = [match.group("dim") for line in visible
            if (match := _DISSENT_DIM_RE.fullmatch(line))]
    rationales = [
        match.group("text") for line in visible
        if (match := _DISSENT_RATIONALE_RE.fullmatch(line))
    ]
    hidden = Counter(
        candidate for candidate in raw_span
        if _is_dissent_field_shaped(candidate)
    )
    if span.raw_html:
        raise ConformanceError(
            "[DISSENT-RAW-HTML: raw HTML tags or delimiters are forbidden "
            "inside ## Scoring Plan Dissent; put markup mentions in inline "
            "code]"
        )
    if any(count > parsed[value] for value, count in hidden.items()):
        raise ConformanceError(
            "[DISSENT-HIDDEN: a canonical dissent field is hidden from the "
            "rendered card by comment markup; write dissent fields in the "
            "clear and mention comment syntax only in inline code]"
        )
    if any(
        _is_dissent_field_shaped(candidate) and candidate not in parsed
        for candidate in visible
    ):
        raise ConformanceError(
            "[DISSENT-GRAMMAR: dissent fields must be canonical unbulleted "
            "dimension_id: and rationale: lines]"
        )
    if not dims and not rationales:
        return DissentParse(
            set(), [_empty_dissent_section_diagnostic(raw_span)]
        )
    h2_positions = {
        match.group(1): index
        for index, line in enumerate(lines)
        if (match := panel._H2_RE.fullmatch(line))
    }
    if h2_positions["Scoring Plan Dissent"] > h2_positions.get(
        "Dimension Scores", -1
    ):
        raise ConformanceError(
            "[DISSENT-GRAMMAR: ## Scoring Plan Dissent must precede "
            "## Dimension Scores]"
        )
    if not dims:
        raise ConformanceError(
            "[DISSENT-GRAMMAR: dissent section must name dimension_id]"
        )
    if len(dims) != len(set(dims)):
        raise ConformanceError("[DISSENT-GRAMMAR: duplicate dimension_id]")
    if len(rationales) != len(dims):
        raise ConformanceError(
            "[DISSENT-GRAMMAR: each dissent requires one rationale: line]"
        )
    return DissentParse(set(dims), [])


def check_trigger_binding(
    report: panel.ReviewerReport,
    plan: PhaseOnePlan,
    dimensions: dict[str, dict],
    dissent: set[str],
) -> None:
    if len(dissent) >= 2:
        raise ConformanceError(
            f"[PROTOCOL-VIOLATION: multi_dissent=true, "
            f"dimensions={sorted(dissent)}]"
        )
    unknown = dissent - set(dimensions)
    if unknown:
        raise ConformanceError(
            f"[DISSENT-GRAMMAR: unknown dimensions {sorted(unknown)}]"
        )
    uncommitted = dissent - set(plan.commitments)
    if uncommitted:
        raise ConformanceError(
            f"[DISSENT-GRAMMAR: dissent dimensions were not committed by "
            f"this seat {sorted(uncommitted)}]"
        )
    for did, value in report.scores.items():
        eligible = report.role in dimensions[did]["eligible_roles"]
        needs_trigger = eligible and value.score in {"block", "warn"}
        if needs_trigger != bool(value.trigger):
            raise ConformanceError(
                f"[TRIGGER-GRAMMAR: {report.path}: {did} trigger is required "
                "iff an eligible dimension scores block or warn]"
            )
        if did in dissent:
            if value.block_class == "fatal":
                raise ConformanceError(
                    f"[DISSENT-FATALITY: {did} dissent may not mint fatality]"
                )
            continue
        if not value.trigger:
            continue
        if value.score == "warn":
            field = "what_triggers_warn"
        elif value.block_class == "fatal":
            field = "what_triggers_fatal"
        else:
            field = "what_triggers_block"
        committed = plan.commitments.get(did, {}).get(field)
        if not committed or _normalise(value.trigger) not in _normalise(committed):
            raise ConformanceError(
                f"[TRIGGER-DRIFT: {did} {field} does not contain emitted "
                "trigger text]"
            )
        matching_fields = {
            candidate
            for candidate in (
                "what_triggers_block", "what_triggers_warn",
                "what_triggers_fatal",
            )
            if plan.commitments.get(did, {}).get(candidate)
            and _normalise(value.trigger) in _normalise(
                plan.commitments[did][candidate]
            )
        }
        if matching_fields != {field}:
            raise ConformanceError(
                f"[TRIGGER-AMBIGUOUS: {did} emitted trigger matches "
                f"{sorted(matching_fields)}, expected only {field}]"
            )


def _validate_anchor(anchor: str, context: str) -> None:
    try:
        panel.validate_evidence_anchor(anchor, context)
    except panel.ReportError as exc:
        raise ConformanceError(str(exc)) from exc


def check_scoring_seat_anchors(report: panel.ReviewerReport) -> None:
    lines = panel.strip_fences(report.text)
    sections, dupes = panel.split_sections(lines)
    if "Review Body" in dupes or "Review Body" not in sections:
        raise ConformanceError(
            f"[REVIEW-BODY-MISSING: {report.path}]"
        )
    current_h2 = None
    for line in lines:
        if match := panel._H2_RE.fullmatch(line):
            current_h2 = match.group(1)
        elif _SEVERITY_DECL_RE.search(line) and current_h2 != "Review Body":
            raise ConformanceError(
                f"[FINDING-GRAMMAR: {report.path}: Severity outside "
                "## Review Body]"
            )
    review_lines = sections["Review Body"]
    blocks, subsection_dupes = panel.split_subsections(review_lines)
    if subsection_dupes:
        raise ConformanceError(
            f"[FINDING-GRAMMAR: {report.path}: duplicate finding heading]"
        )
    preamble = []
    for line in review_lines:
        if panel._H3_RE.fullmatch(line):
            break
        preamble.append(line)
    if any(_SEVERITY_DECL_RE.search(line) for line in preamble):
        raise ConformanceError(
            f"[FINDING-GRAMMAR: {report.path}: every finding with "
            "Severity must have its own ### finding heading]"
        )
    for title, block in blocks.items():
        severity_declarations = sum(
            len(_SEVERITY_DECL_RE.findall(line)) for line in block
        )
        severities = [
            match.group("severity") for line in block
            for match in _SEVERITY_RE.finditer(line)
        ]
        is_finding = _FINDING_H3_RE.fullmatch(title) is not None
        if severity_declarations and not is_finding:
            raise ConformanceError(
                f"[FINDING-GRAMMAR: {report.path}: every finding with "
                "Severity must have its own ### W<n>: <title> heading]"
            )
        if is_finding and any(panel._H4_RE.fullmatch(line) for line in block):
            raise ConformanceError(
                f"[FINDING-GRAMMAR: {report.path}: {title} may not nest "
                "a Severity finding under H4]"
            )
        if not is_finding:
            continue
        parseable_per_line = [
            sum(1 for _ in _SEVERITY_RE.finditer(line)) for line in block
        ]
        if (not severities or len(severities) != severity_declarations
                or any(count > 1 for count in parseable_per_line)):
            raise ConformanceError(
                f"[FINDING-GRAMMAR: {report.path}: {title} must contain "
                "exactly one parseable Severity declaration]"
            )
        severity_rank = {"Minor": 0, "Major": 1, "Critical": 2}
        if any(severity_rank[later] <= severity_rank[earlier]
               for earlier, later in zip(severities, severities[1:])):
            raise ConformanceError(
                f"[FINDING-GRAMMAR: {report.path}: {title}: multiple "
                "Severity declarations must form a strictly escalating "
                "self-correction chain]"
            )
        if len(severities) > 1:
            print(
                f"[SEVERITY-SUPERSEDED: {report.path}: {title}: "
                + " -> ".join(severities) + "]"
            )
        operative_severity = severities[-1]
        anchor_declarations = sum(
            len(_ANCHOR_DECL_RE.findall(line)) for line in block
        )
        anchors = [
            match.group("value") for line in block
            for match in _ANCHOR_RE.finditer(line)
        ]
        if operative_severity not in {"Critical", "Major"}:
            if anchor_declarations > 1 or len(anchors) != anchor_declarations:
                raise ConformanceError(
                    f"[FINDING-GRAMMAR: {report.path}: {title} may contain "
                    "at most one parseable Evidence Anchor declaration]"
                )
            if anchors:
                _validate_anchor(anchors[0], f"{report.path}:{title}")
            continue
        if len(anchors) != 1 or anchor_declarations != 1:
            raise ConformanceError(
                f"[ANCHOR-MISSING: {report.path}: {title} "
                f"{operative_severity} finding needs exactly one "
                "Evidence Anchor]"
            )
        _validate_anchor(anchors[0], f"{report.path}:{title}")


def check_da_anchors(report: panel.ReviewerReport) -> None:
    try:
        rows, major_anchors = panel.parse_da_tables(report.text, report.path)
    except panel.ReportError as exc:
        raise ConformanceError(str(exc)) from exc
    expected = [f"C{index}" for index in range(1, len(rows) + 1)]
    if list(rows) != expected:
        raise ConformanceError(
            f"[DA-CRITICAL-ID: {report.path}: IDs must be dense C1..Cn; "
            f"got={list(rows)}]"
        )
    for finding_id, anchor in rows.items():
        if not anchor:
            raise ConformanceError(
                f"[ANCHOR-MISSING: {report.path}: {finding_id}]"
            )
        _validate_anchor(anchor, f"{report.path}:{finding_id}")

    for anchor in major_anchors:
        if not anchor:
            raise ConformanceError(
                f"[ANCHOR-MISSING: {report.path}: DA MAJOR row]"
            )
        _validate_anchor(anchor, f"{report.path}:DA MAJOR")


def _one_receipt_field(
    lines: list[str], key: str, path: str, receipt_id: str, *, required: bool
) -> str | None:
    hits = [
        match.group("value")
        for line in lines
        if (match := _RECEIPT_FIELD_RES[key].fullmatch(line))
    ]
    expected = "exactly one" if required else "at most one"
    if (required and len(hits) != 1) or (not required and len(hits) > 1):
        raise ConformanceError(
            f"[RECEIPT-GRAMMAR: {path}: {receipt_id} expected {expected} "
            f"canonical {key}: line, found {len(hits)}]"
        )
    return hits[0] if hits else None


def _review_body_receipt_backrefs(
    report: panel.ReviewerReport,
) -> tuple[set[str], dict[str, list[str]]]:
    lines = panel.strip_fences(report.text)
    sections, _ = panel.split_sections(lines)
    review_lines = sections.get("Review Body", [])
    blocks, _ = panel.split_subsections(review_lines)
    finding_ids = {
        title.split(":", 1)[0]
        for title in blocks
        if _FINDING_H3_RE.fullmatch(title)
    }
    backrefs: dict[str, list[str]] = {}
    current = "(preamble)"
    inside = False
    inline_commented = False
    for line, fenced, hidden, code_indented in _lines_with_hidden_state(
        report.text
    ):
        if not fenced and (match := panel._H2_RE.fullmatch(line)):
            inside = match.group(1) == "Review Body"
            current = "(preamble)"
            inline_commented = False
            continue
        if not inside:
            continue
        parse_line = line
        if not fenced and not hidden and not code_indented:
            if (
                not line.strip(" \t")
                or _ATX_HEADING_RE.match(line)
            ):
                inline_commented = False
            else:
                code_blanked = _blank_code_spans(line)
                visible, hidden_segments, inline_commented = (
                    _strip_inline_comment_spans(
                        code_blanked, inline_commented
                    )
                )
                if visible != code_blanked:
                    if any(
                        _backref_declared_count(segment)
                        for segment in hidden_segments
                    ):
                        raise ConformanceError(
                            f"[RECEIPT-LINKAGE: {report.path}: an "
                            "Arithmetic Receipt back-reference "
                            "declaration sits inside a paragraph-"
                            "inline HTML comment span and does not "
                            "render; it is non-conforming]"
                        )
                    if not visible.strip(" \t"):
                        continue
                    parse_line = visible
        if fenced or hidden or code_indented:
            if _backref_declared_count(line):
                kind = (
                    "fenced" if fenced
                    else "commented-out" if hidden
                    else "indented-code"
                )
                raise ConformanceError(
                    f"[RECEIPT-LINKAGE: {report.path}: a {kind} Arithmetic "
                    "Receipt back-reference declaration does not render as "
                    "a field line and is non-conforming]"
                )
            continue
        if match := panel._H3_RE.fullmatch(line):
            title = match.group(1)
            current = (
                title.split(":", 1)[0]
                if _FINDING_H3_RE.fullmatch(title)
                else f"(non-finding: {title})"
            )
            continue
        display = _cell_split_form(parse_line)
        matches = list(_RECEIPT_BACKREF_RE.finditer(display))
        if _backref_declared_count(display) != len(matches):
            raise ConformanceError(
                f"[RECEIPT-LINKAGE: {report.path}: back-reference "
                f"declaration(s) on {line.strip()!r} do not all parse "
                "canonically — each value must be exactly "
                "**Arithmetic Receipt**: AR<n> with no trailing text]"
            )
        for match in matches:
            backrefs.setdefault(current, []).append(match.group("value"))
    return finding_ids, backrefs


_INDENTED_H2_RE = re.compile(r"^ {1,3}##\s+\S")
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")


def _receipt_section_view(
    text: str,
) -> tuple[list[tuple[str, bool]], list[str], bool]:
    h2_titles: list[str] = []
    section: list[tuple[str, bool, bool]] = []
    inside = False
    indented_h2_after = False
    for line, fenced, hidden, _ in _lines_with_hidden_state(text):
        if not fenced and (match := panel._H2_RE.fullmatch(line)):
            h2_titles.append(match.group(1))
            inside = match.group(1) == _RECEIPT_SECTION
            continue
        if inside:
            if not fenced and not hidden and _INDENTED_H2_RE.match(line):
                indented_h2_after = True
            section.append((line, hidden, fenced))
    return section, h2_titles, indented_h2_after


def check_methodology_receipts(report: panel.ReviewerReport) -> None:
    view, h2_titles, indented_h2_after = _receipt_section_view(report.text)
    occurrences = h2_titles.count(_RECEIPT_SECTION)
    if occurrences > 1:
        raise ConformanceError(
            f"[RECEIPT-GRAMMAR: {report.path}: duplicate "
            f"## {_RECEIPT_SECTION}]"
        )
    if occurrences == 0:
        raise ConformanceError(
            f"[RECEIPT-MISSING: {report.path}: methodology card requires "
            f"exactly one ## {_RECEIPT_SECTION} section]"
        )
    if h2_titles[-1] != _RECEIPT_SECTION or indented_h2_after:
        raise ConformanceError(
            f"[RECEIPT-GRAMMAR: {report.path}: ## {_RECEIPT_SECTION} must "
            "be the final section of the card]"
        )
    in_subsection = False
    for line, hidden, fenced in view:
        if not fenced and ("<!--" in line or "-->" in line):
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: HTML comment markup "
                f"{line.strip()!r} is not allowed in the receipt section]"
            )
        if panel._H3_RE.fullmatch(line):
            if hidden:
                raise ConformanceError(
                    f"[RECEIPT-GRAMMAR: {report.path}: receipt heading "
                    f"{line.strip()!r} is inside an HTML comment; the "
                    "rendered card does not show it]"
                )
            in_subsection = True
            continue
        canonical = bool(
            _RECEIPT_ATTESTATION_RE.fullmatch(line)
            or any(
                pattern.fullmatch(line)
                for pattern in _RECEIPT_FIELD_RES.values()
            )
        )
        if canonical:
            if hidden:
                raise ConformanceError(
                    f"[RECEIPT-GRAMMAR: {report.path}: receipt machine "
                    f"line {line.strip()!r} is inside an HTML comment; the "
                    "rendered card does not show it]"
                )
            if (
                not in_subsection
                and not _RECEIPT_ATTESTATION_RE.fullmatch(line)
            ):
                raise ConformanceError(
                    f"[RECEIPT-GRAMMAR: {report.path}: receipt machine "
                    f"line {line.strip()!r} sits outside every ### AR<n> "
                    "subsection; the enum and linkage gates never inspect "
                    "it there]"
                )
            continue
        if any(
            _is_receipt_field_shaped(candidate)
            for candidate in _receipt_shape_candidates(line)
        ):
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: receipt machine line "
                f"{line.strip()!r} is decorated or non-canonical; write "
                "plain unbulleted key: value text (tolerated: one "
                "leading list marker, balanced bold around the key)]"
            )
    body = [line for line, _, _ in view]
    attestations = [
        line for line in body if _RECEIPT_ATTESTATION_RE.fullmatch(line)
    ]
    subsections, sub_dupes = panel.split_subsections(body)
    if sub_dupes:
        raise ConformanceError(
            f"[RECEIPT-GRAMMAR: {report.path}: duplicate receipt heading(s) "
            f"{sorted(sub_dupes)}]"
        )
    for title in subsections:
        if not _RECEIPT_H3_RE.fullmatch(title):
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: invalid receipt "
                f"subsection '### {title}'; expected ### AR<n>]"
            )
    if not subsections:
        if len(attestations) != 1:
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: a receipt section with "
                "no ### AR<n> subsection requires exactly one "
                f"no_recomputable_statistics: line, found {len(attestations)}]"
            )
        print(_RECEIPT_ATTESTATION_ADVISORY)
        return
    if attestations:
        raise ConformanceError(
            f"[RECEIPT-GRAMMAR: {report.path}: no_recomputable_statistics: "
            "is forbidden when ### AR<n> receipts exist]"
        )
    expected_ids = [f"AR{index}" for index in range(1, len(subsections) + 1)]
    if list(subsections) != expected_ids:
        raise ConformanceError(
            f"[RECEIPT-GRAMMAR: {report.path}: receipt IDs must be dense "
            f"AR1..ARn in order; got={list(subsections)}]"
        )
    finding_ids, backrefs = _review_body_receipt_backrefs(report)
    mismatch_refs: dict[str, str] = {}
    for receipt_id, sublines in subsections.items():
        procedure = _one_receipt_field(
            sublines, "procedure_id", report.path, receipt_id, required=True
        )
        if procedure not in _RECEIPT_PROCEDURES:
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: {receipt_id} "
                f"procedure_id '{procedure}' is not a bounded procedure]"
            )
        anchor = _one_receipt_field(
            sublines, "evidence_anchor", report.path, receipt_id,
            required=True,
        )
        _validate_anchor(anchor, f"{report.path}:{receipt_id}")
        for key in (
            "reported_inputs", "assumptions", "derivation",
            "comparison_rule",
        ):
            _one_receipt_field(
                sublines, key, report.path, receipt_id, required=True
            )
        derived = _one_receipt_field(
            sublines, "derived_value_or_range", report.path, receipt_id,
            required=True,
        )
        status = _one_receipt_field(
            sublines, "status", report.path, receipt_id, required=True
        )
        if status not in _RECEIPT_STATUSES:
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: {receipt_id} status "
                f"'{status}' is not in the closed status enum]"
            )
        reason = _one_receipt_field(
            sublines, "not_computable_reason", report.path, receipt_id,
            required=(status == "not_computable"),
        )
        if status != "not_computable" and reason is not None:
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: {receipt_id} "
                "not_computable_reason is forbidden unless status is "
                "not_computable]"
            )
        if reason is not None and reason not in _NOT_COMPUTABLE_REASONS:
            raise ConformanceError(
                f"[RECEIPT-GRAMMAR: {report.path}: {receipt_id} "
                f"not_computable_reason '{reason}' is not in the closed v1 "
                "enum]"
            )
        tail = None
        for key, procedures in _PROCEDURE_FIELD_OWNERS.items():
            if procedure in procedures:
                required = (
                    key in _ALWAYS_REQUIRED_PROCEDURE_FIELDS
                    or status in _RECEIPT_VERDICT_STATUSES
                )
                value = _one_receipt_field(
                    sublines, key, report.path, receipt_id, required=required
                )
                if key == "tail_convention":
                    tail = value
            else:
                if _one_receipt_field(
                    sublines, key, report.path, receipt_id, required=False
                ) is not None:
                    raise ConformanceError(
                        f"[RECEIPT-GRAMMAR: {report.path}: {receipt_id} "
                        f"{key} is forbidden for procedure {procedure}]"
                    )
        if procedure == "p_from_test_statistic":
            if tail is not None and tail not in _TAIL_CONVENTIONS:
                raise ConformanceError(
                    f"[RECEIPT-GRAMMAR: {report.path}: {receipt_id} "
                    f"tail_convention '{tail}' is not in the closed enum]"
                )
            if tail == "unstated" and status in _RECEIPT_VERDICT_STATUSES:
                derived_fold = unicodedata.normalize(
                    "NFKC", derived
                ).casefold()
                if not all(
                    _tail_value_shown(derived_fold, label_re)
                    for label_re in _TAIL_LABEL_RES.values()
                ):
                    raise ConformanceError(
                        f"[RECEIPT-TAILS: {report.path}: {receipt_id} "
                        "unstated tail requires derived_value_or_range to "
                        "show BOTH labeled VALUES — each of the two-tailed "
                        "and one-tailed labels sharing its own ;-segment "
                        "with its derived number, either order]"
                    )
        finding_ref = _one_receipt_field(
            sublines, "finding_ref", report.path, receipt_id,
            required=(status == "mismatch"),
        )
        if status != "mismatch":
            if finding_ref is not None:
                raise ConformanceError(
                    f"[RECEIPT-LINKAGE: {report.path}: {receipt_id} "
                    "finding_ref is forbidden unless status is mismatch]"
                )
            continue
        if not _FINDING_REF_VALUE_RE.fullmatch(finding_ref):
            raise ConformanceError(
                f"[RECEIPT-LINKAGE: {report.path}: {receipt_id} finding_ref "
                f"'{finding_ref}' must name one W<n> weakness]"
            )
        if finding_ref not in finding_ids:
            raise ConformanceError(
                f"[RECEIPT-LINKAGE: {report.path}: {receipt_id} finding_ref "
                f"{finding_ref} has no matching ### {finding_ref} weakness "
                "in ## Review Body]"
            )
        if finding_ref in mismatch_refs:
            raise ConformanceError(
                f"[RECEIPT-LINKAGE: {report.path}: {finding_ref} is claimed "
                f"by both {mismatch_refs[finding_ref]} and {receipt_id}; "
                "no two receipts share a finding_ref]"
            )
        mismatch_refs[finding_ref] = receipt_id
    for finding_id, receipt_id in mismatch_refs.items():
        if backrefs.get(finding_id) != [receipt_id]:
            raise ConformanceError(
                f"[RECEIPT-LINKAGE: {report.path}: weakness {finding_id} "
                "must carry exactly one **Arithmetic Receipt**: "
                f"{receipt_id} back-reference, found "
                f"{backrefs.get(finding_id, [])}]"
            )
    for location, values in backrefs.items():
        for value in values:
            if mismatch_refs.get(location) != value:
                raise ConformanceError(
                    f"[RECEIPT-LINKAGE: {report.path}: back-reference "
                    f"{value} in {location} does not correspond to a "
                    "mismatch receipt naming that weakness]"
                )


def check_recompute_extraction(path: str, text: str) -> None:
    lines = panel.strip_fences(text)
    sections, dupes = panel.split_sections(lines)
    if recompute.EXTRACTION_SECTION in dupes:
        raise ConformanceError(
            f"[EXTRACTION-GRAMMAR: {path}: duplicate "
            f"## {recompute.EXTRACTION_SECTION}]"
        )
    if recompute.EXTRACTION_SECTION not in sections:
        raise ConformanceError(
            f"[EXTRACTION-GRAMMAR: {path}: exactly one "
            f"## {recompute.EXTRACTION_SECTION} section is required]"
        )
    extra = [
        title for title in list(sections) + list(dupes)
        if title != recompute.EXTRACTION_SECTION
    ]
    if extra:
        raise ConformanceError(
            f"[EXTRACTION-GRAMMAR: {path}: the response may carry no "
            f"section other than ## {recompute.EXTRACTION_SECTION}; "
            f"found {extra}]"
        )
    preamble = []
    for line in lines:
        if panel._H2_RE.fullmatch(line):
            break
        preamble.append(line)
    if any(line.strip() for line in preamble):
        raise ConformanceError(
            f"[EXTRACTION-GRAMMAR: {path}: no content is allowed before "
            f"## {recompute.EXTRACTION_SECTION}]"
        )
    try:
        extraction = recompute.parse_extraction(text)
    except recompute.ExtractionError as exc:
        raise ConformanceError(
            f"[EXTRACTION-GRAMMAR: {path}: {exc}]"
        ) from exc
    for request in extraction.requests:
        _validate_anchor(
            request["evidence_anchor"], f"{path}:{request.rr_id}"
        )
    if extraction.attestation is not None:
        print(_RECEIPT_ATTESTATION_ADVISORY)


def check_injected_receipts(
    report: panel.ReviewerReport, injected_text: str
) -> None:
    injected_lines = [
        line.rstrip("\r") for line in injected_text.split("\n")
    ]
    heading = f"## {recompute.RECEIPT_SECTION}"
    if not injected_lines or injected_lines[0] != heading:
        raise panel.ContractError(
            f"[INJECTED-RECEIPTS-INVALID: the injected file must begin "
            f"with {heading!r}]"
        )
    expected = [line for line in injected_lines[1:] if line.strip()]
    view, _, _ = _receipt_section_view(report.text)
    plain_finding_ref = re.compile(r"^finding_ref: W[1-9]\d*$")
    actual = [
        line for line, _, _ in view
        if line.strip() and not plain_finding_ref.fullmatch(line)
    ]
    if actual != expected:
        divergence = next(
            (
                f"card={card!r} vs injected={wanted!r}"
                for card, wanted in zip(actual, expected)
                if card != wanted
            ),
            f"card has {len(actual)} content lines, injected has "
            f"{len(expected)}",
        )
        raise ConformanceError(
            f"[RECEIPT-IDENTITY: {report.path}: the ## "
            f"{recompute.RECEIPT_SECTION} section must reproduce the "
            "dispatcher-computed receipts verbatim, adding only "
            f"finding_ref: lines on mismatch receipts; first divergence: "
            f"{divergence}]"
        )


def check_receipt_section_forbidden(report: panel.ReviewerReport) -> None:
    lines = panel.strip_fences(report.text)
    sections, dupes = panel.split_sections(lines)
    if _RECEIPT_SECTION in sections or _RECEIPT_SECTION in dupes:
        raise ConformanceError(
            f"[RECEIPT-SECTION-FORBIDDEN: {report.path}: role "
            f"{report.role} may not emit ## {_RECEIPT_SECTION}; the #610 "
            "receipt gate is methodology-only]"
        )


def _parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", required=True, type=Path)
    parser.add_argument("--role", required=True)
    parser.add_argument("--phase1", required=True, type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--phase2", type=Path)
    stage.add_argument("--phase1-only", action="store_true")
    stage.add_argument("--extraction", type=Path)
    parser.add_argument("--injected-receipts", type=Path)
    parser.add_argument("--manuscript", required=True, type=Path)
    parser.add_argument("--metadata", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.injected_receipts is not None and args.phase2 is None:
        parser.error("--injected-receipts requires --phase2")
    return args


def main(argv=None) -> int:
    args = _parse_args(argv)
    try:
        contract, _ = panel.load_contract(args.contract)
        if args.role not in panel.ROLE_SETS[contract["mode"]]:
            raise panel.ContractError(
                f"[ROLE-BINDING: --role {args.role} is invalid for "
                f"{contract['mode']}]"
            )
        phase1_text = panel._read_text(args.phase1)
        phase2_text = (
            panel._read_text(args.phase2) if args.phase2 is not None
            else None
        )
        manuscript_text = panel._read_text(args.manuscript)
        try:
            metadata = json.loads(panel._read_text(args.metadata))
        except json.JSONDecodeError as exc:
            raise panel.ContractError(
                f"[METADATA-INVALID: {args.metadata}: {exc}]"
            ) from exc
        if args.phase1_only:
            check_manuscript_leakage(
                phase1_text, manuscript_text, metadata, contract
            )
        plan = parse_phase1(str(args.phase1), phase1_text, contract, args.role)
        for warning in plan.warnings:
            print(warning)
        if args.phase1_only:
            print("PHASE1-CONFORMANCE: PASS")
            return EXIT_PASS
        if args.extraction is not None:
            if args.role != "methodology":
                raise panel.ContractError(
                    f"[ROLE-BINDING: --extraction is methodology-only, "
                    f"dispatched as {args.role}]"
                )
            check_manuscript_leakage(
                phase1_text, manuscript_text, metadata, contract
            )
            check_recompute_extraction(
                str(args.extraction), panel._read_text(args.extraction)
            )
            print("EXTRACTION-CONFORMANCE: PASS")
            return EXIT_PASS
        report = panel.parse_report(
            str(args.phase2), phase2_text, contract
        )
        if report.role != args.role:
            raise ConformanceError(
                f"[ROLE-BINDING: report declares {report.role}, dispatched "
                f"as {args.role}]"
            )
        check_manuscript_leakage(
            phase1_text, manuscript_text, metadata, contract
        )
        dissent = parse_dissent_dimensions(phase2_text)
        for diagnostic in dissent.diagnostics:
            print(diagnostic)
        dimensions = {
            dim["id"]: dim for dim in contract["acceptance_dimensions"]
        }
        check_trigger_binding(report, plan, dimensions, dissent.dimensions)
        if report.role == "da":
            check_da_anchors(report)
        else:
            check_scoring_seat_anchors(report)
        if report.role == "methodology":
            check_methodology_receipts(report)
            if args.injected_receipts is not None:
                check_injected_receipts(
                    report, panel._read_text(args.injected_receipts)
                )
                print("RECEIPT-IDENTITY: PASS")
        else:
            if args.injected_receipts is not None:
                raise panel.ContractError(
                    f"[ROLE-BINDING: --injected-receipts is "
                    f"methodology-only, dispatched as {args.role}]"
                )
            check_receipt_section_forbidden(report)
    except panel.ContractError as exc:
        print(exc)
        return EXIT_CONTRACT
    except (panel.ReportError, ConformanceError) as exc:
        print(exc)
        return EXIT_CONFORMANCE
    print("PHASE-CONFORMANCE: PASS")
    return EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
