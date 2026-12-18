#!/usr/bin/env python3
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parent / "check_v3_9_0_triangulation.py"
REPO_ROOT = Path(__file__).resolve().parents[1]


def run_lint(args: list[str] | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT)] + (args or [])
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(REPO_ROOT))


def test_lint_passes_on_clean_repo():
    result = run_lint()
    assert result.returncode == 0, f"Lint failed: stderr={result.stderr}\nstdout={result.stdout}"


def test_lint_detects_missing_allowlist_entry(tmp_path):
    formatter = REPO_ROOT / "academic-paper/agents/formatter_agent.md"
    content = formatter.read_text()
    broken_content = content.replace(
        "`CONTAMINATED-TRIANGULATION-UNMATCHED`, ",
        "",
    )
    broken = tmp_path / "formatter_agent.md"
    broken.write_text(broken_content)
    result = run_lint(["--formatter-path", str(broken)])
    assert result.returncode == 1
    assert "CONTAMINATED-TRIANGULATION-UNMATCHED" in result.stderr


def test_lint_detects_extra_allowlist_entry(tmp_path):
    formatter = REPO_ROOT / "academic-paper/agents/formatter_agent.md"
    content = formatter.read_text()
    broken_content = content.replace(
        "`CONTAMINATED-PREPRINT`,",
        "`CONTAMINATED-PREPRINT`, `CONTAMINATED-FABRICATED`,",
    )
    broken = tmp_path / "formatter_agent.md"
    broken.write_text(broken_content)
    result = run_lint(["--formatter-path", str(broken)])
    assert result.returncode == 1
    assert "CONTAMINATED-FABRICATED" in result.stderr


def test_lint_detects_refusal_list_contamination(tmp_path):
    formatter = REPO_ROOT / "academic-paper/agents/formatter_agent.md"
    content = formatter.read_text()
    broken_content = content.replace(
        "1. A literal `[UNVERIFIED CITATION",
        "1. A literal `CONTAMINATED-TRIANGULATION-UNMATCHED` marker.\n1. A literal `[UNVERIFIED CITATION",
        1,
    )
    broken = tmp_path / "formatter_agent.md"
    broken.write_text(broken_content)
    result = run_lint(["--formatter-path", str(broken)])
    assert result.returncode == 1
    assert "refusal" in result.stderr.lower()


def test_lint_substring_collision_not_false_positive():
    result = run_lint()
    assert result.returncode == 0



def test_rule1_all_markers_present_in_real_repo():
    result = run_lint()
    assert result.returncode == 0


def test_rule1_missing_marker_fails(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    broken = content.replace("`CONTAMINATED-PARTIAL-UNMATCH`", "`CONTAMINATED-XXX-PARTIAL`")
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 1
    assert "rule 1" in result.stderr.lower() or "marker" in result.stderr.lower()



def test_rule2_preprint_order_correct_in_real_repo():
    result = run_lint()
    assert result.returncode == 0


def test_rule2_preprint_order_violated_fails(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    broken = content.replace(
        "## Cite-Time Provenance Finalizer — v3.9.0 extension",
        "## Cite-Time Provenance Finalizer — v3.9.0 extension\n\nFAKE: `CONTAMINATED-COVERAGE-NOISE+PREPRINT` violates order.\n",
        1,
    )
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 1
    assert "rule 2" in result.stderr.lower() or "preprint" in result.stderr.lower()



def test_rule3_legacy_compat_preserved_in_real_repo():
    result = run_lint()
    assert result.returncode == 0


def test_rule3_legacy_compat_violated_fails(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    broken = content.replace(
        "| `semantic_scholar_unmatched` | `CONTAMINATED-UNMATCHED` (v3.7.3 legacy)",
        "| `semantic_scholar_unmatched` | `CONTAMINATED-COVERAGE-NOISE` (BROKEN)",
        1,
    )
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 1
    assert "rule 3" in result.stderr.lower() or "legacy" in result.stderr.lower()


def test_rule3_preprint_legacy_drift_fails(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    broken = content.replace(
        "`CONTAMINATED-PREPRINT+UNMATCHED` (v3.7.3 legacy)",
        "`CONTAMINATED-PREPRINT+COVERAGE-NOISE` (BROKEN)",
        1,
    )
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 1
    assert "rule 3" in result.stderr.lower() or "preprint" in result.stderr.lower()


def test_rule3_missing_legacy_rows_fails(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    broken = content.replace(
        "| `ok` / `LOW-WARN` | false / absent | 1 | 1 | `semantic_scholar_unmatched` | `CONTAMINATED-UNMATCHED` (v3.7.3 legacy) |\n",
        "",
        1,
    )
    broken = broken.replace(
        "| `ok` / `LOW-WARN` | true | 1 | 1 | `semantic_scholar_unmatched` | `CONTAMINATED-PREPRINT+UNMATCHED` (v3.7.3 legacy) |\n",
        "",
        1,
    )
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 1
    err = result.stderr.lower()
    assert "missing" in err
    assert "rule 3" in err



def test_rule4_no_block_tokens_in_real_repo():
    result = run_lint()
    assert result.returncode == 0


def test_rule4_high_block_injection_fails(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    broken = content.replace(
        "## Cite-Time Provenance Finalizer — v3.9.0 extension",
        "## Cite-Time Provenance Finalizer — v3.9.0 extension\n\nFAKE: `CONTAMINATED-HIGH-BLOCK` policy-layer marker.\n",
        1,
    )
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 1
    assert "rule 4" in result.stderr.lower() or "block" in result.stderr.lower()



def test_delta1_missing_arxiv_allowlist_token_fails(tmp_path):
    formatter = REPO_ROOT / "academic-paper/agents/formatter_agent.md"
    content = formatter.read_text()
    broken = content.replace("`CONTAMINATED-ARXIV-UNMATCHED`, ", "", 1)
    p = tmp_path / "formatter_agent.md"
    p.write_text(broken)
    result = run_lint(["--formatter-path", str(p)])
    assert result.returncode == 1
    assert "CONTAMINATED-ARXIV-UNMATCHED" in result.stderr


def test_delta1_missing_quadrangulation_matrix_row_fails(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    matrix_cell = "| 4 | 4 | — | `CONTAMINATED-QUADRANGULATION-UNMATCHED`"
    broken_cell = "| 4 | 4 | — | `CONTAMINATED-QUADXXX`"
    assert matrix_cell in content, "fixture drift: k=4 k_max=4 row shape changed"
    broken = content.replace(matrix_cell, broken_cell, 1)
    assert "`CONTAMINATED-QUADRANGULATION-UNMATCHED`" in broken
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 1
    assert "QUADRANGULATION" in result.stderr or "Delta-1" in result.stderr


def test_delta1_token_in_prose_only_still_passes_is_not_contract(tmp_path):
    orch = REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
    content = orch.read_text()
    prose_bullet = "- **`CONTAMINATED-ARXIV-UNMATCHED` (k=1, k_max=1"
    assert prose_bullet in content, "fixture drift: arxiv carve-out bullet shape changed"
    broken = content.replace(prose_bullet, "- **The arxiv carve-out (k=1, k_max=1", 1)
    assert "| 1 | 1 | `arxiv_unmatched` | `CONTAMINATED-ARXIV-UNMATCHED`" in broken
    p = tmp_path / "orch.md"
    p.write_text(broken)
    result = run_lint(["--orchestrator-path", str(p)])
    assert result.returncode == 0, f"prose-only edit should pass: stderr={result.stderr}"


def test_delta1_arxiv_is_kmax1_carveout_documented():
    orch = (REPO_ROOT / "academic-pipeline/agents/pipeline_orchestrator_agent.md"
            ).read_text()
    assert "single-index" in orch and "k_max=1" in orch
    assert "CONTAMINATED-COVERAGE-NOISE" in orch



def test_orchestrator_path_missing_returns_2(tmp_path):
    result = run_lint(["--orchestrator-path", str(tmp_path / "nonexistent.md")])
    assert result.returncode == 2


def test_formatter_path_missing_returns_2(tmp_path):
    result = run_lint(["--formatter-path", str(tmp_path / "nonexistent.md")])
    assert result.returncode == 2
