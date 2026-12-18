#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field

OPEN_FENCE = "[CROSS-MODEL-HANDOFF v1]"
CLOSE_FENCE = "[/CROSS-MODEL-HANDOFF]"
_ANY_OPEN_FENCE_RE = re.compile(r"^\[CROSS-MODEL-HANDOFF\b.*\]$")

CHECKPOINT_KINDS = {
    "design_freeze": (
        "enum_comparison",
        ("sound", "revise_before_freeze", "fundamental_concern"),
    ),
    "editorial_decision": (
        "enum_comparison",
        ("accept", "minor_revision", "major_revision", "reject"),
    ),
    "da_critique": ("full_return", None),
}
EXPECTED_OWNERS = {
    "design_freeze": "research_architect_agent",
    "editorial_decision": "editorial_synthesizer_agent",
    "da_critique": "devils_advocate_reviewer_agent",
}
EXPECTED_RESULTS = ("enum_comparison", "full_return")
CONFIDENCE_VALUES = ("low", "medium", "high")
MAX_DRIVERS = 3

AGREEMENT_FILL = "agreement_fill_no_reinvoke"
DIVERGENCE_REINVOKE = "divergence_reinvoke_owner"
FULL_RETURN_REINVOKE = "full_return_reinvoke_owner"
UNAVAILABLE = "unavailable"


class HandoffError(ValueError):
    pass


@dataclass
class Handoff:
    checkpoint_kind: str
    owner_agent: str
    correlation_id: str
    expected_result: str
    payload: str
    decision_enum: tuple[str, ...] | None = None
    owner_decision: dict | None = None


@dataclass
class Routing:
    outcome: str
    error: str | None = None
    return_context: dict = field(default_factory=dict)


_HEADER_RE = re.compile(r"^([a-z_]+):[ \t]*(.*)$")
_REQUIRED_HEADERS = ("checkpoint_kind", "owner_agent", "correlation_id", "expected_result")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _reject_constant(name: str):
    raise ValueError(f"non-standard JSON constant {name!r}")


def _loads_strict(raw: str):
    return json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_constant,
    )


def _is_blank(text: str) -> bool:
    return not "".join(
        c for c in text if unicodedata.category(c) != "Cf"
    ).strip()


def _fold_for_detection(line: str) -> str:
    return "".join(c for c in line if unicodedata.category(c) != "Cf").strip()


def _is_fence_shaped(line: str) -> bool:
    folded = _fold_for_detection(line)
    return bool(_ANY_OPEN_FENCE_RE.match(folded)) or folded == CLOSE_FENCE


def extract_handoff_block(text: str) -> str | None:
    lines = text.splitlines()
    opens = [i for i, l in enumerate(lines) if _ANY_OPEN_FENCE_RE.match(_fold_for_detection(l))]
    closes = [i for i, l in enumerate(lines) if _fold_for_detection(l) == CLOSE_FENCE]
    if not opens and not closes:
        return None
    if len(opens) > 1 or len(closes) > 1:
        raise HandoffError(
            "malformed_handoff: ambiguous fences — exactly one envelope per "
            "output, and the payload must not contain a fence-shaped line"
        )
    if not opens:
        raise HandoffError("malformed_handoff: closing fence without opening fence")
    start = opens[0]
    if lines[start] != OPEN_FENCE:
        raise HandoffError(
            f"malformed_handoff: fence {lines[start]!r} is not the exact "
            f"column-0 {OPEN_FENCE!r} (indented or unknown-version fences "
            f"are rejected, never transported)"
        )
    if not closes or closes[0] < start:
        raise HandoffError("malformed_handoff: opening fence without closing fence")
    if lines[closes[0]] != CLOSE_FENCE:
        raise HandoffError("malformed_handoff: closing fence must sit at column 0")
    return "\n".join(lines[start : closes[0] + 1])


def parse_handoff(block: str) -> Handoff:
    lines = block.splitlines()
    if not lines or lines[0] != OPEN_FENCE:
        raise HandoffError("malformed_handoff: missing or unknown version fence")
    if lines[-1] != CLOSE_FENCE:
        raise HandoffError("malformed_handoff: missing closing fence")

    headers: dict[str, str] = {}
    payload_lines: list[str] | None = None
    for raw in lines[1:-1]:
        if _is_fence_shaped(raw):
            raise HandoffError(
                "malformed_handoff: fence-shaped line inside the envelope "
                "(the payload must not contain a fence-shaped line)"
            )
        if payload_lines is not None:
            payload_lines.append(raw)
            continue
        if raw.strip() == "payload:":
            payload_lines = []
            continue
        if not raw.strip():
            continue
        m = _HEADER_RE.match(raw)
        if not m:
            raise HandoffError(f"malformed_handoff: unparseable header line {raw!r}")
        key, value = m.group(1), m.group(2).strip()
        if key in headers:
            raise HandoffError(f"malformed_handoff: duplicate header {key!r}")
        headers[key] = value

    for key in _REQUIRED_HEADERS:
        if key not in headers or _is_blank(headers[key]):
            raise HandoffError(f"malformed_handoff: missing header {key!r}")
    unknown = set(headers) - set(_REQUIRED_HEADERS) - {"owner_decision"}
    if unknown:
        raise HandoffError(f"malformed_handoff: unknown header(s) {sorted(unknown)}")
    if payload_lines is None or _is_blank("\n".join(payload_lines)):
        raise HandoffError("malformed_handoff: missing payload")

    kind = headers["checkpoint_kind"]
    if kind not in CHECKPOINT_KINDS:
        raise HandoffError(f"malformed_handoff: unknown checkpoint_kind {kind!r}")
    expected, enum = CHECKPOINT_KINDS[kind]
    if headers["expected_result"] != expected:
        raise HandoffError(
            f"malformed_handoff: checkpoint_kind {kind!r} requires "
            f"expected_result {expected!r}, got {headers['expected_result']!r}"
        )
    if headers["owner_agent"] != EXPECTED_OWNERS[kind]:
        raise HandoffError(
            f"malformed_handoff: checkpoint_kind {kind!r} is owned by "
            f"{EXPECTED_OWNERS[kind]!r}, not {headers['owner_agent']!r}"
        )

    owner_decision = None
    if expected == "full_return" and "owner_decision" in headers:
        raise HandoffError(
            "malformed_handoff: owner_decision is REQUIRED iff enum_comparison "
            "— a full_return envelope must not carry one"
        )
    if expected == "enum_comparison":
        raw_decision = headers.get("owner_decision", "")
        if not raw_decision:
            raise HandoffError("malformed_handoff: enum_comparison requires owner_decision")
        try:
            owner_decision = _loads_strict(raw_decision)
        except (json.JSONDecodeError, RecursionError, ValueError) as exc:
            raise HandoffError(f"malformed_handoff: owner_decision is not JSON ({type(exc).__name__})") from exc
        try:
            _validate_structured_decision(owner_decision, enum, who="owner_decision")
        except HandoffError as exc:
            raise HandoffError(str(exc).replace("malformed_result", "malformed_handoff", 1)) from exc

    return Handoff(
        checkpoint_kind=kind,
        owner_agent=headers["owner_agent"],
        correlation_id=headers["correlation_id"],
        expected_result=expected,
        payload="\n".join(payload_lines),
        decision_enum=enum,
        owner_decision=owner_decision,
    )


def _validate_structured_decision(obj: object, enum: tuple[str, ...], who: str) -> dict:
    if not isinstance(obj, dict):
        raise HandoffError(f"malformed_result: {who} is not an object")
    decision = obj.get("decision")
    if decision not in enum:
        raise HandoffError(f"malformed_result: {who} decision {decision!r} not in {enum}")
    drivers = obj.get("drivers")
    if (
        not isinstance(drivers, list)
        or len(drivers) > MAX_DRIVERS
        or not all(isinstance(d, str) for d in drivers)
    ):
        raise HandoffError(
            f"malformed_result: {who} drivers must be a list of <= {MAX_DRIVERS} strings"
        )
    confidence = obj.get("confidence")
    if confidence not in CONFIDENCE_VALUES:
        raise HandoffError(f"malformed_result: {who} confidence {confidence!r} invalid")
    return obj


def route_result(handoff: Handoff, transport_ok: bool, raw_result: str | None) -> Routing:
    if not transport_ok or raw_result is None or _is_blank(raw_result):
        return Routing(UNAVAILABLE, error="transport_failure")

    if handoff.expected_result == "full_return":
        return Routing(
            FULL_RETURN_REINVOKE,
            return_context={
                "correlation_id": handoff.correlation_id,
                "owner_agent": handoff.owner_agent,
                "cross_model_response": raw_result,
            },
        )

    try:
        result = _loads_strict(raw_result)
        _validate_structured_decision(result, handoff.decision_enum or (), who="cross_model_result")
    except (HandoffError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        return Routing(UNAVAILABLE, error=f"malformed_result: {type(exc).__name__}: {exc}")

    assert handoff.owner_decision is not None
    if result["decision"] == handoff.owner_decision["decision"]:
        return Routing(AGREEMENT_FILL)
    return Routing(
        DIVERGENCE_REINVOKE,
        return_context={
            "correlation_id": handoff.correlation_id,
            "owner_agent": handoff.owner_agent,
            "owner_decision": handoff.owner_decision,
            "cross_model_decision": result,
            "original_payload": handoff.payload,
        },
    )
