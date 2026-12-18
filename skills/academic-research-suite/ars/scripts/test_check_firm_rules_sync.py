#!/usr/bin/env python3
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_helpers import run_script
from scripts.check_firm_rules_sync import CIM_SECTION_HEADER, _extract_section

REPO_ROOT = Path(__file__).resolve().parents[1]
LINT = REPO_ROOT / "scripts" / "check_firm_rules_sync.py"

SYNTHESIS = "deep-research/agents/synthesis_agent.md"
COMPILER = "deep-research/agents/report_compiler_agent.md"
WRITER = "academic-paper/agents/draft_writer_agent.md"
SCHEMA = "shared/contracts/passport/claim_intent_manifest.schema.json"
FORMATTER = "academic-paper/agents/formatter_agent.md"
FIRM_RULES = "shared/references/firm_rules.md"


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return run_script(LINT, "--root", str(root))


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    rels = [
        SYNTHESIS, COMPILER, WRITER, SCHEMA, FORMATTER, FIRM_RULES,
        "deep-research/references/crossref_api_protocol.md",
        "deep-research/references/openalex_api_protocol.md",
        "academic-pipeline/agents/pipeline_orchestrator_agent.md",
        "deep-research/agents/bibliography_agent.md",
    ]
    for rel in rels:
        src = REPO_ROOT / rel
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, dst)
    return tmp_path


def _mutate(root: Path, rel: str, old: str, new: str) -> None:
    path = root / rel
    text = path.read_text(encoding="utf-8")
    assert old in text, f"anchor not found in {rel}: {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")



def test_clean_tree_passes(tree: Path) -> None:
    r = _run(tree)
    assert r.returncode == 0, r.stderr



def test_mirror_wording_drift_fails(tree: Path) -> None:
    _mutate(
        tree, SYNTHESIS,
        "Emit exactly ONE manifest entry per agent invocation",
        "Emit exactly TWO manifest entries per agent invocation",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "R-CIM-A mirror drifted" in r.stderr


def test_mirror_wording_drift_in_writer_fails(tree: Path) -> None:
    _mutate(
        tree, WRITER,
        "BEFORE the first prose block",
        "AFTER the first prose block",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "drifted" in r.stderr


def test_semantic_edit_in_agent_slot_fails(tree: Path) -> None:
    _mutate(
        tree, SYNTHESIS,
        "per agent invocation",
        "per agent or compiler invocation",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "drifted" in r.stderr



def test_renaming_cim_back_to_contamination_id_fails(tree: Path) -> None:
    _mutate(tree, SYNTHESIS, "R-CIM-A (one-shot", "R-L3-2-A (one-shot")
    r = _run(tree)
    assert r.returncode == 1
    assert "collision regression" in r.stderr or "drifted" in r.stderr


def test_stray_contamination_id_in_section_fails(tree: Path) -> None:
    _mutate(
        tree, SYNTHESIS,
        "Three firm rules:\n\n- **R-CIM-A",
        "Three firm rules: (see R-L3-2-A)\n\n- **R-CIM-A",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "collision regression" in r.stderr
    assert "drifted" not in r.stderr


def test_stray_contamination_id_behind_fenced_fake_heading_fails(tree: Path) -> None:
    _mutate(
        tree, SYNTHESIS,
        "- **R-CIM-A (one-shot pre-commitment):**",
        "```md\n## Legacy copied wording\n- R-L3-2-A here\n```\n- **R-CIM-A (one-shot pre-commitment):**",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "collision regression" in r.stderr
    assert "drifted" not in r.stderr


def test_full_contamination_namespace_guarded_in_section(tree: Path) -> None:
    _mutate(
        tree, SYNTHESIS,
        "- **R-CIM-A (one-shot pre-commitment):**",
        "(stray R-L3-2-D)\n- **R-CIM-A (one-shot pre-commitment):**",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "R-L3-2-D" in r.stderr
    assert "collision regression" in r.stderr


def test_contamination_id_in_schema_fails(tree: Path) -> None:
    _mutate(tree, SCHEMA, "per R-CIM-A", "per R-L3-2-A")
    r = _run(tree)
    assert r.returncode == 1
    assert "R-L3-2-A" in r.stderr



def test_cim_id_in_formatter_fails(tree: Path) -> None:
    _mutate(
        tree, FORMATTER,
        "v3.7.3 R-L3-2-A",
        "v3.7.3 R-L3-2-A (see also R-CIM-A)",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "R-CIM-A leaked" in r.stderr



def test_contradiction_phrase_in_r_l3_2_a_sentence_fails(tree: Path) -> None:
    _mutate(
        tree, "deep-research/references/crossref_api_protocol.md",
        "handled per R-L3-2-A (advisory by default",
        "advisory only, handled per R-L3-2-A (",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "contradiction phrase" in r.stderr
    assert "advisory only" in r.stderr


def test_contradiction_guard_does_not_flag_collaboration_observer(tree: Path) -> None:
    r = _run(tree)
    assert r.returncode == 0, (
        "contradiction guard false-flagged the collaboration-observer prose: "
        + r.stderr
    )


def test_contradiction_phrase_after_semicolon_still_caught(tree: Path) -> None:
    _mutate(
        tree, "deep-research/references/crossref_api_protocol.md",
        "handled per R-L3-2-A (advisory by default",
        "handled per R-L3-2-A; contamination signals never block emission (",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "contradiction phrase" in r.stderr


def test_contradiction_phrase_outside_r_l3_2_a_sentence_passes(tree: Path) -> None:
    _mutate(
        tree, "deep-research/references/crossref_api_protocol.md",
        "Mirrors the structure of",
        "This lookup never blocks anything by itself. Mirrors the structure of",
    )
    r = _run(tree)
    assert r.returncode == 0, r.stderr



def test_missing_canonical_block_fails(tree: Path) -> None:
    path = tree / FIRM_RULES
    text = path.read_text(encoding="utf-8")
    text2 = re.sub(
        r"<!-- canonical:R-CIM-A -->.*?<!-- /canonical:R-CIM-A -->",
        "",
        text,
        flags=re.DOTALL,
    )
    assert text2 != text
    path.write_text(text2, encoding="utf-8")
    r = _run(tree)
    assert r.returncode == 1
    assert "R-CIM-A" in r.stderr



def test_missing_cim_section_header_fails(tree: Path) -> None:
    _mutate(
        tree, SYNTHESIS,
        "## Claim Intent Manifest Emission",
        "## Manifest Emission Renamed",
    )
    r = _run(tree)
    assert r.returncode == 1
    assert "section header not found" in r.stderr


def test_missing_guard_file_fails(tree: Path) -> None:
    (tree / FORMATTER).unlink()
    r = _run(tree)
    assert r.returncode == 1
    assert "missing collision-guard file" in r.stderr



def test_extract_section_tolerates_version_suffix() -> None:
    text = "## Claim Intent Manifest Emission (v3.8)\nbody line\n## Next\nafter"
    assert _extract_section(text, CIM_SECTION_HEADER) == "body line\n"


def test_extract_section_at_eof_no_trailing_newline() -> None:
    text = "## Claim Intent Manifest Emission (v3.8)\nlast body line"
    assert _extract_section(text, CIM_SECTION_HEADER) == "last body line"


def test_extract_section_does_not_stop_at_level3_heading() -> None:
    text = "## Claim Intent Manifest Emission\nintro\n### sub\nmore\n## Next\nx"
    body = _extract_section(text, CIM_SECTION_HEADER)
    assert "### sub" in body and "more" in body and "x" not in body


def test_extract_section_stops_at_next_level2() -> None:
    text = "## Claim Intent Manifest Emission\nbody\n## Other Section\nleak R-L3-2-A"
    assert "R-L3-2-A" not in _extract_section(text, CIM_SECTION_HEADER)


def test_extract_section_does_not_stop_at_fenced_heading() -> None:
    text = (
        "## Claim Intent Manifest Emission\n"
        "intro\n"
        "```md\n"
        "## Fake heading\n"
        "hidden R-L3-2-A\n"
        "```\n"
        "tail\n"
        "## Real Next Section\n"
        "after"
    )
    body = _extract_section(text, CIM_SECTION_HEADER)
    assert "R-L3-2-A" in body and "tail" in body
    assert "after" not in body


def test_extract_section_returns_none_when_header_absent() -> None:
    assert _extract_section("no header here\njust text", CIM_SECTION_HEADER) is None


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
