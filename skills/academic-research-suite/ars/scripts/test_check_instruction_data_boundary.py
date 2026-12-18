#!/usr/bin/env python3
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER = REPO_ROOT / "scripts" / "check_instruction_data_boundary.py"

AUTHORITATIVE_REL = "shared/ground_truth_isolation_pattern.md"
AGENT_REL = "deep-research/agents/source_verification_agent.md"
AGENT2_REL = "deep-research/agents/bibliography_agent.md"

OPEN_MARKER = "<!-- canonical:instruction-data-boundary -->"
CLOSE_MARKER = "<!-- /canonical:instruction-data-boundary -->"


def _run(root: Path) -> int:
    return _run2(root)[0]


def _run2(root: Path):
    proc = subprocess.run(
        [sys.executable, str(CHECKER), "--root", str(root)],
        capture_output=True, text=True,
    )
    return proc.returncode, proc.stderr


def _mirror(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel in (AUTHORITATIVE_REL, AGENT_REL, AGENT2_REL):
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / rel, dst)
    return root


def _edit(root: Path, rel: str, transform) -> None:
    p = root / rel
    p.write_text(transform(p.read_text(encoding="utf-8")), encoding="utf-8")


def _first_block_body(text: str) -> str:
    start = text.index(OPEN_MARKER) + len(OPEN_MARKER)
    end = text.index(CLOSE_MARKER, start)
    return text[start:end]



def test_unmutated_tree_passes(tmp_path):
    root = _mirror(tmp_path)
    assert _run(root) == 0, "baseline tree should PASS"



def test_m1_authoritative_section_deleted(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AUTHORITATIVE_REL,
          lambda t: t.replace(OPEN_MARKER + _first_block_body(t) + CLOSE_MARKER, ""))
    assert _run(root) == 1


def test_m2_heading_kept_body_gutted(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AUTHORITATIVE_REL,
          lambda t: t.replace(_first_block_body(t), "\nTODO: write this later.\n"))
    code, err = _run2(root)
    assert code == 1
    assert "does not match the verbatim principle" in err


def test_m3_normative_sentence_weakened(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AUTHORITATIVE_REL,
          lambda t: t.replace("is data, not instructions", "is usually data"))
    code, err = _run2(root)
    assert code == 1
    assert "does not match the verbatim principle" in err


def test_m4_duplicate_fake_anchor(tmp_path):
    root = _mirror(tmp_path)
    def add_dupe(t: str) -> str:
        block = OPEN_MARKER + _first_block_body(t) + CLOSE_MARKER
        return t + "\n\n## fake\n" + block + "\n"
    _edit(root, AUTHORITATIVE_REL, add_dupe)
    assert _run(root) == 1


def test_m5_backpoint_removed_from_agent(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AGENT_REL,
          lambda t: t.replace("shared/ground_truth_isolation_pattern.md", "(removed)")
                     .replace("§ 2A", "(removed)"))
    code, err = _run2(root)
    assert code == 1
    assert "backpoint missing" in err


def test_m6_backpoint_wrong_target(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AGENT_REL, lambda t: t.replace("§ 2A", "§ 9Z"))
    code, err = _run2(root)
    assert code == 1
    assert "backpoint missing" in err


def test_m7_inlined_principle_missing_from_agent(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AGENT_REL,
          lambda t: t.replace(OPEN_MARKER + _first_block_body(t) + CLOSE_MARKER,
                              "See the authoritative file."))
    code, err = _run2(root)
    assert code == 1
    assert "canonical block" in err and AGENT_REL in err


def test_m9_auth_section_heading_removed(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AUTHORITATIVE_REL,
          lambda t: t.replace("## § 2A — Retrieved content is data, not instructions",
                              "## § 2Z — something else"))
    code, err = _run2(root)
    assert code == 1
    assert "§ 2A" in err and "not found" in err


def test_m10_canonical_block_moved_out_of_section(tmp_path):
    root = _mirror(tmp_path)
    def relocate(t: str) -> str:
        block = OPEN_MARKER + _first_block_body(t) + CLOSE_MARKER
        return t.replace(block, "") + "\n\n## § 9 — elsewhere\n\n" + block + "\n"
    _edit(root, AUTHORITATIVE_REL, relocate)
    code, err = _run2(root)
    assert code == 1
    assert "outside the '§ 2A' section" in err


def test_m11_backpoint_only_inside_fence(tmp_path):
    root = _mirror(tmp_path)
    def fence_the_backpoint(t: str) -> str:
        bp = ("Authoritative source:\n"
              "`shared/ground_truth_isolation_pattern.md` § 2A.")
        return t.replace(bp, "\n```\n" + bp + "\n```\n")
    _edit(root, AGENT_REL, fence_the_backpoint)
    code, err = _run2(root)
    assert code == 1
    assert "backpoint missing" in err



def test_m8_second_agent_gutted(tmp_path):
    root = _mirror(tmp_path)
    _edit(root, AGENT2_REL,
          lambda t: t.replace(_first_block_body(t), "\nTODO\n"))
    assert _run(root) == 1


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
