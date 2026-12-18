from __future__ import annotations

from scripts import _eval_threshold_gate as gate


def _task(task_name="citation_extraction", agg_metric="accuracy",
          agg_passed=True, per_class=None, status="measured"):
    entry = {
        "task_name": task_name,
        "status": status,
        "aggregate_metric": {"metric": agg_metric, "passed": agg_passed},
    }
    if per_class is not None:
        entry["per_class"] = per_class
    return entry


def _report(*tasks):
    return {"per_task": list(tasks)}


def test_aggregate_pass_no_failure():
    assert gate.failed_tasks(_report(_task(agg_passed=True))) == []


def test_aggregate_fail_reported():
    assert gate.failed_tasks(_report(_task(agg_passed=False))) == [
        "citation_extraction.aggregate.accuracy"
    ]


def test_no_threshold_not_gated():
    t = {"task_name": "t", "status": "measured", "aggregate_metric": {"metric": "accuracy"}}
    assert gate.failed_tasks(_report(t)) == []


def test_pending_task_never_gated():
    assert gate.failed_tasks(_report(_task(status="pending", agg_passed=False))) == []


def test_unknown_nonmeasured_status_never_gated():
    assert gate.failed_tasks(_report(_task(status="error", agg_passed=False))) == []


def test_missing_status_treated_as_measured():
    t = {"task_name": "t", "aggregate_metric": {"metric": "accuracy", "passed": False}}
    assert gate.failed_tasks(_report(t)) == ["t.aggregate.accuracy"]


def test_per_class_fail_with_aggregate_pass_is_reported():
    report = _report(_task(
        agg_passed=True,
        per_class=[
            {"class_name": "true", "metric": "accuracy", "passed": True},
            {"class_name": "false", "metric": "accuracy", "passed": False},
            {"class_name": "unresolvable", "metric": "accuracy", "passed": True},
        ],
    ))
    assert gate.failed_tasks(report) == ["citation_extraction.false.accuracy"]


def test_per_class_key_shape_matches_lift_gate():
    report = _report(_task(
        task_name="rq_framing_patterns", agg_metric="balanced_accuracy",
        agg_passed=True,
        per_class=[
            {"class_name": "fnr", "metric": "fnr", "passed": False},
            {"class_name": "fpr", "metric": "fpr", "passed": True},
        ],
    ))
    assert gate.failed_tasks(report) == ["rq_framing_patterns.fnr.fnr"]


def test_both_aggregate_and_per_class_fail_reported():
    report = _report(_task(
        agg_passed=False,
        per_class=[{"class_name": "false", "metric": "accuracy", "passed": False}],
    ))
    assert gate.failed_tasks(report) == [
        "citation_extraction.aggregate.accuracy",
        "citation_extraction.false.accuracy",
    ]


def test_per_class_without_threshold_not_gated():
    report = _report(_task(
        agg_passed=True,
        per_class=[{"class_name": "true", "metric": "accuracy"}],
    ))
    assert gate.failed_tasks(report) == []


def test_per_class_on_pending_task_never_gated():
    report = _report(_task(
        status="pending", agg_passed=True,
        per_class=[{"class_name": "false", "metric": "accuracy", "passed": False}],
    ))
    assert gate.failed_tasks(report) == []
