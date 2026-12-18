#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))


def _json_resp(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__ = MagicMock(return_value=None)
    return resp


def _atom(*titles: str) -> bytes:
    entries = "".join(
        "<entry>"
        "<id>http://arxiv.org/abs/1706.03762v5</id>"
        f"<title>{t}</title>"
        "<published>2017-06-12T00:00:00Z</published>"
        "</entry>"
        for t in titles
    )
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        + entries
        + "</feed>"
    )
    return body.encode("utf-8")


def _atom_resp(*titles: str) -> MagicMock:
    resp = MagicMock()
    resp.read.return_value = _atom(*titles)
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__ = MagicMock(return_value=None)
    return resp


_CITED = "Federated Learning for Mobile Keyboard Prediction"
_RELATED_WORK = "Federated Learning for Mobile Health Prediction"


class CrossrefExactOrBustTest(unittest.TestCase):
    def _search(self, *cand_titles, year=None):
        from crossref_client import CrossrefClient

        payload = {"message": {"items": [{"title": [t]} for t in cand_titles]}}
        with patch("urllib.request.urlopen", return_value=_json_resp(payload)):
            return CrossrefClient().title_search(_CITED, year=year)

    def test_non_exact_high_ratio_does_not_match(self):
        self.assertIsNone(self._search(_RELATED_WORK))

    def test_exact_title_matches(self):
        result = self._search(_CITED)
        self.assertIsNotNone(result)
        self.assertEqual(result["title"], [_CITED])

    def test_acronym_variant_matches(self):
        from crossref_client import CrossrefClient

        payload = {"message": {"items": [
            {"title": ["RAG: Retrieval Augmented Generation"]}
        ]}}
        with patch("urllib.request.urlopen", return_value=_json_resp(payload)):
            result = CrossrefClient().title_search(
                "R.A.G.: Retrieval Augmented Generation"
            )
        self.assertIsNotNone(result)

    def test_f3_ordering_reaches_exact_second_candidate(self):
        result = self._search(_RELATED_WORK, _CITED)
        self.assertIsNotNone(result)
        self.assertEqual(result["title"], [_CITED])

    def test_generic_exact_title_no_id_does_not_match(self):
        from crossref_client import CrossrefClient

        payload = {"message": {"items": [{"title": ["Editorial"]}]}}
        with patch("urllib.request.urlopen", return_value=_json_resp(payload)):
            result = CrossrefClient().title_search("Editorial")
        self.assertIsNone(result)


class OpenAlexExactOrBustTest(unittest.TestCase):
    def _search(self, *cand_titles, year=None):
        from openalex_client import OpenAlexClient

        payload = {"results": [{"title": t} for t in cand_titles]}
        with patch("urllib.request.urlopen", return_value=_json_resp(payload)):
            return OpenAlexClient().title_search(_CITED, year=year)

    def test_non_exact_high_ratio_does_not_match(self):
        self.assertIsNone(self._search(_RELATED_WORK))

    def test_exact_title_matches(self):
        result = self._search(_CITED)
        self.assertIsNotNone(result)
        self.assertEqual(result["title"], _CITED)

    def test_generic_exact_title_no_id_does_not_match(self):
        from openalex_client import OpenAlexClient

        payload = {"results": [{"title": "Editorial"}]}
        with patch("urllib.request.urlopen", return_value=_json_resp(payload)):
            self.assertIsNone(OpenAlexClient().title_search("Editorial"))


class ArxivExactOrBustTest(unittest.TestCase):
    def _search(self, *cand_titles, year=None):
        from arxiv_client import ArxivClient

        with patch("urllib.request.urlopen", return_value=_atom_resp(*cand_titles)):
            return ArxivClient().title_search(_CITED, year=year)

    def test_non_exact_high_ratio_does_not_match(self):
        self.assertIsNone(self._search(_RELATED_WORK))

    def test_exact_title_matches(self):
        result = self._search(_CITED)
        self.assertIsNotNone(result)
        self.assertEqual(result["title"], _CITED)

    def test_generic_exact_title_no_id_does_not_match(self):
        from arxiv_client import ArxivClient

        with patch("urllib.request.urlopen", return_value=_atom_resp("Editorial")):
            self.assertIsNone(ArxivClient().title_search("Editorial"))


class SemanticScholarExactOrBustTest(unittest.TestCase):
    def _search(self, *cand_titles, year=None):
        import semantic_scholar_client as ssc

        payload = {"data": [{"title": t, "paperId": f"p{i}"}
                            for i, t in enumerate(cand_titles)]}
        resp = _json_resp(payload)
        with patch("urllib.request.urlopen", return_value=resp):
            client = ssc.SemanticScholarClient(sleep=MagicMock())
            return client._lookup_by_title(_CITED, year)

    def test_non_exact_high_ratio_does_not_match(self):
        self.assertIs(self._search(_RELATED_WORK)["matched"], False)

    def test_exact_title_matches(self):
        self.assertIs(self._search(_CITED)["matched"], True)

    def test_f3_ordering_reaches_exact_second_candidate(self):
        result = self._search(_RELATED_WORK, _CITED)
        self.assertIs(result["matched"], True)

    def test_generic_exact_title_no_id_does_not_match(self):
        self.assertIs(self._search("Editorial")["matched"], False)


class ExactNormalizedTitleHelperTest(unittest.TestCase):

    def test_base_equal_punctuation_variant_matches(self):
        from _text_similarity import exact_normalized_title

        self.assertTrue(exact_normalized_title("D.H. Lawrence", "D. H. Lawrence"))
        self.assertTrue(exact_normalized_title("U.S. policy", "U. S. policy"))
        self.assertTrue(
            exact_normalized_title("U.S.A. policy", "U. S. A. policy")
        )

    def test_acronym_only_equal_variant_matches(self):
        from _text_similarity import exact_normalized_title

        self.assertTrue(exact_normalized_title("R.A.G.: x", "RAG: x"))

    def test_distinct_initialisms_do_not_match(self):
        from _text_similarity import exact_normalized_title

        self.assertFalse(
            exact_normalized_title("D.H. Lawrence", "D.K. Lawrence")
        )


class ResolverVerdictNarrowingTest(unittest.TestCase):

    def test_title_only_non_exact_reduces_to_unresolvable(self):
        import contamination_signals as cs
        from citation_verification_summary import reduce_lookup_verified

        client = MagicMock()
        client.title_search.return_value = None
        entry = {"citation_key": "x", "title": _CITED}
        unmatched, matched_by, queried_by = cs._resolve_doi_then_title(entry, client)
        self.assertIs(unmatched, True)
        self.assertIsNone(matched_by)
        self.assertEqual(queried_by, "title")

        verdict = reduce_lookup_verified({
            "crossref": {"status": "unmatched", "queried_by": "title"},
        })
        self.assertEqual(verdict, "unresolvable")


if __name__ == "__main__":
    unittest.main()
