#!/usr/bin/env python3
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import migrate_literature_corpus_to_v3_9_0 as mig  # noqa: E402

from openalex_client import OpenAlexUnavailable  # noqa: E402
from crossref_client import CrossrefUnavailable  # noqa: E402



def _make_oa_client(matched_dois: frozenset[str] | None = None, matched_titles: frozenset[str] | None = None):
    matched_dois = matched_dois or frozenset()
    matched_titles = matched_titles or frozenset()
    client = MagicMock()

    def doi_lookup(doi, expected_title):
        if doi in matched_dois:
            return {"title": expected_title}
        return None

    def title_search(title, year=None):
        if title in matched_titles:
            return {"title": title}
        return None

    client.doi_lookup_with_title_check.side_effect = doi_lookup
    client.title_search.side_effect = title_search
    return client


def _make_cr_client(matched_dois: frozenset[str] | None = None, matched_titles: frozenset[str] | None = None):
    matched_dois = matched_dois or frozenset()
    matched_titles = matched_titles or frozenset()
    client = MagicMock()

    def doi_lookup(doi, expected_title):
        if doi in matched_dois:
            return {"title": expected_title}
        return None

    def title_search(title, year=None):
        if title in matched_titles:
            return {"title": title}
        return None

    client.doi_lookup_with_title_check.side_effect = doi_lookup
    client.title_search.side_effect = title_search
    return client


def _make_passport(tmp_path, entries):
    from ruamel.yaml import YAML
    p = tmp_path / "passport.yaml"
    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    with p.open("w") as f:
        y.dump({"version": 9, "literature_corpus": entries}, f)
    return p


class DryRunTest(unittest.TestCase):
    def test_dry_run_does_not_modify_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "smith2024",
                "title": "Some Paper",
                "authors": [{"family": "Smith"}],
                "year": 2024,
                "source_pointer": "doi:10.5555/abc",
                "doi": "10.5555/abc",
                "obtained_via": "folder-scan",
                "contamination_signals": {
                    "preprint_post_llm_inflection": False,
                    "semantic_scholar_unmatched": True,
                },
            }])
            before = p.read_bytes()
            report = mig.migrate_passport(
                p,
                oa_client=_make_oa_client(),
                cr_client=_make_cr_client(),
                dry_run=True,
            )
            after = p.read_bytes()
            self.assertEqual(before, after, "dry-run must not write")
            self.assertEqual(report["would_add"] if "would_add" in report else report["patched"], 1)


class BackfillTest(unittest.TestCase):
    def test_backfill_populates_two_new_fields(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "smith2024",
                "title": "Real Paper",
                "authors": [{"family": "Smith"}],
                "year": 2024,
                "source_pointer": "doi:10.5555/abc",
                "doi": "10.5555/abc",
                "obtained_via": "folder-scan",
                "contamination_signals": {
                    "preprint_post_llm_inflection": False,
                    "semantic_scholar_unmatched": False,
                },
            }])
            oa = _make_oa_client(matched_dois=frozenset(["10.5555/abc"]))
            cr = _make_cr_client()

            report = mig.migrate_passport(
                p, oa_client=oa, cr_client=cr, dry_run=False
            )
            self.assertEqual(report["patched"], 1)
            doc = mig.load_passport(p)
            sig = doc["literature_corpus"][0]["contamination_signals"]
            self.assertIs(sig["openalex_unmatched"], False)
            self.assertIs(sig["crossref_unmatched"], True)


class ManualSkipTest(unittest.TestCase):
    def test_manual_entry_skipped_entirely(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "manual1",
                "title": "User curated",
                "authors": [{"family": "User"}],
                "year": 2024,
                "source_pointer": "manual:1",
                "obtained_via": "manual",
                "contamination_signals": {
                    "preprint_post_llm_inflection": True,
                },
            }])
            before = p.read_bytes()
            report = mig.migrate_passport(
                p,
                oa_client=_make_oa_client(),
                cr_client=_make_cr_client(),
                dry_run=False,
            )
            after = p.read_bytes()
            self.assertEqual(before, after, "Manual entry was modified")
            self.assertEqual(report["patched"], 0)
            self.assertEqual(report["skipped_manual"], 1)


class PreV373SkipTest(unittest.TestCase):
    def test_pre_v3_7_3_entry_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "legacy1",
                "title": "Old entry",
                "authors": [{"family": "Old"}],
                "year": 2020,
                "source_pointer": "doi:10.5555/old",
                "obtained_via": "folder-scan",
            }])
            before = p.read_bytes()
            report = mig.migrate_passport(
                p,
                oa_client=_make_oa_client(),
                cr_client=_make_cr_client(),
                dry_run=False,
            )
            after = p.read_bytes()
            self.assertEqual(before, after, "Pre-v3.7.3 entry was modified")
            self.assertEqual(report["patched"], 0)
            self.assertEqual(report["skipped_pre_v3_7_3"], 1)


class IdempotencyTest(unittest.TestCase):
    def test_idempotent_stable_fields(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "complete",
                "title": "Fully indexed",
                "authors": [{"family": "Yes"}],
                "year": 2024,
                "source_pointer": "doi:10.5555/yes",
                "doi": "10.5555/yes",
                "obtained_via": "folder-scan",
                "contamination_signals": {
                    "preprint_post_llm_inflection": False,
                    "semantic_scholar_unmatched": False,
                    "openalex_unmatched": False,
                    "crossref_unmatched": False,
                },
            }])
            before = p.read_bytes()
            report = mig.migrate_passport(
                p,
                oa_client=_make_oa_client(),
                cr_client=_make_cr_client(),
                dry_run=False,
            )
            after = p.read_bytes()
            self.assertEqual(before, after, "Already-complete entry was modified")
            self.assertEqual(report["patched"], 0)
            self.assertEqual(report["skipped_complete"], 1)


class PartialDegradationTest(unittest.TestCase):
    def test_partial_degradation_fills_only_missing_field(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "partial",
                "title": "Partial backfill",
                "authors": [{"family": "X"}],
                "year": 2024,
                "source_pointer": "doi:10.5555/p",
                "doi": "10.5555/p",
                "obtained_via": "folder-scan",
                "contamination_signals": {
                    "preprint_post_llm_inflection": False,
                    "semantic_scholar_unmatched": False,
                    "crossref_unmatched": False,
                },
            }])
            oa = _make_oa_client(matched_dois=frozenset(["10.5555/p"]))
            cr = _make_cr_client()

            report = mig.migrate_passport(
                p, oa_client=oa, cr_client=cr, dry_run=False
            )
            self.assertEqual(report["patched"], 1)

            doc = mig.load_passport(p)
            sig = doc["literature_corpus"][0]["contamination_signals"]
            self.assertIs(sig["openalex_unmatched"], False)
            self.assertIs(sig["crossref_unmatched"], False)

            cr.doi_lookup_with_title_check.assert_not_called()
            cr.title_search.assert_not_called()


class ParallelDispatchTest(unittest.TestCase):

    _BARRIER_TIMEOUT_S = 5

    def test_both_resolvers_dispatched_in_parallel(self) -> None:
        import threading

        barrier = threading.Barrier(2, timeout=self._BARRIER_TIMEOUT_S)

        def _gated_oa_doi_lookup(doi, expected_title):
            barrier.wait()
            return None

        def _gated_cr_doi_lookup(doi, expected_title):
            barrier.wait()
            return None

        oa = MagicMock()
        oa.doi_lookup_with_title_check.side_effect = _gated_oa_doi_lookup
        oa.title_search.side_effect = lambda title, year=None: None
        cr = MagicMock()
        cr.doi_lookup_with_title_check.side_effect = _gated_cr_doi_lookup
        cr.title_search.side_effect = lambda title, year=None: None

        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "parallel",
                "title": "Parallel dispatch",
                "authors": [{"family": "P"}],
                "year": 2024,
                "source_pointer": "doi:10.5555/par",
                "doi": "10.5555/par",
                "obtained_via": "folder-scan",
                "contamination_signals": {
                    "preprint_post_llm_inflection": False,
                    "semantic_scholar_unmatched": True,
                },
            }])

            report = mig.migrate_passport(
                p, oa_client=oa, cr_client=cr, dry_run=False
            )

            self.assertEqual(report["patched"], 1)
            doc = mig.load_passport(p)
            sig = doc["literature_corpus"][0]["contamination_signals"]
            self.assertIs(sig["openalex_unmatched"], True)
            self.assertIs(sig["crossref_unmatched"], True)


class ApiDownDegradationTest(unittest.TestCase):

    def test_openalex_down_omits_field_and_fills_crossref(self) -> None:
        oa = MagicMock()
        oa.doi_lookup_with_title_check.side_effect = OpenAlexUnavailable(
            "openalex 503"
        )
        oa.title_search.side_effect = OpenAlexUnavailable("openalex 503")
        cr = _make_cr_client()

        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [{
                "citation_key": "oa_down",
                "title": "OpenAlex down",
                "authors": [{"family": "D"}],
                "year": 2024,
                "source_pointer": "doi:10.5555/down",
                "doi": "10.5555/down",
                "obtained_via": "folder-scan",
                "contamination_signals": {
                    "preprint_post_llm_inflection": False,
                    "semantic_scholar_unmatched": True,
                },
            }])

            report = mig.migrate_passport(
                p, oa_client=oa, cr_client=cr, dry_run=False
            )

            self.assertEqual(report["patched"], 1)
            self.assertEqual(report["degraded_openalex"], 1)
            self.assertEqual(report["degraded_crossref"], 0)

            doc = mig.load_passport(p)
            sig = doc["literature_corpus"][0]["contamination_signals"]
            self.assertNotIn("openalex_unmatched", sig)
            self.assertIs(sig["crossref_unmatched"], True)




class OmissionProvenanceTest(unittest.TestCase):

    def _entry(self):
        return {
            "citation_key": "chen2024ai",
            "title": "AI in education",
            "authors": [{"family": "Chen", "given": "A"}],
            "year": 2024,
            "source_pointer": "file:///refs/chen2024.pdf",
            "doi": "10.1234/abc",
            "obtained_via": "folder-scan",
            "contamination_signals": {
                "preprint_post_llm_inflection": False,
                "semantic_scholar_unmatched": False,
            },
        }

    def _degraded_oa(self):
        client = MagicMock()
        client.doi_lookup_with_title_check.side_effect = OpenAlexUnavailable("down")
        client.title_search.side_effect = OpenAlexUnavailable("down")
        return client

    def test_degraded_lookup_records_omission(self):
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [self._entry()])
            report = mig.migrate_passport(
                p, oa_client=self._degraded_oa(), cr_client=_make_cr_client(),
                dry_run=False)
            self.assertEqual(report["degraded_openalex"], 1)
            entry = mig.load_passport(p)["literature_corpus"][0]
            self.assertEqual(
                entry["contamination_signal_omissions"],
                {"openalex_unmatched": "api_degraded"})
            self.assertIn("crossref_unmatched", entry["contamination_signals"])

    def test_degraded_rerun_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [self._entry()])
            mig.migrate_passport(
                p, oa_client=self._degraded_oa(), cr_client=_make_cr_client(),
                dry_run=False)
            before = p.read_text()
            report2 = mig.migrate_passport(
                p, oa_client=self._degraded_oa(), cr_client=_make_cr_client(),
                dry_run=False)
            self.assertEqual(report2["patched"], 0)
            self.assertEqual(before, p.read_text())

    def test_recovery_clears_stale_omission(self):
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [self._entry()])
            mig.migrate_passport(
                p, oa_client=self._degraded_oa(), cr_client=_make_cr_client(),
                dry_run=False)
            mig.migrate_passport(
                p, oa_client=_make_oa_client(), cr_client=_make_cr_client(),
                dry_run=False)
            entry = mig.load_passport(p)["literature_corpus"][0]
            self.assertIn("openalex_unmatched", entry["contamination_signals"])
            self.assertNotIn("contamination_signal_omissions", entry)

    def test_dry_run_reports_omission_without_writing(self):
        with tempfile.TemporaryDirectory() as td:
            p = _make_passport(Path(td), [self._entry()])
            before = p.read_text()
            report = mig.migrate_passport(
                p, oa_client=self._degraded_oa(), cr_client=_make_cr_client(),
                dry_run=True)
            self.assertEqual(report["degraded_openalex"], 1)
            self.assertEqual(before, p.read_text())


if __name__ == "__main__":
    unittest.main()
