from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_declared_licence_matches_the_licence_file():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    licence = (ROOT / "SOFTWARE-LICENSE").read_text(encoding="utf-8")

    assert licence.lstrip().startswith("GNU AFFERO GENERAL PUBLIC LICENSE")
    assert "Version 3, 19 November 2007" in licence
    assert re.search(r'^license = "AGPL-3\.0-only"$', pyproject, re.MULTILINE)
    assert re.search(
        r'^license-files = \["SOFTWARE-LICENSE", "LICENSES/\*"\]$', pyproject, re.MULTILINE
    )
    # PEP 639: an SPDX expression replaces the trove classifiers, which could
    assert "License ::" not in pyproject


def test_ars_packaged_subset_exists_in_source_tree():
    """The installed wheel must contain the ARS subset for offline use."""
    ars_root = ROOT / "src" / "olivia" / "_ars"
    assert (ars_root / "manifest.json").is_file()
    assert (ars_root / "ATTRIBUTION.md").is_file()
    for wf in (
        "deep-research",
        "academic-paper",
        "academic-paper-reviewer",
        "academic-pipeline",
        "experiment-agent",
    ):
        assert (ars_root / "ars" / wf / "WORKFLOW.md").is_file()
