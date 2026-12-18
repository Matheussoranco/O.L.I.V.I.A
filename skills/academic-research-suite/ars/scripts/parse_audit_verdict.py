#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Optional


GENERATED_BY = "scripts/run_codex_audit.sh"
GENERATOR_VERSION = "1.0.0"

RUN_ID_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}Z-[0-9a-f]{4}$"
)

_THREAD_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)

VALID_DIMENSIONS = {"3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "4(f)"}



def load_events(jsonl_path: str) -> list[dict]:
    if not os.path.exists(jsonl_path):
        raise ParseError(f"jsonl file not found: {jsonl_path}")
    with open(jsonl_path, encoding="utf-8") as fh:
        raw = fh.read().strip()
    if not raw:
        raise ParseError(f"jsonl file is empty: {jsonl_path}")

    events: list[dict] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON at row {lineno}: {exc}") from exc
        if not isinstance(row, dict):
            raise ParseError(
                f"jsonl row {lineno} is not an object: {type(row).__name__}"
            )
        events.append(row)
    return events


def validate_stream_shape(events: list[dict]) -> None:
    if not events:
        raise ParseError("stream is empty")

    thread_started_count = sum(1 for ev in events if ev.get("type") == "thread.started")
    if thread_started_count == 0:
        raise ParseError(
            f"stream missing thread.started event (got first: {events[0].get('type')!r})"
        )
    if thread_started_count > 1:
        raise ParseError(
            f"stream has {thread_started_count} thread.started events; expected exactly 1"
        )

    if events[0].get("type") != "thread.started":
        raise ParseError(
            f"stream first event is not thread.started (got: {events[0].get('type')!r})"
        )

    if len(events) < 2 or events[1].get("type") != "turn.started":
        got = events[1].get("type") if len(events) >= 2 else "(stream too short)"
        raise ParseError(
            f"stream second event is not turn.started (got: {got!r})"
        )

    if any(ev.get("type") == "error" for ev in events):
        raise ParseError("stream contains error event (codex was killed or errored mid-run)")

    first_turn_completed_idx = -1
    for idx, ev in enumerate(events):
        if ev.get("type") == "turn.completed":
            first_turn_completed_idx = idx
            break

    last_agent_msg_idx = -1
    for idx, ev in enumerate(events):
        ev_type = ev.get("type")
        if ev_type not in ("item.completed", "item.started"):
            continue
        item = ev.get("item")
        if not isinstance(item, dict):
            raise ParseError(
                f"event {idx} ({ev_type}) has malformed item field: "
                f"{type(item).__name__}"
            )
        item_id = item.get("id")
        item_type = item.get("type")
        if not isinstance(item_id, str) or not item_id:
            raise ParseError(
                f"event {idx} ({ev_type}) item.id is not a non-empty string: {item_id!r}"
            )
        if not isinstance(item_type, str) or not item_type:
            raise ParseError(
                f"event {idx} ({ev_type}) item.type is not a non-empty string: {item_type!r}"
            )
        if ev_type == "item.completed" and item_type == "agent_message":
            last_agent_msg_idx = idx

    if last_agent_msg_idx == -1:
        raise ParseError("no agent_message in stream")

    if first_turn_completed_idx == -1:
        raise ParseError(
            "stream missing turn.completed event (codex was killed mid-run)"
        )
    if first_turn_completed_idx < last_agent_msg_idx:
        raise ParseError(
            "turn.completed appears before last agent_message "
            "(stream truncated or forged; first turn.completed must follow all agent messages)"
        )

    trailing = events[first_turn_completed_idx + 1:]
    if trailing:
        trailing_types = [ev.get("type") for ev in trailing]
        raise ParseError(
            f"unexpected event(s) after turn.completed: {trailing_types!r} "
            f"(stream must end at first turn.completed per §3.3)"
        )

    thread_id = events[0].get("thread_id")
    if not isinstance(thread_id, str):
        raise ParseError(
            f"thread.started.thread_id is not a string: {type(thread_id).__name__}"
        )
    if not _THREAD_ID_RE.match(thread_id):
        raise ParseError(
            f"thread.started.thread_id is not canonical UUID: {thread_id!r}"
        )

    turn_completed = events[first_turn_completed_idx]
    usage = turn_completed.get("usage")
    if not isinstance(usage, dict):
        raise ParseError(
            f"turn.completed.usage is not an object: {type(usage).__name__}"
        )
    _USAGE_FIELDS = (
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "reasoning_output_tokens",
    )
    for fld in _USAGE_FIELDS:
        if fld not in usage:
            raise ParseError(f"turn.completed.usage missing field: {fld!r}")
        if not isinstance(usage[fld], int) or isinstance(usage[fld], bool):
            raise ParseError(
                f"turn.completed.usage.{fld} is not int: {usage[fld]!r}"
            )
        if usage[fld] < 0:
            raise ParseError(
                f"turn.completed.usage.{fld} is negative: {usage[fld]}"
            )

    if usage["input_tokens"] <= 0:
        raise ParseError(
            f"turn.completed.usage.input_tokens is {usage['input_tokens']} "
            "(real codex runs always consume input tokens; zero indicates forgery)"
        )


def extract_verdict_text(events: list[dict]) -> str:
    agent_messages: list[dict] = []
    for idx, row in enumerate(events):
        if row.get("type") != "item.completed":
            continue
        item = row.get("item")
        if not isinstance(item, dict):
            raise ParseError(
                f"event {idx} (item.completed) has malformed item field: "
                f"{type(item).__name__}"
            )
        if item.get("type") != "agent_message":
            continue
        agent_messages.append(row)
    if not agent_messages:
        raise ParseError("no agent_message in stream")
    last_item = agent_messages[-1].get("item", {})
    verdict_text = last_item.get("text")
    if not isinstance(verdict_text, str) or not verdict_text:
        raise ParseError(
            f"agent_message.item.text is not a non-empty string: "
            f"{type(verdict_text).__name__}"
        )
    return verdict_text




_SUMMARY_A = re.compile(
    r"^\s*Round\s+(\d+)\s*:\s*P1[×x×](\d+)\s*/\s*P2[×x×](\d+)\s*/\s*P3[×x×](\d+)"
    r"\s*\((\d+)\s*total\)\s*$",
    re.IGNORECASE | re.MULTILINE,
)

_SUMMARY_B = re.compile(
    r"^\s*Round\s+(\d+)\s*:\s*0\s+findings\s+of\s+any\s+severity[.,]?\s*Convergence\s+reached.*$",
    re.IGNORECASE | re.MULTILINE,
)


_FINDING_HEADER = re.compile(
    r"^\s*\d+\.\s+"
    r"\*{0,2}(F-[0-9]{3,})\*{0,2}"
    r"\s+"
    r"(P[123])"
    r"\s+"
    r"(?:§)?(3\.[1-7]|4\(f\))"
    r"\s+"
    r"([^\s:]+)"
    r":([0-9]+)"
    r"\s*[-—–]+\s*"
    r"(.+)",
    re.IGNORECASE,
)

_FIX_SEPARATOR = re.compile(r"\.\s*Fix\s*:\s*", re.IGNORECASE)


def _parse_dimension(raw: str) -> str:
    d = raw.lstrip("§").strip()
    if d in VALID_DIMENSIONS:
        return d
    raise ParseError(f"malformed finding entry: unknown dimension '{raw}'")


def _parse_finding_line(line: str) -> Optional[dict]:
    m = _FINDING_HEADER.match(line)
    if not m:
        return None

    finding_id, severity, dimension_raw, file_path, line_num, tail = m.groups()
    finding_id = finding_id.upper()
    severity = severity.upper()
    dimension = _parse_dimension(dimension_raw)
    line_int = int(line_num)

    fix_parts = _FIX_SEPARATOR.split(tail, maxsplit=1)
    if len(fix_parts) == 2:
        description = fix_parts[0].strip().rstrip(".")
        suggested_fix = fix_parts[1].strip().rstrip(".")
    else:
        raise ParseError(
            f"malformed finding entry: no 'Fix:' separator in line: {line!r}"
        )

    if not description:
        raise ParseError(f"malformed finding entry: empty description for {finding_id}")
    if not suggested_fix:
        raise ParseError(
            f"malformed finding entry: empty suggested_fix for {finding_id}"
        )

    return {
        "id": finding_id,
        "severity": severity,
        "dimension": dimension,
        "file": file_path,
        "line": line_int,
        "description": description,
        "suggested_fix": suggested_fix,
    }


def parse_section6(
    text: str,
    current_round: Optional[int] = None,
) -> tuple[dict, list[dict]]:
    lines = text.splitlines()


    summary_counts: Optional[tuple[int, int, int]] = None
    _authoritative_summary_line: Optional[str] = None

    for line in lines:
        mb = _SUMMARY_B.search(line)
        if mb:
            r = int(mb.group(1))
            if current_round is None or r == current_round:
                summary_counts = (0, 0, 0)
                _authoritative_summary_line = line.strip()
                if current_round is not None:
                    break
            continue

        ma = _SUMMARY_A.search(line)
        if ma:
            r, n1, n2, n3 = (
                int(ma.group(1)),
                int(ma.group(2)),
                int(ma.group(3)),
                int(ma.group(4)),
            )
            if current_round is None or r == current_round:
                total_group = ma.group(5)
                if total_group is not None:
                    total_claimed = int(total_group)
                    total_computed = n1 + n2 + n3
                    if total_claimed != total_computed:
                        raise ParseError(
                            f"summary line total {total_claimed} disagrees with "
                            f"bucket sum {total_computed} (P1×{n1}+P2×{n2}+P3×{n3})"
                        )
                summary_counts = (n1, n2, n3)
                _authoritative_summary_line = line.strip()
                if current_round is not None:
                    break

    if summary_counts is None:
        raise ParseError("no parseable Section 6 summary")

    non_empty_lines = [ln.strip() for ln in lines if ln.strip()]
    if non_empty_lines and _authoritative_summary_line is not None:
        last_nonempty = non_empty_lines[-1]
        if _authoritative_summary_line not in last_nonempty and last_nonempty not in _authoritative_summary_line:
            raise ParseError(
                "summary line is not the last non-empty line of the verdict text "
                "(found interior summary; expected it at the end per audit template Section 6)"
            )

    findings: list[dict] = []
    for line in lines:
        if _SUMMARY_A.search(line) or _SUMMARY_B.search(line):
            continue
        result = _parse_finding_line(line)
        if result is not None:
            findings.append(result)

    p1_exp, p2_exp, p3_exp = summary_counts
    p1_got = sum(1 for f in findings if f["severity"] == "P1")
    p2_got = sum(1 for f in findings if f["severity"] == "P2")
    p3_got = sum(1 for f in findings if f["severity"] == "P3")

    if (p1_got, p2_got, p3_got) != (p1_exp, p2_exp, p3_exp):
        raise ParseError(
            f"finding_counts disagrees with findings[] "
            f"(summary: P1×{p1_exp}/P2×{p2_exp}/P3×{p3_exp}, "
            f"parsed: P1×{p1_got}/P2×{p2_got}/P3×{p3_got})"
        )

    finding_counts = {"p1": p1_exp, "p2": p2_exp, "p3": p3_exp}
    return finding_counts, findings




def classify_status(finding_counts: dict) -> str:
    p1, p2, p3 = finding_counts["p1"], finding_counts["p2"], finding_counts["p3"]
    if p1 == 0 and p2 == 0 and p3 == 0:
        return "PASS"
    if p1 == 0 and p2 == 0 and 1 <= p3 <= 3:
        return "MINOR"
    return "MATERIAL"




def _yaml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def render_verdict_yaml(
    run_id: str,
    verdict_status: str,
    round_num: int,
    target_rounds: int,
    finding_counts: dict,
    findings: list[dict],
    generated_at: str,
) -> str:
    lines: list[str] = []

    lines.append(f"run_id: {run_id}")
    lines.append(f"verdict_status: {verdict_status}")
    lines.append(f"round: {round_num}")
    lines.append(f"target_rounds: {target_rounds}")
    lines.append("finding_counts:")
    lines.append(f"  p1: {finding_counts['p1']}")
    lines.append(f"  p2: {finding_counts['p2']}")
    lines.append(f"  p3: {finding_counts['p3']}")

    if findings:
        lines.append("findings:")
        for f in findings:
            lines.append(f"  - id: {f['id']}")
            lines.append(f"    severity: {f['severity']}")
            lines.append(f"    dimension: {_yaml_str(f['dimension'])}")
            lines.append(f"    file: {_yaml_str(f['file'])}")
            lines.append(f"    line: {f['line']}")
            lines.append(f"    description: {_yaml_str(f['description'])}")
            lines.append(f"    suggested_fix: {_yaml_str(f['suggested_fix'])}")
    else:
        lines.append("findings: []")

    lines.append(f"generated_at: {_yaml_str(generated_at)}")
    lines.append(f"generated_by: {_yaml_str(GENERATED_BY)}")
    lines.append(f"generator_version: {_yaml_str(GENERATOR_VERSION)}")

    return "\n".join(lines) + "\n"




class ParseError(Exception):
    pass




def _now_rfc3339_ms() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def _extract_run_id(jsonl_path: str) -> str:
    basename = os.path.basename(jsonl_path)
    if basename.endswith(".jsonl"):
        run_id = basename[: -len(".jsonl")]
    else:
        run_id = basename
    if not RUN_ID_RE.match(run_id):
        raise ParseError(
            f"jsonl filename '{basename}' does not match run_id pattern "
            f"YYYY-MM-DDTHH-MM-SSZ-XXXX (got '{run_id}')"
        )
    return run_id


def cmd_probe(jsonl_path: str) -> int:
    try:
        events = load_events(jsonl_path)
        validate_stream_shape(events)
        verdict_text = extract_verdict_text(events)
        parse_section6(verdict_text, current_round=None)
        return 0
    except ParseError as exc:
        print(str(exc), file=sys.stderr)
        return 1


def cmd_jsonl(
    jsonl_path: str,
    round_num: int,
    target_rounds: int,
) -> int:
    try:
        run_id = _extract_run_id(jsonl_path)
        events = load_events(jsonl_path)
        validate_stream_shape(events)
        verdict_text = extract_verdict_text(events)
        finding_counts, findings = parse_section6(verdict_text, current_round=round_num)
        verdict_status = classify_status(finding_counts)
        generated_at = _now_rfc3339_ms()

        yaml_out = render_verdict_yaml(
            run_id=run_id,
            verdict_status=verdict_status,
            round_num=round_num,
            target_rounds=target_rounds,
            finding_counts=finding_counts,
            findings=findings,
            generated_at=generated_at,
        )
        sys.stdout.write(yaml_out)
        return 0
    except ParseError as exc:
        print(str(exc), file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "Parse codex CLI 0.125+ --json JSONL stream into verdict YAML.\n"
            "Modes: --probe (validate only) or --jsonl (emit YAML to stdout)."
        )
    )
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--probe",
        metavar="JSONL",
        dest="probe_path",
        help="Validate JSONL has parseable agent_message + Section 6 summary; "
        "exit 0 on success, non-zero on failure.  No YAML output.",
    )
    mode.add_argument(
        "--jsonl",
        metavar="JSONL",
        dest="jsonl_path",
        help="Parse JSONL and emit verdict YAML to stdout.  "
        "Requires --round and --target-rounds.",
    )
    p.add_argument(
        "--round",
        type=int,
        metavar="ROUND",
        help="Audit round number (required with --jsonl).",
    )
    p.add_argument(
        "--target-rounds",
        type=int,
        metavar="TARGET_ROUNDS",
        help="Total target rounds (required with --jsonl).",
    )
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.probe_path is not None:
        return cmd_probe(args.probe_path)

    if args.round is None or args.target_rounds is None:
        parser.error("--jsonl requires both --round and --target-rounds")

    if args.round < 1:
        parser.error("--round must be >= 1")
    if args.target_rounds < 1:
        parser.error("--target-rounds must be >= 1")
    if args.round > args.target_rounds:
        parser.error(f"--round ({args.round}) must be <= --target-rounds ({args.target_rounds})")

    return cmd_jsonl(
        jsonl_path=args.jsonl_path,
        round_num=args.round,
        target_rounds=args.target_rounds,
    )


if __name__ == "__main__":
    sys.exit(main())
