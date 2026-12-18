#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REGRESSION_THRESHOLD = -0.05
_LIFT_EPSILON = 1e-9
ACK_TOKEN = "[ranking-regression-acknowledged]"
_ISSUE_URL_RE = re.compile(
    r"(?<![\w/.-])https://github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)"
    r"/issues/(?P<num>\d+)(?!\d)"
)
CURRENT_REPO = "Imbad0202/academic-research-skills"
_AFFECTED_METRIC_RE = re.compile(
    r"Affected metric:\s*([\w.-]+)\.([\w.-]+)\.([\w.-]+)"
)


def compute_signed_lift(
    baseline: float, compare: float, direction: str
) -> float | str:
    if direction not in ("higher_is_better", "lower_is_better"):
        raise ValueError(f"unknown direction: {direction!r}")

    if baseline == 0:
        if compare == baseline:
            return 0.0
        if direction == "higher_is_better":
            improved = compare > baseline
        else:
            improved = compare < baseline
        return "+inf" if improved else "-inf"

    if direction == "higher_is_better":
        return (compare - baseline) / abs(baseline)
    return (baseline - compare) / abs(baseline)


def _is_regression(signed_lift: float | str) -> bool:
    if signed_lift == "-inf":
        return True
    if signed_lift == "+inf":
        return False
    return float(signed_lift) < REGRESSION_THRESHOLD - _LIFT_EPSILON


def _is_zero_baseline_change(signed_lift: float | str) -> bool:
    return signed_lift in ("+inf", "-inf")


def _flatten_report(report: dict[str, Any]) -> dict[tuple[str, str, str], dict[str, Any]]:
    flat: dict[tuple[str, str, str], dict[str, Any]] = {}
    for task in report.get("per_task", []):
        if task.get("status", "measured") != "measured":
            continue
        task_name = task["task_name"]
        agg = task.get("aggregate_metric")
        if agg:
            flat[(task_name, "aggregate", agg["metric"])] = {
                "value": agg["value"],
                "direction": agg.get("direction", "higher_is_better"),
            }
        for pc in task.get("per_class", []):
            flat[(task_name, pc["class_name"], pc["metric"])] = {
                "value": pc["value"],
                "direction": pc.get("direction", "higher_is_better"),
            }
    return flat


def compute_lifts(
    baseline: dict[str, Any], compare: dict[str, Any]
) -> list[dict[str, Any]]:
    base_flat = _flatten_report(baseline)
    cmp_flat = _flatten_report(compare)
    results: list[dict[str, Any]] = []
    for key in sorted(base_flat):
        task, cls, metric = key
        direction = base_flat[key]["direction"]
        base_val = base_flat[key]["value"]
        if key not in cmp_flat:
            results.append({
                "task": task,
                "class": cls,
                "metric": metric,
                "direction": direction,
                "baseline": base_val,
                "compare": None,
                "signed_lift": "dropped",
                "is_regression": True,
                "is_zero_baseline_change": False,
                "is_dropped": True,
            })
            continue
        cmp_val = cmp_flat[key]["value"]
        signed = compute_signed_lift(base_val, cmp_val, direction)
        results.append({
            "task": task,
            "class": cls,
            "metric": metric,
            "direction": direction,
            "baseline": base_val,
            "compare": cmp_val,
            "signed_lift": signed,
            "is_regression": _is_regression(signed),
            "is_zero_baseline_change": _is_zero_baseline_change(signed),
            "is_dropped": False,
        })
    return results


def parse_pr_body(pr_body: str) -> dict[str, Any]:
    body = pr_body or ""
    return {
        "has_token": ACK_TOKEN in body,
        "issue_urls": [m.group(0) for m in _ISSUE_URL_RE.finditer(body)],
        "affected_metrics": {
            (m.group(1), m.group(2), m.group(3))
            for m in _AFFECTED_METRIC_RE.finditer(body)
        },
    }


def _issue_is_open(url: str) -> bool:
    m = _ISSUE_URL_RE.search(url)
    if not m:
        return False
    owner, repo, number = m.group("owner"), m.group("repo"), m.group("num")
    if f"{owner}/{repo}" != CURRENT_REPO:
        return False
    try:
        out = subprocess.run(
            ["gh", "api", f"/repos/{owner}/{repo}/issues/{number}", "--jq", ".state"],
            capture_output=True, text=True, check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False
    return out.stdout.strip().lower() == "open"


def evaluate_gate(
    baseline: dict[str, Any],
    compare: dict[str, Any],
    pr_body: str = "",
) -> dict[str, Any]:
    lifts = compute_lifts(baseline, compare)
    regressions = [
        l for l in lifts
        if l["is_regression"] or l["is_zero_baseline_change"]
    ]
    parsed = parse_pr_body(pr_body)
    reasons: list[str] = []

    if not regressions:
        return {"blocked": False, "reasons": [], "lifts": lifts, "regressions": []}

    if not parsed["has_token"]:
        reasons.append(
            f"{len(regressions)} regression(s) but PR body lacks {ACK_TOKEN}."
        )
    if not parsed["issue_urls"]:
        reasons.append("regression acknowledged but no follow-up issue URL found in PR body.")
    else:
        if not any(_issue_is_open(url) for url in parsed["issue_urls"]):
            reasons.append(
                "no OPEN same-repo tracking issue among the declared URL(s): "
                + ", ".join(parsed["issue_urls"])
            )

    declared = parsed["affected_metrics"]
    for reg in regressions:
        key = (reg["task"], reg["class"], reg["metric"])
        if key not in declared:
            reasons.append(
                f"undeclared regression: {reg['task']}.{reg['class']}.{reg['metric']} "
                f"(signed_lift={reg['signed_lift']}); add "
                f"'Affected metric: {reg['task']}.{reg['class']}.{reg['metric']}'."
            )

    blocked = bool(reasons)
    return {
        "blocked": blocked,
        "reasons": reasons,
        "lifts": lifts,
        "regressions": regressions,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ranking-method lift gate (#184 Delta 4).")
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--compare", required=True, type=Path)
    parser.add_argument("--pr-body", default="", help="PR description text (or @path to read from file).")
    args = parser.parse_args(argv)

    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    compare = json.loads(args.compare.read_text(encoding="utf-8"))
    pr_body = args.pr_body
    if pr_body.startswith("@"):
        pr_body = Path(pr_body[1:]).read_text(encoding="utf-8")

    result = evaluate_gate(baseline, compare, pr_body)
    for lift in result["lifts"]:
        cmp_str = "DROPPED" if lift.get("is_dropped") else f"{lift['compare']:.4f}"
        print(
            f"{lift['task']}.{lift['class']}.{lift['metric']}: "
            f"baseline={lift['baseline']:.4f} compare={cmp_str} "
            f"signed_lift={lift['signed_lift']}"
        )
    if result["blocked"]:
        print("\nRANKING LIFT GATE: BLOCKED", file=sys.stderr)
        for reason in result["reasons"]:
            print(f"  - {reason}", file=sys.stderr)
        return 1
    print("\nRANKING LIFT GATE: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
