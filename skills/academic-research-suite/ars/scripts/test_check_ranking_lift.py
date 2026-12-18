from __future__ import annotations

import pytest

from scripts import check_ranking_lift as crl


@pytest.mark.parametrize(
    "baseline,compare,direction,expected",
    [
        (0.80, 0.90, "higher_is_better", 0.125),
        (0.80, 0.40, "higher_is_better", -0.5),
        (0.40, 0.20, "lower_is_better", 0.5),
        (0.20, 0.40, "lower_is_better", -1.0),
        (0.0, 0.10, "higher_is_better", "+inf"),
        (0.0, 0.0, "higher_is_better", 0.0),
    ],
)
def test_compute_signed_lift_combos(baseline, compare, direction, expected):
    got = crl.compute_signed_lift(baseline, compare, direction)
    if isinstance(expected, str):
        assert got == expected
    else:
        assert got == pytest.approx(expected)


def test_zero_baseline_negative_inf_lower_is_better():
    assert crl.compute_signed_lift(0.0, 0.10, "lower_is_better") == "-inf"


def test_compute_signed_lift_rejects_unknown_direction():
    with pytest.raises(ValueError):
        crl.compute_signed_lift(0.5, 0.6, "sideways")


def _report(task="citation_extraction", agg_value=0.95, agg_metric="accuracy",
            agg_direction="higher_is_better", per_class=None):
    task_entry = {
        "task_name": task,
        "manifest_version": "1.0.0",
        "aggregate_metric": {
            "metric": agg_metric, "value": agg_value, "direction": agg_direction,
        },
    }
    if per_class is not None:
        task_entry["per_class"] = per_class
    return {
        "harness_version": "1.0.0", "run_id": "r", "gold_set_version": "1.0.0",
        "per_task": [task_entry], "caveats": ["x"],
    }


def test_flatten_includes_measured_task():
    report = {"per_task": [{
        "task_name": "citation_extraction", "status": "measured",
        "aggregate_metric": {"metric": "accuracy", "value": 0.95},
    }]}
    flat = crl._flatten_report(report)
    assert ("citation_extraction", "aggregate", "accuracy") in flat
    assert flat[("citation_extraction", "aggregate", "accuracy")]["value"] == 0.95


def test_flatten_skips_pending_task():
    report = {"per_task": [{
        "task_name": "future_phase2_task", "status": "pending",
        "aggregate_metric": {"metric": "accuracy", "value": 0.0,
                             "direction": "higher_is_better"},
    }]}
    flat = crl._flatten_report(report)
    assert flat == {}, "pending placeholder metric must not enter the baseline"


def test_flatten_skips_skipped_task():
    report = {"per_task": [{
        "task_name": "skipped_task", "status": "skipped",
        "aggregate_metric": {"metric": "accuracy", "value": 0.0},
    }]}
    assert crl._flatten_report(report) == {}


def test_flatten_skips_unknown_nonmeasured_status():
    report = {"per_task": [{
        "task_name": "errored_task", "status": "error",
        "aggregate_metric": {"metric": "accuracy", "value": 0.0},
    }]}
    assert crl._flatten_report(report) == {}


def test_flatten_missing_status_treated_as_measured():
    report = {"per_task": [{
        "task_name": "legacy_task",
        "aggregate_metric": {"metric": "accuracy", "value": 0.88},
    }]}
    flat = crl._flatten_report(report)
    assert ("legacy_task", "aggregate", "accuracy") in flat


def test_higher_is_better_positive_passes(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.95)
    result = crl.evaluate_gate(base, cmp, pr_body="")
    assert result["blocked"] is False


def test_regression_blocks_without_ack(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.80)
    result = crl.evaluate_gate(base, cmp, pr_body="no acknowledgement here")
    assert result["blocked"] is True
    assert any("acknowledged" in r or "[ranking-regression-acknowledged]" in r
               for r in result["reasons"])


def test_lower_is_better_polarity_inverted(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    pc_base = [{"class_name": "fnr", "metric": "fnr", "value": 0.40, "direction": "lower_is_better"}]
    pc_cmp = [{"class_name": "fnr", "metric": "fnr", "value": 0.20, "direction": "lower_is_better"}]
    base = _report(task="rq_framing_patterns", agg_metric="balanced_accuracy", per_class=pc_base)
    cmp = _report(task="rq_framing_patterns", agg_metric="balanced_accuracy", per_class=pc_cmp)
    result = crl.evaluate_gate(base, cmp, pr_body="")
    assert result["blocked"] is False
    fnr_lift = next(l for l in result["lifts"] if l["metric"] == "fnr")
    assert fnr_lift["signed_lift"] == pytest.approx(0.5)


def test_boundary_minus_005_passes_strict(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=1.00)
    cmp = _report(agg_value=0.95)
    result = crl.evaluate_gate(base, cmp, pr_body="")
    agg_lift = next(l for l in result["lifts"] if l["class"] == "aggregate")
    assert agg_lift["signed_lift"] == pytest.approx(-0.05)
    assert result["blocked"] is False


def test_boundary_minus_00501_blocks(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=1.00)
    cmp = _report(agg_value=0.9499)
    result = crl.evaluate_gate(base, cmp, pr_body="")
    assert result["blocked"] is True


def test_zero_baseline_plus_inf_passes(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=0.0)
    cmp = _report(agg_value=0.5)
    body = ("[ranking-regression-acknowledged] "
            "https://github.com/Imbad0202/academic-research-skills/issues/999 "
            "Affected metric: citation_extraction.aggregate.accuracy")
    result = crl.evaluate_gate(base, cmp, pr_body=body)
    assert result["blocked"] is False


def test_zero_baseline_minus_inf_blocks_unless_acked(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=0.0)
    cmp = _report(agg_value=-0.5, agg_direction="higher_is_better")
    result = crl.evaluate_gate(base, cmp, pr_body="")
    assert result["blocked"] is True


def test_acked_and_open_passes(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.80)
    body = ("[ranking-regression-acknowledged] "
            "https://github.com/Imbad0202/academic-research-skills/issues/123 "
            "Affected metric: citation_extraction.aggregate.accuracy")
    result = crl.evaluate_gate(base, cmp, pr_body=body)
    assert result["blocked"] is False, result["reasons"]


def test_acked_but_closed_blocks(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: False)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.80)
    body = ("[ranking-regression-acknowledged] "
            "https://github.com/Imbad0202/academic-research-skills/issues/123 "
            "Affected metric: citation_extraction.aggregate.accuracy")
    result = crl.evaluate_gate(base, cmp, pr_body=body)
    assert result["blocked"] is True
    assert any("OPEN same-repo" in r for r in result["reasons"])


def test_affected_metric_mismatch_blocks(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.80)
    body = ("[ranking-regression-acknowledged] "
            "https://github.com/Imbad0202/academic-research-skills/issues/123 "
            "Affected metric: citation_extraction.true.accuracy")
    result = crl.evaluate_gate(base, cmp, pr_body=body)
    assert result["blocked"] is True
    assert any("undeclared regression" in r for r in result["reasons"])


def test_no_regression_no_network(monkeypatch):
    def boom(url):  # pragma: no cover - must never run
        raise AssertionError("network/_issue_is_open called when no regression")
    monkeypatch.setattr(crl, "_issue_is_open", boom)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.92)
    result = crl.evaluate_gate(base, cmp, pr_body="")
    assert result["blocked"] is False


def test_parse_pr_body_extracts_tokens():
    body = ("intro\n[ranking-regression-acknowledged]\n"
            "Affected metric: citation_extraction.aggregate.accuracy\n"
            "https://github.com/Imbad0202/academic-research-skills/issues/42\n")
    parsed = crl.parse_pr_body(body)
    assert parsed["has_token"] is True
    assert ("citation_extraction", "aggregate", "accuracy") in parsed["affected_metrics"]
    assert parsed["issue_urls"] == ["https://github.com/Imbad0202/academic-research-skills/issues/42"]


def _report_two_metrics(agg_value=0.95):
    return {
        "harness_version": "1.0.0", "run_id": "r", "gold_set_version": "1.0.0",
        "per_task": [{
            "task_name": "citation_extraction",
            "manifest_version": "1.0.0",
            "aggregate_metric": {"metric": "accuracy", "value": agg_value,
                                 "direction": "higher_is_better"},
            "per_class": [
                {"class_name": "true", "metric": "accuracy", "value": 0.90,
                 "direction": "higher_is_better"},
            ],
        }],
        "caveats": ["x"],
    }


def test_dropped_metric_is_a_violation(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report_two_metrics()
    cmp = _report(agg_value=0.95)
    lifts = crl.compute_lifts(base, cmp)
    dropped = [l for l in lifts if l.get("is_dropped")]
    assert len(dropped) == 1
    assert dropped[0]["class"] == "true"
    assert dropped[0]["is_regression"] is True


def test_dropped_metric_blocks_without_ack(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: True)
    base = _report_two_metrics()
    cmp = _report(agg_value=0.95)
    result = crl.evaluate_gate(base, cmp, pr_body="")
    assert result["blocked"] is True
    assert any("true" in r for r in result["reasons"])


def test_cross_repo_issue_url_rejected_by_issue_is_open(monkeypatch):
    def boom(*a, **k):  # pragma: no cover - must never run
        raise AssertionError("gh api invoked for a cross-repo URL")
    monkeypatch.setattr(crl.subprocess, "run", boom)
    assert crl._issue_is_open(
        "https://github.com/someone-else/other-repo/issues/1") is False


def test_cross_repo_open_issue_does_not_satisfy_ack(monkeypatch):
    monkeypatch.setattr(crl.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("networked on cross-repo URL")))
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.80)
    body = ("[ranking-regression-acknowledged] "
            "https://github.com/someone-else/other-repo/issues/1 "
            "Affected metric: citation_extraction.aggregate.accuracy")
    result = crl.evaluate_gate(base, cmp, pr_body=body)
    assert result["blocked"] is True
    assert any("OPEN same-repo" in r for r in result["reasons"])


def test_one_open_one_closed_same_repo_passes(monkeypatch):
    open_urls = {"https://github.com/Imbad0202/academic-research-skills/issues/2"}
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: url in open_urls)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.80)
    body = ("[ranking-regression-acknowledged] "
            "https://github.com/Imbad0202/academic-research-skills/issues/1 "
            "https://github.com/Imbad0202/academic-research-skills/issues/2 "
            "Affected metric: citation_extraction.aggregate.accuracy")
    result = crl.evaluate_gate(base, cmp, pr_body=body)
    assert result["blocked"] is False, result["reasons"]


def test_issue_url_regex_is_bounded(monkeypatch):
    parsed = crl.parse_pr_body(
        "xhttps://github.com/Imbad0202/academic-research-skills/issues/12")
    assert parsed["issue_urls"] == []

    parsed = crl.parse_pr_body(
        "https://github.com/Imbad0202/academic-research-skills/issues/12/comments")
    assert parsed["issue_urls"] == [
        "https://github.com/Imbad0202/academic-research-skills/issues/12"]

    parsed = crl.parse_pr_body(
        "see https://github.com/Imbad0202/academic-research-skills/issues/7 ok")
    assert parsed["issue_urls"] == [
        "https://github.com/Imbad0202/academic-research-skills/issues/7"]


def test_all_closed_same_repo_blocks(monkeypatch):
    monkeypatch.setattr(crl, "_issue_is_open", lambda url: False)
    base = _report(agg_value=0.90)
    cmp = _report(agg_value=0.80)
    body = ("[ranking-regression-acknowledged] "
            "https://github.com/Imbad0202/academic-research-skills/issues/1 "
            "https://github.com/Imbad0202/academic-research-skills/issues/2 "
            "Affected metric: citation_extraction.aggregate.accuracy")
    result = crl.evaluate_gate(base, cmp, pr_body=body)
    assert result["blocked"] is True
    assert any("OPEN same-repo" in r for r in result["reasons"])
