from __future__ import annotations

import subprocess
import textwrap
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.test_helpers import run_script

SCRIPT = Path(__file__).resolve().parent / "check_version_consistency.py"


def _run(root: Path) -> subprocess.CompletedProcess:
    return run_script(SCRIPT, "--path", str(root))


def _write_skill(root: Path, name: str, version: str) -> None:
    skill_dir = root / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        textwrap.dedent(
            f"""\
            ---
            name: {name}
            description: "fixture"
            metadata:
              version: "{version}"
              last_updated: "2026-04-22"
              status: active
              data_access_level: raw
              task_type: open-ended
            ---

            # {name}
            """
        ),
        encoding="utf-8",
    )


def _write_claude_md(
    root: Path,
    suite_version: str,
    table_rows: list[tuple[str, str]],
    last_updated: str | None = "2026-04-22",
    key_additions: str | None = "derive",
) -> None:
    claude_dir = root / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    rows = "\n".join(
        f"| `{name}` v{ver} | purpose | modes |" for name, ver in table_rows
    )
    if key_additions == "derive":
        parts = suite_version.split(".")
        if len(parts) >= 2 and all(p.isdigit() for p in parts[:2]):
            key_additions = f"v{parts[0]}.{parts[1]}"
        else:
            key_additions = None
    key_additions_block = (
        f"## {key_additions} Key Additions (fixture)\n\n- fixture addition\n\n"
        if key_additions is not None
        else ""
    )
    last_updated_line = (
        f"- **Last Updated**: {last_updated}\n" if last_updated is not None else ""
    )
    text = (
        "# Academic Research Skills\n"
        "\n"
        "## Skills Overview\n"
        "\n"
        "| Skill | Purpose | Key Modes |\n"
        "|-------|---------|-----------|\n"
        f"{rows}\n"
        "\n"
        f"{key_additions_block}"
        "## Version Info\n"
        f"- **Suite version**: {suite_version} (per CHANGELOG.md)\n"
        f"{last_updated_line}"
    )
    (claude_dir / "CLAUDE.md").write_text(text, encoding="utf-8")


def _write_changelog(
    root: Path,
    latest_version: str,
    prior_versions: list[str] | None = None,
    latest_body: str | None = None,
    latest_date: str = "2026-04-22",
) -> None:
    if latest_body is None:
        latest_body = (
            "### Added\n"
            "- fixture entry with enough substantive body text that the latest "
            "release entry clears the one-hundred-character release-notes "
            "minimum enforced by invariant 9\n"
        )
    entries = [f"## [{latest_version}] - {latest_date}\n\n{latest_body}"]
    for prev in prior_versions or []:
        entries.append(f"## [{prev}] - 2026-04-15\n\n### Added\n- prior fixture entry\n")
    (root / "CHANGELOG.md").write_text(
        "# Changelog\n\n" + "\n".join(entries),
        encoding="utf-8",
    )


def _write_plugin_manifests(
    root: Path, version: str, description: str | None = None
) -> None:
    import json
    plugin_dir = root / ".claude-plugin"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    plugin_obj: dict[str, str] = {"name": "fixture", "version": version}
    if description is not None:
        plugin_obj["description"] = description
    (plugin_dir / "plugin.json").write_text(
        json.dumps(plugin_obj), encoding="utf-8"
    )
    (plugin_dir / "marketplace.json").write_text(
        json.dumps({"name": "fixture", "plugins": [{"name": "fixture", "version": version}]}),
        encoding="utf-8",
    )


def _write_readme(root: Path, badge_version: str) -> None:
    (root / "README.md").write_text(
        "# Academic Research Skills for Claude Code\n"
        "\n"
        f"[![Version](https://img.shields.io/badge/version-v{badge_version}-blue)]"
        f"(https://github.com/x/y/releases/tag/v{badge_version})\n",
        encoding="utf-8",
    )


def _write_docs(
    root: Path,
    en_h2: list[str],
    zh_h2: list[str] | None = None,
    extra_version_strings: list[str] | None = None,
) -> None:
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    en_body = "\n".join(f"## {h}\n\nbody\n" for h in en_h2)
    if extra_version_strings:
        en_body += "\n" + "\n".join(f"See v{v} for details.\n" for v in extra_version_strings)
    (docs / "PERFORMANCE.md").write_text("# Performance\n\n" + en_body, encoding="utf-8")
    if zh_h2 is not None:
        zh_body = "\n".join(f"## {h}\n\n內文\n" for h in zh_h2)
        (docs / "PERFORMANCE.zh-TW.md").write_text("# 效能\n\n" + zh_body, encoding="utf-8")


def _write_cff(
    root: Path, version: str, date_released: str = "2026-04-22"
) -> None:
    (root / "CITATION.cff").write_text(
        textwrap.dedent(
            f"""\
            cff-version: 1.2.0
            title: fixture
            type: software
            version: {version}
            date-released: {date_released}
            """
        ),
        encoding="utf-8",
    )


def _write_positioning(root: Path, version: str) -> None:
    (root / "POSITIONING.md").write_text(
        "# Positioning\n\n"
        "Wu, C.-I. (2026). Fixture Suite "
        f"(Version {version}) [Computer software]. Zenodo.\n",
        encoding="utf-8",
    )


def _write_aligned_fixture(
    root: Path,
    last_updated: str | None = "2026-04-22",
    key_additions: str | None = "derive",
) -> None:
    skills = [
        ("deep-research", "2.9.0"),
        ("academic-paper", "3.1.0"),
        ("academic-paper-reviewer", "1.8.1"),
        ("academic-pipeline", "3.5.0"),
    ]
    for name, ver in skills:
        _write_skill(root, name, ver)
    _write_claude_md(
        root,
        suite_version="3.5.0",
        table_rows=skills,
        last_updated=last_updated,
        key_additions=key_additions,
    )
    _write_changelog(root, latest_version="3.5.0")
    _write_plugin_manifests(root, "3.5.0")
    _write_readme(root, "3.5.0")
    _write_cff(root, "3.5.0")
    _write_positioning(root, "3.5.0")
    _write_docs(
        root,
        en_h2=["Token usage", "Corpus ingestion (v3.4.0+)", "Extra EN-only section"],
        zh_h2=["Token 用量", "語料庫導入 (v3.4.0+)"],
        extra_version_strings=["3.4.0"],
    )


def _write_aligned_fixture_v351(root: Path) -> None:
    skills = [
        ("deep-research", "2.9.1"),
        ("academic-paper", "3.1.0"),
        ("academic-paper-reviewer", "1.8.1"),
        ("academic-pipeline", "3.5.1"),
    ]
    for name, ver in skills:
        _write_skill(root, name, ver)
    _write_claude_md(root, suite_version="3.5.1", table_rows=skills)
    _write_changelog(root, latest_version="3.5.1")
    _write_plugin_manifests(root, "3.5.1")
    _write_readme(root, "3.5.1")
    _write_cff(root, "3.5.1")
    _write_positioning(root, "3.5.1")
    _write_docs(
        root,
        en_h2=["Token usage", "Corpus ingestion (v3.4.0+)"],
        zh_h2=["Token 用量", "語料庫導入 (v3.4.0+)"],
        extra_version_strings=["3.4.0", "3.5.1"],
    )


class TestVersionConsistency(unittest.TestCase):
    def test_all_aligned_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_all_aligned_v351_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture_v351(root)
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_table_version_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_skill(root, "deep-research", "2.8.0")
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("deep-research", result.stdout)
            self.assertIn("2.9.0", result.stdout)
            self.assertIn("2.8.0", result.stdout)

    def test_suite_version_vs_changelog_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_changelog(root, latest_version="3.4.0")
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("3.5.0", result.stdout)
            self.assertIn("3.4.0", result.stdout)
            self.assertIn("CHANGELOG", result.stdout)

    def test_plugin_json_version_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_plugin_manifests(root, "3.4.0")
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("plugin.json", result.stdout)
            self.assertIn("3.4.0", result.stdout)
            self.assertIn("3.5.0", result.stdout)

    def test_marketplace_version_drift_fails(self) -> None:
        import json
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / ".claude-plugin" / "marketplace.json").write_text(
                json.dumps({"name": "fixture",
                            "plugins": [{"name": "fixture", "version": "3.7.0"}]}),
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("marketplace.json", result.stdout)
            self.assertIn("3.7.0", result.stdout)

    def test_pipeline_version_vs_suite_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_skill(root, "academic-pipeline", "3.4.0")
            _write_claude_md(
                root,
                suite_version="3.5.0",
                table_rows=[
                    ("deep-research", "2.9.0"),
                    ("academic-paper", "3.1.0"),
                    ("academic-paper-reviewer", "1.8.1"),
                    ("academic-pipeline", "3.4.0"),
                ],
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("academic-pipeline", result.stdout)

    def test_skill_missing_frontmatter_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "deep-research" / "SKILL.md").write_text(
                "# deep-research\n\nNo frontmatter here.\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("deep-research", result.stdout)

    def test_skill_listed_in_table_but_missing_on_disk_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            import shutil
            shutil.rmtree(root / "academic-paper-reviewer")
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("academic-paper-reviewer", result.stdout)

    def test_missing_suite_version_in_claude_md_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / ".claude" / "CLAUDE.md").write_text(
                textwrap.dedent(
                    """\
                    # Academic Research Skills

                    ## Skills Overview

                    | Skill | Purpose | Key Modes |
                    |-------|---------|-----------|
                    | `deep-research` v2.9.0 | x | y |
                    | `academic-paper` v3.1.0 | x | y |
                    | `academic-paper-reviewer` v1.8.1 | x | y |
                    | `academic-pipeline` v3.5.0 | x | y |

                    ## Version Info
                    - No suite version line here.
                    """
                ),
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Suite version", result.stdout)

    def test_four_segment_suite_vs_changelog_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.2"),
            ]
            for name, ver in skills:
                _write_skill(root, name, ver)
            _write_claude_md(root, suite_version="3.9.4.2", table_rows=skills)
            _write_changelog(
                root, latest_version="3.9.4.1", prior_versions=["3.9.4"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertIn("3.9.4.2", result.stdout)
            self.assertIn("3.9.4.1", result.stdout)
            self.assertIn("CHANGELOG", result.stdout)

    def test_five_segment_changelog_does_not_silently_fall_through(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.2"),
            ]
            for name, ver in skills:
                _write_skill(root, name, ver)
            _write_claude_md(root, suite_version="3.9.4.2", table_rows=skills)
            _write_changelog(
                root, latest_version="3.9.4.2.1", prior_versions=["3.9.4.2"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertIn("3.9.4.2.1", result.stdout)
            self.assertTrue(
                "does not match CHANGELOG latest entry" in result.stdout
                or "canonical" in result.stdout,
                msg=f"expected either drift or invalid-token surface: {result.stdout!r}",
            )

    def test_invalid_table_row_token_is_reported(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_on_disk = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.2"),
            ]
            for name, ver in skills_on_disk:
                _write_skill(root, name, ver)
            table_rows_with_junk = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.2-alpha"),
            ]
            _write_claude_md(
                root, suite_version="3.9.4.2", table_rows=table_rows_with_junk
            )
            _write_changelog(
                root, latest_version="3.9.4.2", prior_versions=["3.9.4"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertIn("academic-pipeline", result.stdout)
            self.assertIn("3.9.4.2-alpha", result.stdout)
            self.assertIn("canonical", result.stdout)

    def test_invalid_suite_token_is_reported(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.2"),
            ]
            for name, ver in skills:
                _write_skill(root, name, ver)
            _write_claude_md(
                root, suite_version="3.9.4.2-alpha", table_rows=skills
            )
            _write_changelog(
                root, latest_version="3.9.4.2", prior_versions=["3.9.4"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertIn("3.9.4.2-alpha", result.stdout)
            self.assertIn("canonical", result.stdout)

    def test_four_segment_table_row_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_on_disk = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.2"),
            ]
            for name, ver in skills_on_disk:
                _write_skill(root, name, ver)
            table_rows_drifted = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.1"),
            ]
            _write_claude_md(
                root, suite_version="3.9.4.2", table_rows=table_rows_drifted
            )
            _write_changelog(
                root, latest_version="3.9.4.2", prior_versions=["3.9.4"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertIn("academic-pipeline", result.stdout)
            self.assertIn("3.9.4.1", result.stdout)
            self.assertIn("3.9.4.2", result.stdout)

    def test_five_segment_token_rejected_as_non_canonical(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_5seg = [
                ("deep-research", "2.9.4"),
                ("academic-paper", "3.1.2"),
                ("academic-paper-reviewer", "1.9.1"),
                ("academic-pipeline", "3.9.4.2.1"),
            ]
            for name, ver in skills_5seg:
                _write_skill(root, name, ver)
            _write_claude_md(
                root, suite_version="3.9.4.2.1", table_rows=skills_5seg
            )
            _write_changelog(
                root, latest_version="3.9.4.2.1", prior_versions=["3.9.4.2"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertIn("3.9.4.2.1", result.stdout)
            self.assertIn("canonical", result.stdout)

    def test_readme_badge_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_readme(root, "3.4.0")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("README", result.stdout)
            self.assertIn("3.4.0", result.stdout)

    def test_readme_missing_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "README.md").unlink()
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("README", result.stdout)

    def test_docs_future_version_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_docs(
                root,
                en_h2=["Token usage", "Corpus ingestion (v3.4.0+)"],
                zh_h2=["Token 用量", "語料庫導入 (v3.4.0+)"],
                extra_version_strings=["9.9.9"],
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("9.9.9", result.stdout)

    def test_docs_at_suite_version_passes_inv6(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_docs(
                root,
                en_h2=["Token usage", "Corpus ingestion (v3.4.0+)"],
                zh_h2=["Token 用量", "語料庫導入 (v3.4.0+)"],
                extra_version_strings=["3.5.0"],
            )
            result = _run(root)
            self.assertEqual(result.returncode, 0, msg=f"stdout={result.stdout!r}")

    def test_docs_superpowers_future_version_exempt_inv6(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            sp = root / "docs" / "superpowers" / "plans"
            sp.mkdir(parents=True, exist_ok=True)
            (sp / "next-release-plan.md").write_text(
                "# Plan\n\nBump suite to v9.9.9 in this release.\n", encoding="utf-8"
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"superpowers/ future ref should be exempt; stdout={result.stdout!r}",
            )
            (root / "docs" / "OTHER.md").write_text(
                "# Other\n\nSee v9.9.9 here.\n", encoding="utf-8"
            )
            result2 = _run(root)
            self.assertEqual(result2.returncode, 1, msg=f"stdout={result2.stdout!r}")
            self.assertIn("9.9.9", result2.stdout)

    def test_zhtw_version_bearing_heading_missing_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_docs(
                root,
                en_h2=["Token usage", "Corpus ingestion (v3.4.0+)"],
                zh_h2=["Token 用量", "語料庫導入"],
                extra_version_strings=["3.4.0"],
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("zh-TW", result.stdout)

    def test_zhtw_version_bearing_heading_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_docs(
                root,
                en_h2=["Token usage", "Corpus ingestion (v3.4.0+)"],
                zh_h2=["Token 用量", "語料庫導入 (v3.3.0+)"],
                extra_version_strings=["3.4.0"],
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")

    def test_zhtw_plain_heading_asymmetry_allowed(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            result = _run(root)
            self.assertEqual(result.returncode, 0, msg=f"stdout={result.stdout!r}")

    def test_docs_two_segment_version_is_skipped(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            docs = root / "docs"
            (docs / "PERFORMANCE.md").write_text(
                "# Performance\n\n## Token usage\n\nSee v9.9 milestone.\n"
                "## Corpus ingestion (v3.4.0+)\n\nbody\n",
                encoding="utf-8",
            )
            (docs / "PERFORMANCE.zh-TW.md").write_text(
                "# 效能\n\n## Token 用量\n\n看 v9.9 里程碑。\n"
                "## 語料庫導入 (v3.4.0+)\n\n內文\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 0, msg=f"stdout={result.stdout!r}")

    def test_docs_prerelease_token_is_skipped(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "docs" / "PERFORMANCE.md").write_text(
                "# Performance\n\n## Token usage\n\nWork toward v3.12.0-alpha.\n"
                "## Corpus ingestion (v3.4.0+)\n\nbody\n",
                encoding="utf-8",
            )
            (root / "docs" / "PERFORMANCE.zh-TW.md").write_text(
                "# 效能\n\n## Token 用量\n\n邁向 v3.12.0-alpha。\n"
                "## 語料庫導入 (v3.4.0+)\n\n內文\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 0, msg=f"stdout={result.stdout!r}")

    def test_zhtw_no_english_sibling_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "docs" / "ORPHAN.zh-TW.md").write_text(
                "# 孤兒\n\n## 一節 (v3.4.0+)\n\n內文\n", encoding="utf-8"
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("sibling", result.stdout)

    def test_zhtw_duplicate_same_version_heading_drop_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "docs" / "PERFORMANCE.md").write_text(
                "# Performance\n\n## Feature A (v3.4.0+)\n\nbody\n"
                "## Feature B (v3.4.0+)\n\nbody\n",
                encoding="utf-8",
            )
            (root / "docs" / "PERFORMANCE.zh-TW.md").write_text(
                "# 效能\n\n## 功能 A (v3.4.0+)\n\n內文\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("3.4.0", result.stdout)


class TestAgentCountClaim(unittest.TestCase):

    @staticmethod
    def _write_agents(root: Path, names: list[str]) -> None:
        agents_dir = root / "deep-research" / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        for name in names:
            (agents_dir / f"{name}_agent.md").write_text(
                f"# {name}\n", encoding="utf-8"
            )

    def _claim_case(self, description: str) -> "subprocess.CompletedProcess":
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_plugin_manifests(root, "3.5.0", description=description)
            self._write_agents(root, ["alpha", "beta"])
            return _run(root)

    def test_agent_claim_drift_fails(self) -> None:
        result = self._claim_case("fixture, 3-agent ensemble, more")
        self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
        self.assertIn("agent count of 3", result.stdout)
        self.assertIn("2", result.stdout)

    def test_prompt_roles_claim_drift_fails(self) -> None:
        result = self._claim_case("fixture, 3 prompt roles, more")
        self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
        self.assertIn("agent count of 3", result.stdout)

    def test_prompt_roles_claim_matching_passes(self) -> None:
        result = self._claim_case("fixture, 2 prompt roles, more")
        self.assertEqual(
            result.returncode, 0,
            msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
        )

    def test_agent_claim_matching_passes(self) -> None:
        result = self._claim_case("fixture, 2-agent ensemble, more")
        self.assertEqual(
            result.returncode, 0,
            msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
        )

    def test_every_count_token_checked_not_just_first(self) -> None:
        result = self._claim_case("fixture, 2-agent core, 5 prompt roles")
        self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
        self.assertIn("agent count of 5", result.stdout)

    def test_agent_claim_symlink_alias_not_double_counted(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_plugin_manifests(
                root, "3.5.0", description="fixture, 2-agent ensemble, more"
            )
            self._write_agents(root, ["alpha", "beta"])
            link_dir = root / "agents"
            link_dir.mkdir()
            (link_dir / "alpha_agent.md").symlink_to(
                root / "deep-research" / "agents" / "alpha_agent.md"
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_agent_claim_materialized_mirror_not_double_counted(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_plugin_manifests(
                root, "3.5.0", description="fixture, 2-agent ensemble, more"
            )
            self._write_agents(root, ["alpha", "beta"])
            mirror_dir = root / "agents"
            mirror_dir.mkdir()
            src = root / "deep-research" / "agents" / "alpha_agent.md"
            (mirror_dir / "alpha_agent.md").write_bytes(src.read_bytes())
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_no_agent_claim_skips(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_plugin_manifests(
                root, "3.5.0", description="fixture without a count claim"
            )
            self._write_agents(root, ["alpha", "beta"])
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )


class TestChangelogBodyLength(unittest.TestCase):

    def test_short_body_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_changelog(root, latest_version="3.5.0", latest_body="- stub\n")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("body", result.stdout)
            self.assertIn("100", result.stdout)

    def test_empty_body_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_changelog(root, latest_version="3.5.0", latest_body="\n")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("body", result.stdout)

    def test_prior_entry_body_not_gated(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_changelog(root, latest_version="3.5.0", prior_versions=["3.4.0"])
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_fenced_h2_inside_body_not_a_terminator(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            body = (
                "### Added\n\n"
                "```md\n"
                "## not a release heading — just a code sample\n"
                "```\n\n"
                "Real release notes continue here with more than one hundred "
                "characters of substantive text so invariant 9 is satisfied by "
                "the full body, not the truncated fence prefix.\n"
            )
            _write_changelog(
                root, latest_version="3.5.0", latest_body=body,
                prior_versions=["3.4.0"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_fenced_bracketed_h2_not_a_terminator(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            body = (
                "### Added\n\n"
                "```md\n"
                "## [example] - 2020-01-01 — a code sample, not a real entry\n"
                "```\n\n"
                "Real release notes continue here with more than one hundred "
                "characters of substantive text so invariant 9 is satisfied by "
                "the full body, not the truncated fence prefix.\n"
            )
            _write_changelog(
                root, latest_version="3.5.0", latest_body=body,
                prior_versions=["3.4.0"],
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )


class TestLastUpdatedFreshness(unittest.TestCase):

    def test_stale_last_updated_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, last_updated="2026-04-30")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("Last Updated", result.stdout)

    def test_boundary_seven_days_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, last_updated="2026-04-29")
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_missing_last_updated_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, last_updated=None)
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("Last Updated", result.stdout)

    def test_changelog_missing_date_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            changelog = root / "CHANGELOG.md"
            changelog.write_text(
                changelog.read_text(encoding="utf-8").replace(
                    "## [3.5.0] - 2026-04-22", "## [3.5.0]"
                ),
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("date", result.stdout)

    def test_impossible_changelog_date_reports_not_crashes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_changelog(root, latest_version="3.5.0", latest_date="2026-02-30")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertNotIn("Traceback", result.stderr)
            self.assertIn("2026-02-30", result.stdout)

    def test_overlong_changelog_date_not_accepted_as_prefix(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, last_updated="2026-04-22")
            _write_changelog(root, latest_version="3.5.0", latest_date="2026-04-222")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertNotIn("Traceback", result.stderr)

    def test_non_iso_last_updated_reports_not_crashes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, last_updated="20260422")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("Last Updated", result.stdout)


class TestKeyAdditionsAlignment(unittest.TestCase):

    def test_key_additions_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, key_additions="v3.4")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("Key Additions", result.stdout)

    def test_key_additions_missing_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, key_additions=None)
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("Key Additions", result.stdout)

    def test_three_segment_heading_match_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root, key_additions="v3.5.0")
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_older_headings_below_newest_allowed(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            claude_md = root / ".claude" / "CLAUDE.md"
            text = claude_md.read_text(encoding="utf-8")
            text = text.replace(
                "## Version Info\n",
                "## v3.4 Key Additions (older, allowed)\n\n- old\n\n## Version Info\n",
            )
            claude_md.write_text(text, encoding="utf-8")
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )


class TestTagMatch(unittest.TestCase):

    def test_matching_tag_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            result = run_script(SCRIPT, "--path", str(root), "--tag", "v3.5.0")
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_mismatched_tag_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            result = run_script(SCRIPT, "--path", str(root), "--tag", "v3.6.0")
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("v3.6.0", result.stdout)
            self.assertIn("3.5.0", result.stdout)

    def test_tag_without_v_prefix_matches(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            result = run_script(SCRIPT, "--path", str(root), "--tag", "3.5.0")
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_tag_supplied_but_suite_version_missing_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            claude_md = root / ".claude" / "CLAUDE.md"
            text = claude_md.read_text(encoding="utf-8")
            text = text.replace(
                "- **Suite version**: 3.5.0 (per CHANGELOG.md)\n", ""
            )
            claude_md.write_text(text, encoding="utf-8")
            result = run_script(SCRIPT, "--path", str(root), "--tag", "v9.9.9")
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("v9.9.9", result.stdout)


class TestCitationSurfaces(unittest.TestCase):

    def test_cff_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_cff(root, "3.4.0")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("CITATION.cff", result.stdout)
            self.assertIn("3.4.0", result.stdout)

    def test_cff_quoted_version_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "CITATION.cff").write_text(
                'cff-version: 1.2.0\ntitle: fixture\ntype: software\n'
                'version: "3.5.0"\ndate-released: 2026-04-22\n',
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_cff_noncanonical_version_fails_as_noncanonical(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "CITATION.cff").write_text(
                "cff-version: 1.2.0\ntitle: fixture\ntype: software\n"
                "version: 3.5\ndate-released: 2026-04-22\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("canonical", result.stdout)

    def test_cff_missing_version_key_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "CITATION.cff").write_text(
                "cff-version: 1.2.0\ntitle: fixture\ntype: software\n"
                "date-released: 2026-04-22\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("no 'version' key found", result.stdout)

    def test_cff_absent_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "CITATION.cff").unlink()
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("CITATION.cff", result.stdout)

    def test_cff_stale_date_released_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_cff(root, "3.5.0", date_released="2026-01-01")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("date-released", result.stdout)

    def test_cff_missing_date_released_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "CITATION.cff").write_text(
                "cff-version: 1.2.0\ntitle: fixture\ntype: software\n"
                "version: 3.5.0\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("date-released", result.stdout)

    def test_cff_impossible_date_fails_cleanly(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_cff(root, "3.5.0", date_released="2026-02-30")
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertNotIn("Traceback", result.stderr)
            self.assertIn("CITATION.cff", result.stdout)

    def test_cff_timestamp_date_fails_as_nonstrict(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_cff(root, "3.5.0", date_released="2026-04-22T00:00:00Z")
            result = _run(root)
            self.assertEqual(
                result.returncode, 1,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )
            self.assertNotIn("Traceback", result.stderr)
            self.assertIn("strict YYYY-MM-DD", result.stdout)

    def test_cff_date_within_window_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_cff(root, "3.5.0", date_released="2026-04-25")
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_positioning_drift_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            _write_positioning(root, "3.4.0")
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("POSITIONING.md", result.stdout)
            self.assertIn("3.4.0", result.stdout)

    def test_positioning_vprefixed_token_fails_as_noncanonical(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "POSITIONING.md").write_text(
                "# Positioning\n\nCite: Fixture Suite (Version v3.5.0).\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("canonical", result.stdout)

    def test_positioning_malformed_clause_still_validated(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "POSITIONING.md").write_text(
                "# Positioning\n\nCite: Fixture Suite (Version 3.4.0 ).\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("3.4.0", result.stdout)

    def test_positioning_empty_payload_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "POSITIONING.md").write_text(
                "# Positioning\n\nCite: Fixture Suite (Version ).\n",
                encoding="utf-8",
            )
            result = _run(root)
            self.assertEqual(result.returncode, 1, msg=f"stdout={result.stdout!r}")
            self.assertIn("canonical", result.stdout)

    def test_positioning_absent_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "POSITIONING.md").unlink()
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )

    def test_positioning_without_version_token_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_aligned_fixture(root)
            (root / "POSITIONING.md").write_text(
                "# Positioning\n\nNo citation prose here.\n", encoding="utf-8"
            )
            result = _run(root)
            self.assertEqual(
                result.returncode, 0,
                msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
            )


if __name__ == "__main__":
    unittest.main()
