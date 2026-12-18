#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

import pytest

from check_agents_mirror_sync import MIRRORS, REPO_ROOT, check


def make_tree(root: Path) -> None:
    for mirror, source in MIRRORS.items():
        src = root / source
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(f"---\nname: {Path(source).stem}\n---\nbody\n",
                       encoding="utf-8")
        dst = root / mirror
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())


def first_mirror() -> tuple[str, str]:
    mirror, source = sorted(MIRRORS.items())[0]
    return mirror, source



def test_real_repo_passes():
    assert check(REPO_ROOT) == []



def test_green_tree_passes(tmp_path):
    make_tree(tmp_path)
    assert check(tmp_path) == []



def test_missing_mirror_fails(tmp_path):
    make_tree(tmp_path)
    mirror, _ = first_mirror()
    (tmp_path / mirror).unlink()
    errs = check(tmp_path)
    assert errs and any(mirror in e and "missing" in e for e in errs)


def test_unrostered_extra_fails(tmp_path):
    make_tree(tmp_path)
    (tmp_path / "agents" / "rogue_agent.md").write_text("rogue\n",
                                                        encoding="utf-8")
    errs = check(tmp_path)
    assert errs and any("rogue_agent.md" in e for e in errs)


def test_agents_dir_absent_reports_all_mirrors(tmp_path):
    make_tree(tmp_path)
    for mirror in MIRRORS:
        (tmp_path / mirror).unlink()
    (tmp_path / "agents").rmdir()
    errs = check(tmp_path)
    assert len([e for e in errs if "missing" in e]) == len(MIRRORS)



def test_symlink_mirror_fails(tmp_path):
    make_tree(tmp_path)
    mirror, source = first_mirror()
    mp = tmp_path / mirror
    mp.unlink()
    try:
        mp.symlink_to(tmp_path / source)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    errs = check(tmp_path)
    assert errs and any(mirror in e and "symlink" in e for e in errs)



def test_drifted_mirror_fails_with_cp_hint(tmp_path):
    make_tree(tmp_path)
    mirror, source = first_mirror()
    (tmp_path / mirror).write_text("drifted\n", encoding="utf-8")
    errs = check(tmp_path)
    assert errs
    hit = next(e for e in errs if mirror in e)
    assert f"cp {source} {mirror}" in hit


def test_drifted_source_also_fails(tmp_path):
    make_tree(tmp_path)
    mirror, source = first_mirror()
    (tmp_path / source).write_text("hardened update\n", encoding="utf-8")
    errs = check(tmp_path)
    assert errs and any(mirror in e for e in errs)


def test_missing_source_fails(tmp_path):
    make_tree(tmp_path)
    mirror, source = first_mirror()
    (tmp_path / source).unlink()
    errs = check(tmp_path)
    assert errs and any(source in e and "source" in e for e in errs)



def test_roster_is_the_three_plugin_agents():
    assert set(MIRRORS) == {
        "agents/report_compiler_agent.md",
        "agents/research_architect_agent.md",
        "agents/synthesis_agent.md",
    }
    assert all(s.startswith("deep-research/agents/") for s in MIRRORS.values())
