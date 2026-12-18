#!/usr/bin/env python3
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import migrate_literature_corpus_to_v3_7_3 as mig  # noqa: E402


SAMPLE_PASSPORT_YAML = """\
# Material Passport for the SLR run
origin_skill: deep-research
origin_mode: systematic-review
origin_date: '2026-05-01T10:00:00Z'
verification_status: VERIFIED
version_label: research_v1
literature_corpus:
  - citation_key: chen2024ai
    title: AI in education
    authors:
      - family: Chen
        given: A
    year: 2024
    venue: arXiv
    doi: 10.1234/abc
    obtained_via: folder-scan
    source_pointer: file:///refs/chen2024.pdf
  - citation_key: smith2020old
    title: Old paper
    authors:
      - family: Smith
        given: B
    year: 2020
    venue: Nature
    doi: 10.5678/def
    obtained_via: folder-scan
    source_pointer: file:///refs/smith2020.pdf
  - citation_key: lopez2024manual
    title: Manual entry
    authors:
      - family: Lopez
        given: C
    year: 2024
    venue: bioRxiv
    obtained_via: manual
    source_pointer: file:///refs/lopez2024.pdf
"""


def _make_ss_client(unmatched_for_keys=()):
    client = MagicMock()
    def lookup(entry):
        return {"matched": entry.get("citation_key") not in set(unmatched_for_keys)}
    client.lookup.side_effect = lookup
    return client


class SinglePassportMigrationTest(unittest.TestCase):
    def test_dry_run_writes_no_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(SAMPLE_PASSPORT_YAML)
            before = p.read_text()
            report = mig.migrate_passport(
                p, ss_client=_make_ss_client(), dry_run=True
            )
            after = p.read_text()
            self.assertEqual(before, after, "dry-run must not write")
            self.assertEqual(report["patched"], 3)
            self.assertEqual(report["manual_unmatched_omitted"], 1)

    def test_patches_three_entries_per_emission_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(SAMPLE_PASSPORT_YAML)
            report = mig.migrate_passport(
                p,
                ss_client=_make_ss_client(unmatched_for_keys=["chen2024ai"]),
                dry_run=False,
            )
            self.assertEqual(report["patched"], 3)
            doc = mig.load_passport(p)
            entries = doc["literature_corpus"]
            chen = entries[0]
            self.assertEqual(
                chen["contamination_signals"],
                {"preprint_post_llm_inflection": True, "semantic_scholar_unmatched": True},
            )
            self.assertIn("contamination_signals_backfilled_at", chen)
            smith = entries[1]
            self.assertEqual(
                smith["contamination_signals"],
                {"preprint_post_llm_inflection": False, "semantic_scholar_unmatched": False},
            )
            lopez = entries[2]
            self.assertEqual(
                lopez["contamination_signals"],
                {"preprint_post_llm_inflection": True},
            )
            self.assertNotIn("semantic_scholar_unmatched", lopez["contamination_signals"])

    def test_idempotency_already_migrated_entry_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(SAMPLE_PASSPORT_YAML)
            mig.migrate_passport(p, ss_client=_make_ss_client(), dry_run=False)
            after_first = p.read_text()
            report = mig.migrate_passport(
                p, ss_client=_make_ss_client(), dry_run=False
            )
            after_second = p.read_text()
            self.assertEqual(report["patched"], 0)
            self.assertEqual(report["skipped_already_migrated"], 3)
            self.assertEqual(
                after_first, after_second,
                "re-run on migrated passport must be byte-identical",
            )

    def test_missing_venue_does_not_skip_entry(self) -> None:
        yaml_no_venue = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: novenue2024
    title: No venue
    authors:
      - family: X
        given: Y
    year: 2024
    obtained_via: folder-scan
    source_pointer: file:///refs/novenue.pdf
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(yaml_no_venue)
            report = mig.migrate_passport(
                p, ss_client=_make_ss_client(), dry_run=False
            )
            self.assertEqual(report["patched"], 1)
            self.assertEqual(report["skipped_insufficient_data"], 0)
            doc = mig.load_passport(p)
            sig = doc["literature_corpus"][0]["contamination_signals"]
            self.assertEqual(sig["preprint_post_llm_inflection"], False)
            self.assertIn("semantic_scholar_unmatched", sig)

    def test_partial_fill_recovery_fills_unmatched_field(self) -> None:
        partial_yaml = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: chen2024ai
    title: AI in education
    authors:
      - family: Chen
        given: A
    year: 2024
    venue: arXiv
    doi: 10.1234/abc
    obtained_via: folder-scan
    source_pointer: file:///refs/chen2024.pdf
    contamination_signals:
      preprint_post_llm_inflection: true
    contamination_signals_backfilled_at: '2026-05-15T10:30:00Z'
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(partial_yaml)
            report = mig.migrate_passport(
                p, ss_client=_make_ss_client(unmatched_for_keys=["chen2024ai"]),
                dry_run=False,
            )
            self.assertEqual(report["patched"], 1)
            doc = mig.load_passport(p)
            entry = doc["literature_corpus"][0]
            self.assertEqual(
                entry["contamination_signals"],
                {"preprint_post_llm_inflection": True, "semantic_scholar_unmatched": True},
            )
            self.assertEqual(
                entry["contamination_signals_backfilled_at"],
                "2026-05-15T10:30:00Z",
            )

    def test_partial_fill_without_provenance_sets_backfilled_at(self) -> None:
        ingest_partial_yaml = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: chen2024ai
    title: AI in education
    authors:
      - family: Chen
        given: A
    year: 2024
    venue: arXiv
    doi: 10.1234/abc
    obtained_via: folder-scan
    source_pointer: file:///refs/chen2024.pdf
    contamination_signals:
      preprint_post_llm_inflection: true
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(ingest_partial_yaml)
            mig.migrate_passport(
                p,
                ss_client=_make_ss_client(unmatched_for_keys=["chen2024ai"]),
                dry_run=False,
            )
            doc = mig.load_passport(p)
            entry = doc["literature_corpus"][0]
            self.assertEqual(
                entry["contamination_signals"],
                {"preprint_post_llm_inflection": True, "semantic_scholar_unmatched": True},
            )
            self.assertIn("contamination_signals_backfilled_at", entry)

    def test_partial_fill_with_existing_provenance_preserves_timestamp(self) -> None:
        partial_with_ts = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: chen2024ai
    title: AI in education
    authors:
      - family: Chen
        given: A
    year: 2024
    venue: arXiv
    doi: 10.1234/abc
    obtained_via: folder-scan
    source_pointer: file:///refs/chen2024.pdf
    contamination_signals:
      preprint_post_llm_inflection: true
    contamination_signals_backfilled_at: '2025-01-01T00:00:00Z'
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(partial_with_ts)
            mig.migrate_passport(
                p, ss_client=_make_ss_client(), dry_run=False
            )
            doc = mig.load_passport(p)
            self.assertEqual(
                doc["literature_corpus"][0]["contamination_signals_backfilled_at"],
                "2025-01-01T00:00:00Z",
            )

    def test_verbose_emits_per_entry_decisions(self) -> None:
        import io
        from contextlib import redirect_stderr
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(SAMPLE_PASSPORT_YAML)
            buf = io.StringIO()
            with redirect_stderr(buf):
                mig.migrate_passport(
                    p,
                    ss_client=_make_ss_client(unmatched_for_keys=["chen2024ai"]),
                    dry_run=True,
                    verbose=True,
                )
            output = buf.getvalue()
            self.assertIn("chen2024ai", output)
            self.assertIn("smith2020old", output)
            self.assertIn("lopez2024manual", output)
            self.assertIn("patch", output)

    def test_partial_fill_with_persistent_api_degradation_records_omission_once(self) -> None:
        partial_yaml = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: chen2024ai
    title: AI in education
    authors:
      - family: Chen
        given: A
    year: 2024
    venue: arXiv
    doi: 10.1234/abc
    obtained_via: folder-scan
    source_pointer: file:///refs/chen2024.pdf
    contamination_signals:
      preprint_post_llm_inflection: true
    contamination_signals_backfilled_at: '2026-05-15T10:30:00Z'
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(partial_yaml)
            before = p.read_text()
            from contamination_signals import SemanticScholarUnavailable
            bad_client = MagicMock()
            bad_client.lookup.side_effect = SemanticScholarUnavailable("still down")
            report = mig.migrate_passport(p, ss_client=bad_client, dry_run=False)
            after = p.read_text()
            self.assertEqual(report["patched"], 1)
            self.assertNotEqual(
                before, after, "first degraded run records the omission")
            self.assertIn("contamination_signal_omissions", after)
            self.assertIn("api_degraded", after)
            report2 = mig.migrate_passport(p, ss_client=bad_client, dry_run=False)
            after2 = p.read_text()
            self.assertEqual(report2["patched"], 0)
            self.assertEqual(report2["skipped_already_migrated"], 1)
            self.assertEqual(after, after2, "no rewrite when nothing was added")


    def test_partial_fill_recovery_clears_stale_omission(self) -> None:
        partial_yaml = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: chen2024ai
    title: AI in education
    authors:
      - family: Chen
        given: A
    year: 2024
    venue: arXiv
    doi: 10.1234/abc
    obtained_via: folder-scan
    source_pointer: file:///refs/chen2024.pdf
    contamination_signals:
      preprint_post_llm_inflection: true
    contamination_signals_backfilled_at: '2026-05-15T10:30:00Z'
    contamination_signal_omissions:
      semantic_scholar_unmatched: api_degraded
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(partial_yaml)
            good_client = MagicMock()
            good_client.lookup.return_value = {"matched": True, "paperId": "x"}
            report = mig.migrate_passport(p, ss_client=good_client, dry_run=False)
            self.assertEqual(report["patched"], 1)
            after = p.read_text()
            self.assertIn("semantic_scholar_unmatched: false", after)
            self.assertNotIn(
                "contamination_signal_omissions", after,
                "stale omission must be cleared once the signal computes")

    def test_manual_entry_with_only_preprint_signal_is_complete(self) -> None:
        manual_yaml = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: lopez2024manual
    title: Manual entry
    authors:
      - family: Lopez
        given: C
    year: 2024
    venue: bioRxiv
    obtained_via: manual
    source_pointer: file:///refs/lopez2024.pdf
    contamination_signals:
      preprint_post_llm_inflection: true
    contamination_signals_backfilled_at: '2026-05-15T10:30:00Z'
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(manual_yaml)
            report = mig.migrate_passport(
                p, ss_client=_make_ss_client(), dry_run=False
            )
            self.assertEqual(report["patched"], 0)
            self.assertEqual(report["skipped_already_migrated"], 1)

    def test_insufficient_data_entry_skipped(self) -> None:
        yaml_no_year = """\
origin_skill: deep-research
literature_corpus:
  - citation_key: noyear2024
    title: No year
    authors:
      - family: X
        given: Y
    venue: arXiv
    obtained_via: folder-scan
    source_pointer: file:///refs/noyear.pdf
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(yaml_no_year)
            report = mig.migrate_passport(
                p, ss_client=_make_ss_client(), dry_run=False
            )
            self.assertEqual(report["patched"], 0)
            self.assertEqual(report["skipped_insufficient_data"], 1)

    def test_passport_without_literature_corpus_returns_zero_report(self) -> None:
        yaml_no_corpus = """\
origin_skill: deep-research
verification_status: VERIFIED
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(yaml_no_corpus)
            report = mig.migrate_passport(
                p, ss_client=_make_ss_client(), dry_run=False
            )
            self.assertEqual(report["processed"], 0)
            self.assertEqual(report["patched"], 0)


class DirectoryScanTest(unittest.TestCase):
    def test_scan_dir_finds_yaml_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "passport_a.yaml").write_text(SAMPLE_PASSPORT_YAML)
            (d / "passport_b.yaml").write_text(SAMPLE_PASSPORT_YAML)
            (d / "notes.txt").write_text("ignore me")
            paths = sorted(mig.discover_passports(d))
            self.assertEqual(
                [p.name for p in paths],
                ["passport_a.yaml", "passport_b.yaml"],
            )

    def test_scan_dir_is_non_recursive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "passport.yaml").write_text(SAMPLE_PASSPORT_YAML)
            sub = d / "subdir"
            sub.mkdir()
            (sub / "nested.yaml").write_text(SAMPLE_PASSPORT_YAML)
            paths = sorted(mig.discover_passports(d))
            self.assertEqual([p.name for p in paths], ["passport.yaml"])

    def test_migrate_dir_runs_each_passport(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for name in ("a.yaml", "b.yaml"):
                (d / name).write_text(SAMPLE_PASSPORT_YAML)
            client = _make_ss_client(unmatched_for_keys=["chen2024ai"])
            agg = mig.migrate_directory(d, ss_client=client, dry_run=False)
            self.assertEqual(agg["files_processed"], 2)
            self.assertEqual(agg["entries_patched"], 6)


class RoundTripPreservationTest(unittest.TestCase):
    def test_comments_preserved_after_migration(self) -> None:
        yaml_with_comments = """\
# Top-level comment about this passport
origin_skill: deep-research
literature_corpus:
  - citation_key: chen2024ai  # inline note about chen
    title: AI in education
    authors:
      - family: Chen
        given: A
    year: 2024
    venue: arXiv
    obtained_via: folder-scan
    source_pointer: file:///refs/chen2024.pdf
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "passport.yaml"
            p.write_text(yaml_with_comments)
            mig.migrate_passport(p, ss_client=_make_ss_client(), dry_run=False)
            after = p.read_text()
            self.assertIn("# Top-level comment", after)
            self.assertIn("# inline note about chen", after)


if __name__ == "__main__":
    unittest.main()
