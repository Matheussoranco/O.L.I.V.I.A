#!/usr/bin/env python3
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import contamination_signals as cs  # noqa: E402


class PreprintSignalTest(unittest.TestCase):

    def test_arxiv_2024_returns_true(self) -> None:
        self.assertTrue(cs.compute_preprint_signal({"year": 2024, "venue": "arXiv"}))

    def test_arxiv_2023_returns_false(self) -> None:
        self.assertFalse(cs.compute_preprint_signal({"year": 2023, "venue": "arXiv"}))

    def test_arxiv_2025_returns_true(self) -> None:
        self.assertTrue(cs.compute_preprint_signal({"year": 2025, "venue": "arXiv"}))

    def test_biorxiv_2024_returns_true(self) -> None:
        self.assertTrue(cs.compute_preprint_signal({"year": 2024, "venue": "bioRxiv"}))

    def test_medrxiv_2024_returns_true(self) -> None:
        self.assertTrue(cs.compute_preprint_signal({"year": 2024, "venue": "medRxiv"}))

    def test_ssrn_2024_returns_true(self) -> None:
        self.assertTrue(cs.compute_preprint_signal({"year": 2024, "venue": "SSRN"}))

    def test_research_square_2024_returns_true(self) -> None:
        self.assertTrue(
            cs.compute_preprint_signal({"year": 2024, "venue": "Research Square"})
        )

    def test_preprints_org_2024_returns_true(self) -> None:
        self.assertTrue(
            cs.compute_preprint_signal({"year": 2024, "venue": "Preprints.org"})
        )

    def test_chemrxiv_2024_returns_true(self) -> None:
        self.assertTrue(cs.compute_preprint_signal({"year": 2024, "venue": "ChemRxiv"}))

    def test_eartharxiv_2024_returns_true(self) -> None:
        self.assertTrue(
            cs.compute_preprint_signal({"year": 2024, "venue": "EarthArXiv"})
        )

    def test_osf_preprints_2024_returns_true(self) -> None:
        self.assertTrue(
            cs.compute_preprint_signal({"year": 2024, "venue": "OSF Preprints"})
        )

    def test_techrxiv_2024_returns_true(self) -> None:
        self.assertTrue(cs.compute_preprint_signal({"year": 2024, "venue": "TechRxiv"}))

    def test_non_preprint_venue_2024_returns_false(self) -> None:
        self.assertFalse(
            cs.compute_preprint_signal({"year": 2024, "venue": "Nature"})
        )

    def test_missing_venue_returns_false(self) -> None:
        self.assertFalse(cs.compute_preprint_signal({"year": 2024}))

    def test_missing_year_returns_false(self) -> None:
        self.assertFalse(cs.compute_preprint_signal({"venue": "arXiv"}))

    def test_source_pointer_infers_arxiv(self) -> None:
        self.assertTrue(
            cs.compute_preprint_signal(
                {"year": 2024, "source_pointer": "https://arxiv.org/abs/2401.12345"}
            )
        )

    def test_source_pointer_infers_biorxiv(self) -> None:
        self.assertTrue(
            cs.compute_preprint_signal(
                {"year": 2025, "source_pointer": "https://www.biorxiv.org/content/10.1101/2025.01.01.000000v1"}
            )
        )

    def test_source_pointer_infers_osf_preprints(self) -> None:
        self.assertTrue(
            cs.compute_preprint_signal(
                {"year": 2024, "source_pointer": "https://osf.io/preprints/socarxiv/xyz123"}
            )
        )

    def test_source_pointer_non_preprint_returns_false(self) -> None:
        self.assertFalse(
            cs.compute_preprint_signal(
                {"year": 2024, "source_pointer": "https://nature.com/articles/x"}
            )
        )

    def test_source_pointer_ignored_when_venue_present(self) -> None:
        self.assertFalse(
            cs.compute_preprint_signal(
                {
                    "year": 2024,
                    "venue": "Nature",
                    "source_pointer": "https://arxiv.org/abs/2401.x",
                }
            )
        )

    def test_source_pointer_pre_2024_returns_false(self) -> None:
        self.assertFalse(
            cs.compute_preprint_signal(
                {"year": 2023, "source_pointer": "https://arxiv.org/abs/2301.x"}
            )
        )


class SemanticScholarSignalTest(unittest.TestCase):

    def _entry(self, **overrides):
        base = {
            "citation_key": "chen2024ai",
            "title": "Test paper",
            "authors": [{"family": "Chen", "given": "A"}],
            "year": 2024,
            "doi": "10.1234/xyz",
            "obtained_via": "folder-scan",
        }
        return base | overrides

    def test_manual_entry_returns_none(self) -> None:
        client = MagicMock()
        result = cs.compute_ss_unmatched_signal(
            self._entry(obtained_via="manual"), client
        )
        self.assertIsNone(result)
        client.lookup.assert_not_called()

    def test_ss_match_returns_false(self) -> None:
        client = MagicMock()
        client.lookup.return_value = {"matched": True, "paperId": "abc123"}
        self.assertFalse(cs.compute_ss_unmatched_signal(self._entry(), client))

    def test_ss_no_match_returns_true(self) -> None:
        client = MagicMock()
        client.lookup.return_value = {"matched": False, "paperId": None}
        self.assertTrue(cs.compute_ss_unmatched_signal(self._entry(), client))

    def test_ss_api_degradation_returns_none(self) -> None:
        client = MagicMock()
        client.lookup.side_effect = cs.SemanticScholarUnavailable("rate limit exhausted")
        self.assertIsNone(cs.compute_ss_unmatched_signal(self._entry(), client))

    def test_ss_network_failure_returns_none(self) -> None:
        client = MagicMock()
        client.lookup.side_effect = cs.SemanticScholarUnavailable("connection refused")
        self.assertIsNone(cs.compute_ss_unmatched_signal(self._entry(), client))

    def test_unexpected_exception_propagates(self) -> None:
        client = MagicMock()
        client.lookup.side_effect = ValueError("bug in client")
        with self.assertRaises(ValueError):
            cs.compute_ss_unmatched_signal(self._entry(), client)


class EmissionRulesTest(unittest.TestCase):

    def _entry(self, **overrides):
        base = {
            "year": 2024,
            "venue": "arXiv",
            "obtained_via": "folder-scan",
        }
        return base | overrides

    def test_both_signals_computed_emits_full_object(self) -> None:
        client = MagicMock()
        client.lookup.return_value = {"matched": False}
        result = cs.build_signals_object(self._entry(), client)
        self.assertEqual(
            result,
            {"preprint_post_llm_inflection": True, "semantic_scholar_unmatched": True},
        )

    def test_clean_entry_emits_both_false(self) -> None:
        client = MagicMock()
        client.lookup.return_value = {"matched": True}
        result = cs.build_signals_object(self._entry(year=2023, venue="Nature"), client)
        self.assertEqual(
            result,
            {"preprint_post_llm_inflection": False, "semantic_scholar_unmatched": False},
        )

    def test_manual_entry_omits_unmatched_field(self) -> None:
        client = MagicMock()
        result = cs.build_signals_object(
            self._entry(obtained_via="manual"), client
        )
        self.assertEqual(result, {"preprint_post_llm_inflection": True})
        self.assertNotIn("semantic_scholar_unmatched", result)

    def test_api_degradation_omits_unmatched_field(self) -> None:
        client = MagicMock()
        client.lookup.side_effect = cs.SemanticScholarUnavailable("5xx")
        result = cs.build_signals_object(self._entry(), client)
        self.assertEqual(result, {"preprint_post_llm_inflection": True})
        self.assertNotIn("semantic_scholar_unmatched", result)


class ResetClientOutageLatchHelperTest(unittest.TestCase):

    def test_helper_invokes_reset_when_present(self) -> None:
        client = MagicMock()
        cs.reset_client_outage_latch(client)
        client.reset_outage_latch.assert_called_once()

    def test_helper_no_ops_when_method_absent(self) -> None:
        client = MagicMock(spec=["lookup"])
        cs.reset_client_outage_latch(client)




class BuildSignalsWithOmissionsTest(unittest.TestCase):

    def _entry(self, **over):
        base = {
            "citation_key": "chen2024",
            "title": "AI in education",
            "authors": [{"family": "Chen"}],
            "year": 2024,
            "source_pointer": "file:///x.pdf",
            "obtained_via": "folder-scan",
        }
        base.update(over)
        return base

    def _client(self, *, matched=False, degraded=False):
        client = MagicMock()
        if degraded:
            client.lookup.side_effect = cs.SemanticScholarUnavailable("down")
        else:
            client.lookup.return_value = {"matched": matched, "paperId": "x"}
        return client

    def test_degraded_lookup_yields_omission(self):
        signals, omissions = cs.build_signals_with_omissions(
            self._entry(), self._client(degraded=True))
        self.assertNotIn("semantic_scholar_unmatched", signals)
        self.assertEqual(
            omissions, {"semantic_scholar_unmatched": "api_degraded"})

    def test_computed_lookup_yields_no_omission(self):
        signals, omissions = cs.build_signals_with_omissions(
            self._entry(), self._client(matched=True))
        self.assertIs(signals["semantic_scholar_unmatched"], False)
        self.assertEqual(omissions, {})

    def test_manual_entry_yields_no_omission(self):
        signals, omissions = cs.build_signals_with_omissions(
            self._entry(obtained_via="manual"), self._client(degraded=True))
        self.assertNotIn("semantic_scholar_unmatched", signals)
        self.assertEqual(omissions, {})

    def test_no_arxiv_id_skips_arxiv_row(self):
        ax = MagicMock()
        signals, omissions = cs.build_signals_with_omissions(
            self._entry(), self._client(), ax)
        self.assertNotIn("arxiv_unmatched", signals)
        self.assertEqual(omissions, {})
        ax.arxiv_id_lookup.assert_not_called()

    def test_degraded_arxiv_yields_omission(self):
        ax = MagicMock()
        ax.arxiv_id_lookup.side_effect = cs.ArxivUnavailable("down")
        ax.title_search.side_effect = cs.ArxivUnavailable("down")
        signals, omissions = cs.build_signals_with_omissions(
            self._entry(arxiv_id="2401.00001"), self._client(), ax)
        self.assertEqual(omissions.get("arxiv_unmatched"), "api_degraded")

    def test_build_signals_object_stays_equivalent(self):
        for client in (self._client(), self._client(degraded=True)):
            entry = self._entry()
            self.assertEqual(
                cs.build_signals_object(entry, client),
                cs.build_signals_with_omissions(entry, client)[0])


class OmissionHelpersTest(unittest.TestCase):

    def test_record_then_rerecord_is_idempotent(self):
        entry = {}
        self.assertTrue(cs.record_signal_omission(entry, "openalex_unmatched"))
        self.assertFalse(cs.record_signal_omission(entry, "openalex_unmatched"))
        self.assertEqual(
            entry["contamination_signal_omissions"],
            {"openalex_unmatched": "api_degraded"})

    def test_clear_removes_key_and_empty_object(self):
        entry = {"contamination_signal_omissions": {
            "openalex_unmatched": "api_degraded"}}
        self.assertTrue(cs.clear_signal_omission(entry, "openalex_unmatched"))
        self.assertNotIn("contamination_signal_omissions", entry)

    def test_clear_keeps_other_keys(self):
        entry = {"contamination_signal_omissions": {
            "openalex_unmatched": "api_degraded",
            "crossref_unmatched": "api_degraded"}}
        self.assertTrue(cs.clear_signal_omission(entry, "openalex_unmatched"))
        self.assertEqual(
            entry["contamination_signal_omissions"],
            {"crossref_unmatched": "api_degraded"})

    def test_clear_on_absent_is_noop(self):
        entry = {}
        self.assertFalse(cs.clear_signal_omission(entry, "openalex_unmatched"))
        self.assertEqual(entry, {})


if __name__ == "__main__":
    unittest.main()




class ResolveOpenAlexUnmatchedTest(unittest.TestCase):

    def test_match(self):
        from contamination_signals import resolve_openalex_unmatched

        mock_client = MagicMock()
        mock_client.doi_lookup_with_title_check.return_value = {"title": "X"}

        entry = {
            "title": "X",
            "doi": "10.5555/abc",
            "obtained_via": "zotero-bbt-export",
        }
        result = resolve_openalex_unmatched(entry, mock_client)
        self.assertIs(result, False)

    def test_no_match(self):
        from contamination_signals import resolve_openalex_unmatched

        mock_client = MagicMock()
        mock_client.doi_lookup_with_title_check.return_value = None
        mock_client.title_search.return_value = None

        entry = {
            "title": "Nonexistent Paper",
            "doi": "10.5555/fake",
            "obtained_via": "folder-scan",
        }
        result = resolve_openalex_unmatched(entry, mock_client)
        self.assertIs(result, True)

    def test_manual_exempt(self):
        from contamination_signals import resolve_openalex_unmatched

        mock_client = MagicMock()
        entry = {"title": "X", "obtained_via": "manual"}
        result = resolve_openalex_unmatched(entry, mock_client)
        self.assertIsNone(result)
        mock_client.doi_lookup_with_title_check.assert_not_called()
        mock_client.title_search.assert_not_called()

    def test_doi_absent_falls_through_to_title(self):
        from contamination_signals import resolve_openalex_unmatched

        mock_client = MagicMock()
        mock_client.title_search.return_value = {"title": "X"}

        entry = {"title": "X", "obtained_via": "zotero-bbt-export"}
        result = resolve_openalex_unmatched(entry, mock_client)
        self.assertIs(result, False)
        mock_client.doi_lookup_with_title_check.assert_not_called()

    def test_api_down_raises(self):
        from contamination_signals import resolve_openalex_unmatched
        from openalex_client import OpenAlexUnavailable

        mock_client = MagicMock()
        mock_client.doi_lookup_with_title_check.side_effect = OpenAlexUnavailable("down")

        entry = {"title": "X", "doi": "10.5555/abc", "obtained_via": "folder-scan"}
        with self.assertRaises(OpenAlexUnavailable):
            resolve_openalex_unmatched(entry, mock_client)




class ResolveCrossrefUnmatchedTest(unittest.TestCase):

    def test_match(self):
        from contamination_signals import resolve_crossref_unmatched

        mock_client = MagicMock()
        mock_client.doi_lookup_with_title_check.return_value = {"title": ["X"]}

        entry = {
            "title": "X",
            "doi": "10.5555/abc",
            "obtained_via": "zotero-bbt-export",
        }
        result = resolve_crossref_unmatched(entry, mock_client)
        self.assertIs(result, False)

    def test_no_match(self):
        from contamination_signals import resolve_crossref_unmatched

        mock_client = MagicMock()
        mock_client.doi_lookup_with_title_check.return_value = None
        mock_client.title_search.return_value = None

        entry = {
            "title": "Nonexistent",
            "doi": "10.5555/fake",
            "obtained_via": "folder-scan",
        }
        result = resolve_crossref_unmatched(entry, mock_client)
        self.assertIs(result, True)

    def test_manual_exempt(self):
        from contamination_signals import resolve_crossref_unmatched

        mock_client = MagicMock()
        entry = {"title": "X", "obtained_via": "manual"}
        result = resolve_crossref_unmatched(entry, mock_client)
        self.assertIsNone(result)
        mock_client.doi_lookup_with_title_check.assert_not_called()
        mock_client.title_search.assert_not_called()

    def test_doi_absent_falls_through_to_title(self):
        from contamination_signals import resolve_crossref_unmatched

        mock_client = MagicMock()
        mock_client.title_search.return_value = {"title": ["X"]}

        entry = {"title": "X", "obtained_via": "obsidian-vault"}
        result = resolve_crossref_unmatched(entry, mock_client)
        self.assertIs(result, False)
        mock_client.doi_lookup_with_title_check.assert_not_called()

    def test_api_down_raises(self):
        from contamination_signals import resolve_crossref_unmatched
        from crossref_client import CrossrefUnavailable

        mock_client = MagicMock()
        mock_client.doi_lookup_with_title_check.side_effect = CrossrefUnavailable("down")

        entry = {"title": "X", "doi": "10.5555/abc", "obtained_via": "folder-scan"}
        with self.assertRaises(CrossrefUnavailable):
            resolve_crossref_unmatched(entry, mock_client)




class ResolveArxivUnmatchedTest(unittest.TestCase):

    def test_match(self):
        from contamination_signals import resolve_arxiv_unmatched

        mock_client = MagicMock()
        mock_client.arxiv_id_lookup.return_value = {"title": "X", "year": 2017}

        entry = {
            "title": "X",
            "arxiv_id": "1706.03762",
            "obtained_via": "zotero-bbt-export",
        }
        result = resolve_arxiv_unmatched(entry, mock_client)
        self.assertIs(result, False)

    def test_no_match(self):
        from contamination_signals import resolve_arxiv_unmatched

        mock_client = MagicMock()
        mock_client.arxiv_id_lookup.return_value = None
        mock_client.title_search.return_value = None

        entry = {
            "title": "Nonexistent",
            "arxiv_id": "9999.99999",
            "obtained_via": "folder-scan",
        }
        result = resolve_arxiv_unmatched(entry, mock_client)
        self.assertIs(result, True)

    def test_manual_exempt(self):
        from contamination_signals import resolve_arxiv_unmatched

        mock_client = MagicMock()
        entry = {"title": "X", "arxiv_id": "1706.03762", "obtained_via": "manual"}
        result = resolve_arxiv_unmatched(entry, mock_client)
        self.assertIsNone(result)
        mock_client.arxiv_id_lookup.assert_not_called()
        mock_client.title_search.assert_not_called()

    def test_arxiv_id_absent_skips_resolver(self):
        from contamination_signals import resolve_arxiv_unmatched

        mock_client = MagicMock()

        entry = {"title": "X", "obtained_via": "obsidian-vault"}
        result = resolve_arxiv_unmatched(entry, mock_client)
        self.assertIsNone(result)
        mock_client.arxiv_id_lookup.assert_not_called()
        mock_client.title_search.assert_not_called()

    def test_arxiv_id_miss_falls_through_to_title(self):
        from contamination_signals import resolve_arxiv_unmatched

        mock_client = MagicMock()
        mock_client.arxiv_id_lookup.return_value = None
        mock_client.title_search.return_value = {"title": "X", "year": 2017}

        entry = {"title": "X", "arxiv_id": "1706.03762", "obtained_via": "folder-scan"}
        result = resolve_arxiv_unmatched(entry, mock_client)
        self.assertIs(result, False)
        mock_client.title_search.assert_called_once()

    def test_api_down_raises(self):
        from contamination_signals import resolve_arxiv_unmatched
        from arxiv_client import ArxivUnavailable

        mock_client = MagicMock()
        mock_client.arxiv_id_lookup.side_effect = ArxivUnavailable("down")

        entry = {"title": "X", "arxiv_id": "1706.03762", "obtained_via": "folder-scan"}
        with self.assertRaises(ArxivUnavailable):
            resolve_arxiv_unmatched(entry, mock_client)




class BuildSignalsArxivExtensionTest(unittest.TestCase):

    def _entry(self, **overrides):
        base = {"year": 2024, "venue": "arXiv", "obtained_via": "folder-scan"}
        return base | overrides

    def test_no_arxiv_client_omits_arxiv_field(self) -> None:
        ss = MagicMock()
        ss.lookup.return_value = {"matched": True}
        result = cs.build_signals_object(self._entry(), ss)
        self.assertNotIn("arxiv_unmatched", result)

    def test_arxiv_client_emits_arxiv_field(self) -> None:
        ss = MagicMock()
        ss.lookup.return_value = {"matched": True}
        ax = MagicMock()
        ax.arxiv_id_lookup.return_value = None
        ax.title_search.return_value = None
        result = cs.build_signals_object(
            self._entry(arxiv_id="9999.99999"), ss, arxiv_client=ax
        )
        self.assertIs(result["arxiv_unmatched"], True)

    def test_no_arxiv_id_omits_arxiv_field_even_with_client(self) -> None:
        ss = MagicMock()
        ss.lookup.return_value = {"matched": True}
        ax = MagicMock()
        result = cs.build_signals_object(
            self._entry(), ss, arxiv_client=ax
        )
        self.assertNotIn("arxiv_unmatched", result)
        ax.arxiv_id_lookup.assert_not_called()
        ax.title_search.assert_not_called()

    def test_manual_entry_omits_arxiv_field_even_with_client(self) -> None:
        ss = MagicMock()
        ax = MagicMock()
        result = cs.build_signals_object(
            self._entry(obtained_via="manual", arxiv_id="1706.03762"), ss,
            arxiv_client=ax
        )
        self.assertNotIn("arxiv_unmatched", result)
        ax.arxiv_id_lookup.assert_not_called()

    def test_arxiv_api_down_omits_arxiv_field(self) -> None:
        ss = MagicMock()
        ss.lookup.return_value = {"matched": True}
        ax = MagicMock()
        ax.arxiv_id_lookup.side_effect = cs.ArxivUnavailable("5xx")
        result = cs.build_signals_object(
            self._entry(arxiv_id="1706.03762"), ss, arxiv_client=ax
        )
        self.assertNotIn("arxiv_unmatched", result)




class _FakeCache:

    def __init__(self, seed=None):
        self._store = dict(seed or {})
        self.get_calls = []
        self.put_calls = []

    def get(self, citation_key, resolver_name, query_form):
        self.get_calls.append((citation_key, resolver_name, query_form))
        return self._store.get((citation_key, resolver_name, query_form))

    def put(self, citation_key, resolver_name, query_form, response):
        self.put_calls.append((citation_key, resolver_name, query_form, response))
        self._store[(citation_key, resolver_name, query_form)] = response


class ResolveCrossrefCacheTest(unittest.TestCase):

    def _entry(self, **overrides):
        base = {
            "citation_key": "vaswani2017",
            "title": "Attention Is All You Need",
            "doi": "10.5555/abc",
            "obtained_via": "folder-scan",
        }
        return base | overrides

    def test_cache_none_is_byte_equivalent(self):
        from contamination_signals import resolve_crossref_unmatched

        client = MagicMock()
        client.doi_lookup_with_title_check.return_value = {"title": ["X"]}
        result = resolve_crossref_unmatched(self._entry(), client, cache=None)
        self.assertIs(result, False)
        client.doi_lookup_with_title_check.assert_called_once()

    def test_cache_hit_skips_network(self):
        from contamination_signals import resolve_crossref_unmatched

        client = MagicMock()
        qf = "doi:10.5555/abc|title:Attention Is All You Need"
        cache = _FakeCache(seed={
            ("vaswani2017", "crossref", qf): {
                "matched": True, "matched_by": "doi",
                "decision_version": cs.RESOLVER_DECISION_VERSION,
            }
        })
        result = resolve_crossref_unmatched(self._entry(), client, cache=cache)
        self.assertIs(result, False)
        client.doi_lookup_with_title_check.assert_not_called()
        client.title_search.assert_not_called()

    def test_stale_pre_v5_row_forces_recompute(self):
        from contamination_signals import resolve_crossref_unmatched

        client = MagicMock()
        client.doi_lookup_with_title_check.return_value = None
        client.title_search.return_value = None
        qf = "doi:10.5555/abc|title:Attention Is All You Need"
        cache = _FakeCache(seed={
            ("vaswani2017", "crossref", qf): {
                "matched": True, "matched_by": "title",
            }
        })
        result = resolve_crossref_unmatched(self._entry(), client, cache=cache)
        self.assertIs(result, True)
        client.title_search.assert_called_once()
        _, _, _, response = cache.put_calls[0]
        self.assertEqual(
            response["decision_version"], cs.RESOLVER_DECISION_VERSION
        )

    def test_cache_miss_calls_network_and_populates(self):
        from contamination_signals import resolve_crossref_unmatched

        client = MagicMock()
        client.doi_lookup_with_title_check.return_value = None
        client.title_search.return_value = None
        cache = _FakeCache()
        result = resolve_crossref_unmatched(self._entry(), client, cache=cache)
        self.assertIs(result, True)
        self.assertEqual(len(cache.put_calls), 1)
        _, resolver, qf, response = cache.put_calls[0]
        self.assertEqual(resolver, "crossref")
        self.assertIs(response["matched"], False)

    def test_malformed_cache_payload_treated_as_miss(self):
        from contamination_signals import resolve_crossref_unmatched

        client = MagicMock()
        client.doi_lookup_with_title_check.return_value = {"title": ["X"]}
        qf = "doi:10.5555/abc|title:Attention Is All You Need"
        cache = _FakeCache(seed={
            ("vaswani2017", "crossref", qf): {"legacy": "no matched key"}
        })
        result = resolve_crossref_unmatched(self._entry(), client, cache=cache)
        self.assertIs(result, False)
        client.doi_lookup_with_title_check.assert_called_once()

    def test_degradation_is_not_cached(self):
        from contamination_signals import resolve_crossref_unmatched
        from crossref_client import CrossrefUnavailable

        client = MagicMock()
        client.doi_lookup_with_title_check.side_effect = CrossrefUnavailable("down")
        cache = _FakeCache()
        with self.assertRaises(CrossrefUnavailable):
            resolve_crossref_unmatched(self._entry(), client, cache=cache)
        self.assertEqual(cache.put_calls, [])

    def test_manual_entry_does_not_touch_cache(self):
        from contamination_signals import resolve_crossref_unmatched

        client = MagicMock()
        cache = _FakeCache()
        result = resolve_crossref_unmatched(
            self._entry(obtained_via="manual"), client, cache=cache
        )
        self.assertIsNone(result)
        self.assertEqual(cache.get_calls, [])
        self.assertEqual(cache.put_calls, [])


class ResolveArxivCacheTest(unittest.TestCase):

    def _entry(self, **overrides):
        base = {
            "citation_key": "vaswani2017",
            "title": "Attention Is All You Need",
            "arxiv_id": "1706.03762",
            "obtained_via": "folder-scan",
        }
        return base | overrides

    def test_cache_hit_skips_network(self):
        from contamination_signals import resolve_arxiv_unmatched

        client = MagicMock()
        qf = "arxiv:1706.03762|title:Attention Is All You Need"
        cache = _FakeCache(seed={
            ("vaswani2017", "arxiv", qf): {
                "matched": False, "matched_by": None,
                "decision_version": cs.RESOLVER_DECISION_VERSION,
            }
        })
        result = resolve_arxiv_unmatched(self._entry(), client, cache=cache)
        self.assertIs(result, True)
        client.arxiv_id_lookup.assert_not_called()

    def test_stale_pre_v5_row_forces_recompute(self):
        from contamination_signals import resolve_arxiv_unmatched

        client = MagicMock()
        client.arxiv_id_lookup.return_value = None
        client.title_search.return_value = None
        qf = "arxiv:1706.03762|title:Attention Is All You Need"
        cache = _FakeCache(seed={
            ("vaswani2017", "arxiv", qf): {
                "matched": True, "matched_by": "title",
            }
        })
        result = resolve_arxiv_unmatched(self._entry(), client, cache=cache)
        self.assertIs(result, True)
        client.arxiv_id_lookup.assert_called_once()

    def test_cache_miss_populates(self):
        from contamination_signals import resolve_arxiv_unmatched

        client = MagicMock()
        client.arxiv_id_lookup.return_value = {"title": "X", "year": 2017}
        cache = _FakeCache()
        result = resolve_arxiv_unmatched(self._entry(), client, cache=cache)
        self.assertIs(result, False)
        self.assertEqual(len(cache.put_calls), 1)
        _, resolver, _, response = cache.put_calls[0]
        self.assertEqual(resolver, "arxiv")
        self.assertIs(response["matched"], True)


class SemanticScholarCacheTest(unittest.TestCase):

    def _entry(self, **overrides):
        base = {
            "citation_key": "chen2024ai",
            "title": "Test paper",
            "doi": "10.1234/xyz",
            "obtained_via": "folder-scan",
        }
        return base | overrides

    def test_cache_none_byte_equivalent(self):
        client = MagicMock()
        client.lookup.return_value = {"matched": True}
        self.assertFalse(cs.compute_ss_unmatched_signal(self._entry(), client, cache=None))
        client.lookup.assert_called_once()

    def test_cache_hit_skips_lookup(self):
        client = MagicMock()
        qf = "doi:10.1234/xyz|title:Test paper"
        cache = _FakeCache(seed={
            ("chen2024ai", "semantic_scholar", qf): {
                "matched": False, "matched_by": None,
                "decision_version": cs.RESOLVER_DECISION_VERSION,
            }
        })
        result = cs.compute_ss_unmatched_signal(self._entry(), client, cache=cache)
        self.assertTrue(result)
        client.lookup.assert_not_called()

    def test_stale_pre_v5_row_forces_recompute(self):
        client = MagicMock()
        client.lookup.return_value = {"matched": False}
        qf = "doi:10.1234/xyz|title:Test paper"
        cache = _FakeCache(seed={
            ("chen2024ai", "semantic_scholar", qf): {
                "matched": True, "matched_by": "title",
            }
        })
        result = cs.compute_ss_unmatched_signal(self._entry(), client, cache=cache)
        self.assertTrue(result)
        client.lookup.assert_called_once()

    def test_cache_miss_populates(self):
        client = MagicMock()
        client.lookup.return_value = {"matched": True}
        cache = _FakeCache()
        result = cs.compute_ss_unmatched_signal(self._entry(), client, cache=cache)
        self.assertFalse(result)
        self.assertEqual(len(cache.put_calls), 1)
        _, resolver, _, response = cache.put_calls[0]
        self.assertEqual(resolver, "semantic_scholar")
        self.assertIs(response["matched"], True)

    def test_manual_does_not_touch_cache(self):
        client = MagicMock()
        cache = _FakeCache()
        result = cs.compute_ss_unmatched_signal(
            self._entry(obtained_via="manual"), client, cache=cache
        )
        self.assertIsNone(result)
        self.assertEqual(cache.get_calls, [])
        self.assertEqual(cache.put_calls, [])

    def test_degradation_not_cached(self):
        client = MagicMock()
        client.lookup.side_effect = cs.SemanticScholarUnavailable("5xx")
        cache = _FakeCache()
        result = cs.compute_ss_unmatched_signal(self._entry(), client, cache=cache)
        self.assertIsNone(result)
        self.assertEqual(cache.put_calls, [])




class ResolveDoiThenTitleQueriedByTest(unittest.TestCase):

    def test_doi_match_queried_by_id(self):
        client = MagicMock()
        client.doi_lookup_with_title_check.return_value = {"title": ["X"]}
        unmatched, matched_by, queried_by = cs._resolve_doi_then_title(
            {"title": "X", "doi": "10.5/x"}, client
        )
        self.assertIs(unmatched, False)
        self.assertEqual(matched_by, "doi")
        self.assertEqual(queried_by, "id")

    def test_doi_present_but_unmatched_queried_by_id(self):
        client = MagicMock()
        client.doi_lookup_with_title_check.return_value = None
        client.title_search.return_value = None
        unmatched, matched_by, queried_by = cs._resolve_doi_then_title(
            {"title": "Ghost", "doi": "10.5/fake"}, client
        )
        self.assertIs(unmatched, True)
        self.assertIsNone(matched_by)
        self.assertEqual(queried_by, "id")

    def test_no_doi_unmatched_queried_by_title(self):
        client = MagicMock()
        client.title_search.return_value = None
        unmatched, matched_by, queried_by = cs._resolve_doi_then_title(
            {"title": "Unindexed regional paper"}, client
        )
        self.assertIs(unmatched, True)
        self.assertIsNone(matched_by)
        self.assertEqual(queried_by, "title")

    def test_no_doi_title_match_queried_by_title(self):
        client = MagicMock()
        client.title_search.return_value = {"title": ["X"]}
        unmatched, matched_by, queried_by = cs._resolve_doi_then_title(
            {"title": "X"}, client
        )
        self.assertIs(unmatched, False)
        self.assertEqual(matched_by, "title")
        self.assertEqual(queried_by, "title")


class ResolveArxivQueriedByTest(unittest.TestCase):

    def test_arxiv_id_present_unmatched_queried_by_id(self):
        client = MagicMock()
        client.arxiv_id_lookup.return_value = None
        client.title_search.return_value = None
        unmatched, matched_by, queried_by = cs._resolve_arxiv_id_then_title(
            {"title": "Ghost", "arxiv_id": "9999.99999"}, client
        )
        self.assertIs(unmatched, True)
        self.assertEqual(queried_by, "id")


    def test_arxiv_id_match_queried_by_id(self):
        client = MagicMock()
        client.arxiv_id_lookup.return_value = {"title": "X", "year": 2017}
        unmatched, matched_by, queried_by = cs._resolve_arxiv_id_then_title(
            {"title": "X", "arxiv_id": "1706.03762"}, client
        )
        self.assertIs(unmatched, False)
        self.assertEqual(matched_by, "arxiv")
        self.assertEqual(queried_by, "id")
