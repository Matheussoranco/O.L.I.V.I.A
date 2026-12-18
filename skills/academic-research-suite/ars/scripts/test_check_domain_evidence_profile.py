from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LINT = REPO_ROOT / "scripts" / "check_domain_evidence_profile.py"

INTAKE = "academic-paper/agents/intake_agent.md"
PROFILES = "academic-paper/references/domain_evidence_profiles.md"
CONSUMER = "academic-paper/agents/literature_strategist_agent.md"
SQH = "deep-research/references/source_quality_hierarchy.md"

INTAKE_NO_HANDOFF_HEADING = "### When No Handoff Materials Are Detected"
DECISION_TREE_HEADING = "### Literature Screening Decision Tree"


def run_lint(cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(LINT)], cwd=str(cwd),
        capture_output=True, text=True,
    )


def test_integration_passes_against_real_repo():
    result = run_lint(REPO_ROOT)
    assert result.returncode == 0, result.stderr


def _clone_repo(tmp_path: Path) -> Path:
    dst = tmp_path / "repo"
    for rel in (INTAKE, PROFILES, CONSUMER, SQH):
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / rel, target)
    return dst


def _mutate(repo: Path, rel: str, old: str, new: str) -> None:
    p = repo / rel
    text = p.read_text(encoding="utf-8")
    assert old in text, f"fixture precondition: '{old}' not found in {rel}"
    p.write_text(text.replace(old, new), encoding="utf-8")
    assert old not in p.read_text(encoding="utf-8"), (
        f"fixture postcondition: '{old}' still present in {rel} after replace-all"
    )


def test_clone_passes_clean():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        repo = _clone_repo(Path(d))
        assert run_lint(repo).returncode == 0


def test_neg_a_drop_ship_enum(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, PROFILES, "humanities_interpretive", "humanities_BOGUS")
    r = run_lint(repo)
    assert r.returncode != 0 and "C2" in r.stderr


def test_neg_a2_fifth_effective_row(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / PROFILES
    text = p.read_text(encoding="utf-8")
    marker = "| `unknown_user_defined` |"
    assert marker in text
    idx = text.index(marker)
    line_end = text.index("\n", idx)
    injected = "\n| `clinical` | RCTs | journal | gaps | smuggled-in effective |"
    p.write_text(text[:line_end] + injected + text[line_end:], encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C2" in r.stderr


def test_neg_a3_intake_drop_enum_C1(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, INTAKE, "general_social_science", "general_BOGUS")
    r = run_lint(repo)
    assert r.returncode != 0 and "C1" in r.stderr


def test_neg_c4_drop_advisory_or_246(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, PROFILES, "Advisory only", "Mandatory grading")
    r = run_lint(repo)
    assert r.returncode != 0 and "C4" in r.stderr


def test_neg_b_disqualifying_rename(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, PROFILES, "Critical gaps to surface", "Disqualifying gaps")
    r = run_lint(repo)
    assert r.returncode != 0 and "C2" in r.stderr


def test_neg_c_strip_fallback_case(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, CONSUMER, "[PROFILE-UNRESOLVED]", "REMOVED-TAG")
    r = run_lint(repo)
    assert r.returncode != 0 and "C3" in r.stderr


def test_neg_d_delete_legacy_text(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, PROFILES, "evidence-based-medicine", "REMOVED")
    r = run_lint(repo)
    assert r.returncode != 0 and "C5" in r.stderr


def test_neg_e_remove_policy_fold(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / PROFILES
    lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [ln for ln in lines if not ("Policy" in ln and "folded into" in ln)]
    assert len(kept) == len(lines) - 1, "fixture expects exactly one Policy-fold line"
    p.write_text("".join(kept), encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C5" in r.stderr


def test_neg_f_leak_into_deep_research(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / SQH
    p.write_text(p.read_text() + "\n## Domain Evidence Profiles\nleak\n", encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C6" in r.stderr


def test_neg_f2_edit_fsa_table_cell(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / SQH
    text = p.read_text(encoding="utf-8")
    assert "Evidence-based medicine tradition" in text, "fixture expects the EBM note cell"
    p.write_text(text.replace("Evidence-based medicine tradition", "EDITED note"), encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C6" in r.stderr


def test_neg_g_carrier_regression(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / INTAKE
    text = p.read_text(encoding="utf-8")
    text = text.replace(
        "### Step 12: Domain Evidence Profile",
        "### Step 12: Domain Evidence Profile\n\nStore the profile on the Material Passport.",
        1,
    )
    p.write_text(text, encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C7" in r.stderr


def test_neg_g2_carrier_regression_with_distant_negation(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / CONSUMER
    text = p.read_text(encoding="utf-8")
    text = text.replace(
        "### Domain Evidence Profile Resolution",
        "### Domain Evidence Profile Resolution\n\nStore on the Material Passport, do not use the PCR.",
        1,
    )
    p.write_text(text, encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C7" in r.stderr


def test_neg_g3_carrier_regression_not_only(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / CONSUMER
    text = p.read_text(encoding="utf-8")
    text = text.replace(
        "### Domain Evidence Profile Resolution",
        "### Domain Evidence Profile Resolution\n\nStore not only on the Material Passport but also in the PCR.",
        1,
    )
    p.write_text(text, encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C7" in r.stderr


def test_pos_historical_contrast_does_not_trip_c7(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / CONSUMER
    p.write_text(
        p.read_text() + "\n\n## History\nThe R1-R6 design used the Material Passport and Schema 13.\n",
        encoding="utf-8",
    )
    r = run_lint(repo)
    assert r.returncode == 0, r.stderr



def test_neg_h_step12_bound_regression(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / INTAKE
    text = p.read_text(encoding="utf-8")
    idx = text.index(INTAKE_NO_HANDOFF_HEADING)
    nxt = text.index("\n## ", idx)
    block = text[idx:nxt]
    assert "then Step 12" in block, "fixture precondition: no-handoff block must execute Step 12"
    mutated = block.replace("then Step 12", "then Step 11")
    p.write_text(text[:idx] + mutated + text[nxt:], encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C8" in r.stderr


def test_neg_h2_step12_mentioned_but_negated(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / INTAKE
    text = p.read_text(encoding="utf-8")
    idx = text.index(INTAKE_NO_HANDOFF_HEADING)
    nxt = text.index("\n## ", idx)
    block = text[idx:nxt]
    mutated = block.replace(
        "then Step 12 (Domain Evidence Profile) per its own gating in that step",
        "Do not run Step 12 in this flow",
    )
    assert mutated != block, "fixture precondition: affirmative directive must be present to replace"
    p.write_text(text[:idx] + mutated + text[nxt:], encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C8" in r.stderr


def test_pos_step11_outside_nohandoff_block_does_not_trip_c8(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / INTAKE
    p.write_text(
        p.read_text() + "\n\n## Misc\nSome other flow uses Step 1-11 only, unrelated.\n",
        encoding="utf-8",
    )
    r = run_lint(repo)
    assert r.returncode == 0, r.stderr




def test_neg_i_reserved_fallback_tag_removed(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, CONSUMER, "[PROFILE-RESERVED-FALLBACK]", "[PROFILE-UNRESOLVED]")
    r = run_lint(repo)
    assert r.returncode != 0 and "C9" in r.stderr


def test_neg_i2_reserved_parse_removed(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, CONSUMER, "(requested:", "(legacy-noparse:")
    r = run_lint(repo)
    assert r.returncode != 0 and "C9" in r.stderr


def test_neg_i3_form_present_but_no_parse_instruction(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / CONSUMER
    text = p.read_text(encoding="utf-8")
    assert "parse the leading" in text and "Resolve by parsing" in text, (
        "fixture precondition: both parse-instruction phrases must be present"
    )
    mutated = text.replace("parse the leading", "use the leading").replace(
        "Resolve by parsing", "Resolve by reading"
    )
    assert "(requested:" in mutated, "fixture: display form must survive the mutation"
    p.write_text(mutated, encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C9" in r.stderr




def test_neg_j_currency_node_not_profile_aware(tmp_path):
    repo = _clone_repo(tmp_path)
    _mutate(repo, CONSUMER, "recency is not a quality signal", "REMOVED-PHRASE")
    r = run_lint(repo)
    assert r.returncode != 0 and "C10" in r.stderr


def test_neg_j2_peer_review_node_only_fossil(tmp_path):
    repo = _clone_repo(tmp_path)
    p = repo / CONSUMER
    text = p.read_text(encoding="utf-8")
    block_idx = text.index(DECISION_TREE_HEADING)
    nxt = text.index("\n### ", block_idx + len(DECISION_TREE_HEADING))
    injected = text[:nxt] + "\nThe profile is added at the peer-review node only.\n" + text[nxt:]
    p.write_text(injected, encoding="utf-8")
    r = run_lint(repo)
    assert r.returncode != 0 and "C10" in r.stderr
