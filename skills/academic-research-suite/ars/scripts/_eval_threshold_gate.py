#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from typing import Any


def failed_tasks(report: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    for task in report.get("per_task", []):
        if task.get("status", "measured") != "measured":
            continue
        agg = task.get("aggregate_metric") or {}
        if agg.get("passed") is False:
            failures.append(f"{task['task_name']}.aggregate.{agg.get('metric', '?')}")
        for pc in task.get("per_class", []):
            if pc.get("passed") is False:
                failures.append(
                    f"{task['task_name']}.{pc.get('class_name', '?')}."
                    f"{pc.get('metric', '?')}"
                )
    return failures


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m scripts._eval_threshold_gate <report.json>",
              file=sys.stderr)
        return 2
    report = json.loads(open(args[0], encoding="utf-8").read())
    print(",".join(failed_tasks(report)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
