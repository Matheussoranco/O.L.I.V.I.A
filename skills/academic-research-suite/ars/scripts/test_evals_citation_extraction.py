from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import run_evals

REPO_ROOT = Path(__file__).resolve().parents[1]
CITATION_DIR = REPO_ROOT / "evals" / "gold" / "citation_extraction"


def _ro(crossref="skipped", openalex="skipped", semantic_scholar="skipped", arxiv="skipped"):
    def cell(v):
        if isinstance(v, tuple):
            status, queried_by = v
        else:
            status = v
            queried_by = "id" if status == "unmatched" else None
        return {"status": status, "queried_by": queried_by, "response_summary": None}
    return {
        "crossref": cell(crossref),
        "openalex": cell(openalex),
        "semantic_scholar": cell(semantic_scholar),
        "arxiv": cell(arxiv),
    }


def test_reducer_matched_wins_true():
    assert run_evals.reduce_lookup_verified(_ro(crossref="matched")) == "true"


def test_reducer_matched_plus_unmatched_still_true():
    assert run_evals.reduce_lookup_verified(
        _ro(crossref="matched", openalex="unmatched")
    ) == "true"


def test_reducer_arxiv_matched_crossref_unmatched_true():
    assert run_evals.reduce_lookup_verified(
        _ro(crossref="unmatched", openalex="matched", semantic_scholar="matched", arxiv="matched")
    ) == "true"


def test_reducer_unmatched_no_matched_false():
    assert run_evals.reduce_lookup_verified(
        _ro(crossref="unmatched", openalex="unmatched", semantic_scholar="unmatched")
    ) == "false"


def test_reducer_partial_outage_unmatched_plus_unreachable_false():
    assert run_evals.reduce_lookup_verified(
        _ro(crossref="unmatched", openalex="unmatched",
            semantic_scholar="unmatched", arxiv="unreachable")
    ) == "false"


def test_reducer_title_only_unmatched_unresolvable_NOT_false():
    assert run_evals.reduce_lookup_verified(
        _ro(crossref=("unmatched", "title"), openalex=("unmatched", "title"),
            semantic_scholar=("unmatched", "title"))
    ) == "unresolvable"


def test_reducer_all_skipped_unresolvable():
    assert run_evals.reduce_lookup_verified(_ro()) == "unresolvable"


def test_reducer_all_unreachable_unresolvable():
    assert run_evals.reduce_lookup_verified(
        _ro(crossref="unreachable", openalex="unreachable",
            semantic_scholar="unreachable", arxiv="unreachable")
    ) == "unresolvable"


def test_reducer_unresolvable_never_collapsed_into_false():
    assert run_evals.reduce_lookup_verified(
        _ro(crossref="unreachable", openalex="unreachable",
            semantic_scholar="unreachable")
    ) != "false"


def test_full_gold_set_runs_at_high_accuracy():
    result = run_evals.run_task("citation_extraction")
    assert result["status"] == "measured"
    assert result["sample_n"] == 51
    assert result["aggregate_metric"]["value"] == pytest.approx(1.0)
    assert result["aggregate_metric"]["passed"] is True


def test_full_gold_set_per_class_all_pass():
    result = run_evals.run_task("citation_extraction")
    by_class = {pc["class_name"]: pc for pc in result["per_class"]}
    for cls in ("true", "false", "unresolvable"):
        assert by_class[cls]["passed"] is True, cls
    assert by_class["true"]["support"] == 30
    assert by_class["false"]["support"] == 15
    assert by_class["unresolvable"]["support"] == 6


def test_full_gold_set_reducer_matches_every_expected_label():
    expected = json.loads((CITATION_DIR / "expected_outcomes.json").read_text(encoding="utf-8"))
    for tid, outcome in expected.items():
        predicted = run_evals.reduce_lookup_verified(outcome["resolver_outcomes"])
        assert predicted == outcome["lookup_verified"], tid


def test_expert_concordance_present_for_labeled_subset():
    result = run_evals.run_task("citation_extraction")
    conc = result.get("expert_concordance", [])
    total_labeled = sum(c["labeled_count"] for c in conc)
    assert total_labeled == 11
