#!/usr/bin/env python3
from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch, MagicMock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import semantic_scholar_client as ssc  # noqa: E402
from contamination_signals import SemanticScholarUnavailable  # noqa: E402


def _mock_response(payload: dict) -> MagicMock:
    body = json.dumps(payload).encode("utf-8")
    resp = MagicMock()
    resp.read.return_value = body
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__ = MagicMock(return_value=False)
    return resp


def _mock_urlopen_returning(payload: dict) -> MagicMock:
    return MagicMock(return_value=_mock_response(payload))


class DoiLookupTest(unittest.TestCase):
    def test_doi_match_with_matching_title(self) -> None:
        client = ssc.SemanticScholarClient()
        payload = {"paperId": "abc123", "title": "AI in education"}
        with patch(
            "urllib.request.urlopen", _mock_urlopen_returning(payload)
        ):
            result = client.lookup(
                {"title": "AI in education", "doi": "10.1234/xyz", "year": 2024}
            )
        self.assertEqual(result, {"matched": True, "paperId": "abc123"})

    def test_doi_lookup_quotes_doi_path_segment(self) -> None:
        client = ssc.SemanticScholarClient()
        captured_urls = []

        def mock_urlopen(req, *args, **kwargs):
            captured_urls.append(req.full_url)
            return _mock_response({
                "paperId": "abc123",
                "title": "AI in education",
            })

        with patch("urllib.request.urlopen", mock_urlopen):
            result = client.lookup({
                "title": "AI in education",
                "doi": "10.1000/foo?bar=baz",
                "year": 2024,
            })

        self.assertEqual(result, {"matched": True, "paperId": "abc123"})
        self.assertEqual(captured_urls, [
            "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1000%2Ffoo%3Fbar%3Dbaz?fields=title,authors,year,externalIds,venue,publicationDate"
        ])

    def test_rejects_non_s2_api_url_before_urlopen(self) -> None:
        client = ssc.SemanticScholarClient()
        urlopen = MagicMock()
        with patch.object(ssc, "_API_BASE", "http://evil.example"):
            with patch("urllib.request.urlopen", urlopen):
                with self.assertRaises(SemanticScholarUnavailable):
                    client.lookup({"title": "T", "doi": "10.1/y"})

        self.assertEqual(urlopen.call_count, 0)

    def test_rejects_wrong_s2_host_before_urlopen(self) -> None:
        client = ssc.SemanticScholarClient()
        urlopen = MagicMock()
        with patch.object(ssc, "_API_BASE", "https://evil.example"):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "T", "doi": "10.1/y"})

        self.assertEqual(urlopen.call_count, 0)

    def test_doi_404_falls_back_to_title_search(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        title_payload = {
            "data": [
                {"paperId": "title-hit", "title": "AI in education", "year": 2024}
            ]
        }
        title_body = json.dumps(title_payload).encode("utf-8")
        title_resp = MagicMock()
        title_resp.read.return_value = title_body
        title_resp.__enter__ = MagicMock(return_value=title_resp)
        title_resp.__exit__ = MagicMock(return_value=False)
        urlopen = MagicMock(side_effect=[
            urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b"")),
            title_resp,
        ])
        with patch("urllib.request.urlopen", urlopen):
            result = client.lookup(
                {"title": "AI in education", "doi": "10.9999/bogus", "year": 2024}
            )
        self.assertEqual(result, {"matched": True, "paperId": "title-hit"})

    def test_doi_title_mismatch_falls_back_to_title_search(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        doi_payload = {"paperId": "wrong-paper", "title": "Totally unrelated"}
        title_payload = {
            "data": [
                {"paperId": "title-hit", "title": "AI in education", "year": 2024}
            ]
        }
        doi_body = json.dumps(doi_payload).encode("utf-8")
        title_body = json.dumps(title_payload).encode("utf-8")
        doi_resp = MagicMock()
        doi_resp.read.return_value = doi_body
        doi_resp.__enter__ = MagicMock(return_value=doi_resp)
        doi_resp.__exit__ = MagicMock(return_value=False)
        title_resp = MagicMock()
        title_resp.read.return_value = title_body
        title_resp.__enter__ = MagicMock(return_value=title_resp)
        title_resp.__exit__ = MagicMock(return_value=False)
        urlopen = MagicMock(side_effect=[doi_resp, title_resp])
        with patch("urllib.request.urlopen", urlopen):
            result = client.lookup(
                {"title": "AI in education", "doi": "10.1234/xyz", "year": 2024}
            )
        self.assertEqual(result, {"matched": True, "paperId": "title-hit"})

    def test_doi_404_and_title_404_returns_no_match(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(side_effect=[
            urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b"")),
            urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b"")),
        ])
        with patch("urllib.request.urlopen", urlopen):
            result = client.lookup(
                {"title": "Truly nonexistent", "doi": "10.0000/bogus", "year": 2024}
            )
        self.assertEqual(result, {"matched": False, "paperId": None})


class TitleSearchTest(unittest.TestCase):
    def test_title_search_above_threshold_matches(self) -> None:
        client = ssc.SemanticScholarClient()
        payload = {
            "data": [
                {"paperId": "abc123", "title": "AI in education", "year": 2024}
            ]
        }
        with patch(
            "urllib.request.urlopen", _mock_urlopen_returning(payload)
        ):
            result = client.lookup({"title": "AI in education", "year": 2024})
        self.assertEqual(result, {"matched": True, "paperId": "abc123"})

    def test_title_search_below_threshold_no_match(self) -> None:
        client = ssc.SemanticScholarClient()
        payload = {
            "data": [
                {"paperId": "xyz", "title": "Totally different", "year": 2024}
            ]
        }
        with patch(
            "urllib.request.urlopen", _mock_urlopen_returning(payload)
        ):
            result = client.lookup({"title": "AI in education", "year": 2024})
        self.assertEqual(result, {"matched": False, "paperId": None})

    def test_empty_results_no_match(self) -> None:
        client = ssc.SemanticScholarClient()
        with patch(
            "urllib.request.urlopen", _mock_urlopen_returning({"data": []})
        ):
            result = client.lookup({"title": "Unknown paper"})
        self.assertEqual(result, {"matched": False, "paperId": None})


class FailureHandlingTest(unittest.TestCase):
    def _raise_http(self, code: int):
        return urllib.error.HTTPError("u", code, "msg", {}, io.BytesIO(b""))

    def test_429_backoff_then_recover(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        payload = {"paperId": "abc", "title": "AI in education"}
        body = json.dumps(payload).encode("utf-8")
        resp = MagicMock()
        resp.read.return_value = body
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)

        urlopen = MagicMock(side_effect=[
            self._raise_http(429),
            self._raise_http(429),
            resp,
        ])
        with patch("urllib.request.urlopen", urlopen):
            result = client.lookup(
                {"title": "AI in education", "doi": "10.1234/xyz"}
            )
        self.assertEqual(result, {"matched": True, "paperId": "abc"})

    def test_429_after_max_retries_raises_unavailable(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(side_effect=[self._raise_http(429)] * 4)
        with patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "X", "doi": "10.1/y"})

    def test_5xx_raises_unavailable(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(side_effect=self._raise_http(503))
        with patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "X", "doi": "10.1/y"})

    def test_404_means_no_match_not_unavailable(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(side_effect=self._raise_http(404))
        with patch("urllib.request.urlopen", urlopen):
            result = client.lookup({"title": "X", "doi": "10.1/y"})
        self.assertEqual(result, {"matched": False, "paperId": None})

    def test_network_error_raises_unavailable(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(side_effect=urllib.error.URLError("connection refused"))
        with patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "X", "doi": "10.1/y"})


class TitleNormalizationTest(unittest.TestCase):

    def test_acronym_punctuation_clears_threshold(self) -> None:
        self.assertGreaterEqual(ssc._similarity("R.A.G.", "RAG"), 0.70)

    def test_punctuation_stripped_before_similarity(self) -> None:
        self.assertGreater(
            ssc._similarity(
                "Attention Is All You Need: A Transformers Story",
                "attention is all you need a transformers story",
            ),
            0.95,
        )

    def test_title_normalize_collapses_whitespace(self) -> None:
        self.assertEqual(ssc._normalize_title("Foo,  Bar... Baz!"), "foo bar baz")


class ResponseReadTimeoutTest(unittest.TestCase):

    def test_response_read_oserror_raises_unavailable(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        resp = MagicMock()
        resp.read.side_effect = OSError("socket read timeout")
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)
        with patch("urllib.request.urlopen", MagicMock(return_value=resp)):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "X", "doi": "10.1/y"})

    def test_response_read_timeout_error_raises_unavailable(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        resp = MagicMock()
        resp.read.side_effect = TimeoutError("body read timed out")
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)
        with patch("urllib.request.urlopen", MagicMock(return_value=resp)):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "X", "doi": "10.1/y"})


class RateLimitThrottleTest(unittest.TestCase):

    def _good_resp(self, payload: dict) -> MagicMock:
        return _mock_response(payload)

    def test_first_request_does_not_sleep(self) -> None:
        sleep = MagicMock()
        clock = MagicMock(return_value=1000.0)
        client = ssc.SemanticScholarClient(
            sleep=sleep, clock=clock, min_interval_seconds=1.0
        )
        with patch(
            "urllib.request.urlopen",
            MagicMock(return_value=self._good_resp({"paperId": "x", "title": "T"})),
        ):
            client.lookup({"title": "T", "doi": "10.1/y"})
        self.assertEqual(sleep.call_count, 0)

    def test_back_to_back_calls_throttle_to_one_req_per_second(self) -> None:
        sleep = MagicMock()
        clock = MagicMock(side_effect=[1000.0, 1000.3, 1000.3])
        client = ssc.SemanticScholarClient(
            sleep=sleep, clock=clock, min_interval_seconds=1.0
        )
        resp_factory = lambda: self._good_resp({"paperId": "x", "title": "T"})
        with patch(
            "urllib.request.urlopen",
            MagicMock(side_effect=[resp_factory(), resp_factory()]),
        ):
            client.lookup({"title": "T", "doi": "10.1/y"})
            client.lookup({"title": "T", "doi": "10.1/z"})
        self.assertEqual(sleep.call_count, 1)
        slept = sleep.call_args[0][0]
        self.assertAlmostEqual(slept, 0.7, places=2)

    def test_back_to_back_calls_past_interval_do_not_sleep(self) -> None:
        sleep = MagicMock()
        clock = MagicMock(side_effect=[1000.0, 1002.5, 1002.5])
        client = ssc.SemanticScholarClient(
            sleep=sleep, clock=clock, min_interval_seconds=1.0
        )
        resp_factory = lambda: self._good_resp({"paperId": "x", "title": "T"})
        with patch(
            "urllib.request.urlopen",
            MagicMock(side_effect=[resp_factory(), resp_factory()]),
        ):
            client.lookup({"title": "T", "doi": "10.1/y"})
            client.lookup({"title": "T", "doi": "10.1/z"})
        self.assertEqual(sleep.call_count, 0)

    def test_api_key_lowers_interval_to_authenticated_tier(self) -> None:
        sleep = MagicMock()
        clock = MagicMock(side_effect=[1000.0, 1000.03, 1000.03])
        client = ssc.SemanticScholarClient(
            api_key="test-key", sleep=sleep, clock=clock
        )
        resp_factory = lambda: self._good_resp({"paperId": "x", "title": "T"})
        with patch(
            "urllib.request.urlopen",
            MagicMock(side_effect=[resp_factory(), resp_factory()]),
        ):
            client.lookup({"title": "T", "doi": "10.1/y"})
            client.lookup({"title": "T", "doi": "10.1/z"})
        self.assertEqual(sleep.call_count, 1)
        slept = sleep.call_args[0][0]
        self.assertAlmostEqual(slept, 0.07, places=2)

    def test_429_retry_refreshes_throttle_anchor(self) -> None:
        sleep = MagicMock()
        clock = MagicMock(side_effect=[1000.0, 1002.0, 1002.0, 1003.0])
        client = ssc.SemanticScholarClient(
            sleep=sleep, clock=clock, min_interval_seconds=1.0
        )
        good = _mock_response({"paperId": "x", "title": "T"})

        def urlopen_side(*args, **kwargs):
            urlopen_side.count += 1
            if urlopen_side.count == 1:
                raise urllib.error.HTTPError(
                    "u", 429, "Too Many", {}, io.BytesIO(b"")
                )
            return good
        urlopen_side.count = 0

        with patch("urllib.request.urlopen", urlopen_side):
            client.lookup({"title": "T", "doi": "10.1/y"})
            client.lookup({"title": "T", "doi": "10.1/z"})
        self.assertEqual(sleep.call_count, 2)
        self.assertAlmostEqual(sleep.call_args_list[0][0][0], 2.0, places=2)
        self.assertAlmostEqual(sleep.call_args_list[1][0][0], 1.0, places=2)

    def test_explicit_min_interval_override(self) -> None:
        sleep = MagicMock()
        clock = MagicMock(side_effect=[1000.0, 1000.0, 1000.0])
        client = ssc.SemanticScholarClient(
            sleep=sleep, clock=clock, min_interval_seconds=0.0
        )
        resp_factory = lambda: self._good_resp({"paperId": "x", "title": "T"})
        with patch(
            "urllib.request.urlopen",
            MagicMock(side_effect=[resp_factory(), resp_factory()]),
        ):
            client.lookup({"title": "T", "doi": "10.1/y"})
            client.lookup({"title": "T", "doi": "10.1/z"})
        self.assertEqual(sleep.call_count, 0)


class OutageLatchTest(unittest.TestCase):

    def test_url_error_latches_client_unavailable(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(
            side_effect=urllib.error.URLError("connection refused")
        )
        with patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "T", "doi": "10.1/y"})
            self.assertEqual(urlopen.call_count, 1)
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "Other", "doi": "10.1/z"})
            self.assertEqual(urlopen.call_count, 1, "latched call must skip network")

    def test_reset_outage_latch_restores_normal_behavior(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(side_effect=urllib.error.URLError("down"))
        with patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "T", "doi": "10.1/y"})

        client.reset_outage_latch()

        urlopen_good = MagicMock(
            return_value=_mock_response({"paperId": "x", "title": "T"})
        )
        with patch("urllib.request.urlopen", urlopen_good):
            result = client.lookup({"title": "T", "doi": "10.1/y"})
        self.assertEqual(result, {"matched": True, "paperId": "x"})
        self.assertEqual(urlopen_good.call_count, 1)

    def test_response_read_oserror_also_latches(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        resp = MagicMock()
        resp.read.side_effect = OSError("socket read timeout")
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)
        urlopen = MagicMock(return_value=resp)
        with patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "T", "doi": "10.1/y"})
            self.assertEqual(urlopen.call_count, 1)
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "Other", "doi": "10.1/z"})
            self.assertEqual(urlopen.call_count, 1, "latched after read-timeout")

    def test_http_error_does_not_latch(self) -> None:
        client = ssc.SemanticScholarClient(sleep=MagicMock())
        urlopen = MagicMock(side_effect=[
            urllib.error.HTTPError("u", 503, "Service Unavailable", {}, io.BytesIO(b"")),
        ])
        with patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(SemanticScholarUnavailable):
                client.lookup({"title": "T", "doi": "10.1/y"})
        self.assertFalse(client._latched_unavailable)


class CLIWiringTest(unittest.TestCase):

    def test_build_default_ss_client_returns_real_client(self) -> None:
        import migrate_literature_corpus_to_v3_7_3 as mig
        client = mig._build_default_ss_client()
        self.assertIsInstance(client, ssc.SemanticScholarClient)


if __name__ == "__main__":
    unittest.main()
