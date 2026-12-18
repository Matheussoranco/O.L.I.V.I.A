#!/usr/bin/env python3
from __future__ import annotations

import http.client
import urllib.error
from unittest.mock import MagicMock, patch

import pytest


def _atom(entries: list[str]) -> bytes:
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        + "\n".join(entries)
        + "\n</feed>"
    )
    return body.encode("utf-8")


def _entry(title: str, arxiv_url: str = "http://arxiv.org/abs/1706.03762v5",
           published: str = "2017-06-12T00:00:00Z") -> str:
    return (
        "<entry>"
        f"<id>{arxiv_url}</id>"
        f"<title>{title}</title>"
        f"<published>{published}</published>"
        "</entry>"
    )


def _mock_resp(body: bytes) -> MagicMock:
    mock_response = MagicMock()
    mock_response.read.return_value = body
    mock_response.__enter__ = MagicMock(return_value=mock_response)
    mock_response.__exit__ = MagicMock(return_value=None)
    return mock_response


def test_title_search_match_at_threshold():
    from arxiv_client import ArxivClient

    body = _atom([_entry("Attention Is All You Need")])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.title_search("Attention Is All You Need")

    assert result is not None
    assert result["title"] == "Attention Is All You Need"


def test_title_search_no_match_below_threshold():
    from arxiv_client import ArxivClient

    body = _atom([_entry("Completely Unrelated Paper Title")])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.title_search("Attention Is All You Need")

    assert result is None


def test_title_search_empty_feed_returns_none():
    from arxiv_client import ArxivClient

    body = _atom([])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.title_search("Attention Is All You Need")

    assert result is None


def test_arxiv_id_lookup_with_title_cross_check():
    from arxiv_client import ArxivClient

    body = _atom([_entry("Some Other Paper")])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.arxiv_id_lookup(
            arxiv_id="1706.03762",
            expected_title="Attention Is All You Need",
        )

    assert result is None


def test_arxiv_id_lookup_with_matching_title():
    from arxiv_client import ArxivClient

    body = _atom([_entry("Attention Is All You Need")])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.arxiv_id_lookup(
            arxiv_id="1706.03762",
            expected_title="Attention Is All You Need",
        )

    assert result is not None
    assert result["title"] == "Attention Is All You Need"


def test_arxiv_id_lookup_empty_feed_is_miss():
    from arxiv_client import ArxivClient

    body = _atom([])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.arxiv_id_lookup(
            arxiv_id="9999.99999",
            expected_title="Anything",
        )

    assert result is None


def test_arxiv_id_with_version_suffix_resolves():
    from arxiv_client import ArxivClient

    body = _atom([_entry("Attention Is All You Need")])
    captured = {}

    def mock_urlopen(req, *a, **k):
        captured["url"] = req.full_url
        return _mock_resp(body)

    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        client = ArxivClient()
        result = client.arxiv_id_lookup(
            arxiv_id="1706.03762v5",
            expected_title="Attention Is All You Need",
        )

    assert result is not None
    assert "1706.03762v5" in captured["url"]


def test_arxiv_id_as_full_url_falls_through_to_title():
    from arxiv_client import ArxivClient

    id_feed = _atom([])
    title_feed = _atom([_entry("Attention Is All You Need")])
    responses = [_mock_resp(id_feed), _mock_resp(title_feed)]

    def mock_urlopen(*a, **k):
        return responses.pop(0)

    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        client = ArxivClient()
        id_hit = client.arxiv_id_lookup(
            arxiv_id="https://arxiv.org/abs/1706.03762",
            expected_title="Attention Is All You Need",
        )
        assert id_hit is None
        title_hit = client.title_search("Attention Is All You Need")
        assert title_hit is not None


def test_title_search_empty_title_is_miss_not_crash():
    from arxiv_client import ArxivClient

    body = _atom([])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.title_search("")

    assert result is None


def test_title_search_prefers_matching_year():
    from arxiv_client import ArxivClient

    body = _atom([
        _entry("Attention Is All You Need", published="1999-01-01T00:00:00Z"),
        _entry("Attention Is All You Need", published="2017-06-12T00:00:00Z"),
    ])
    with patch("urllib.request.urlopen", return_value=_mock_resp(body)):
        client = ArxivClient()
        result = client.title_search("Attention Is All You Need", year=2017)

    assert result is not None
    assert result["year"] == 2017


def test_429_backs_off_at_tou_pacing_floor(monkeypatch):
    from arxiv_client import ArxivClient, ArxivUnavailable

    call_count = [0]

    def mock_urlopen(*args, **kwargs):
        call_count[0] += 1
        raise urllib.error.HTTPError(
            url="http://export.arxiv.org/api/query",
            code=429, msg="Too Many Requests", hdrs={}, fp=None,
        )

    sleeps = []
    monkeypatch.setattr("arxiv_client.time.sleep", lambda s: sleeps.append(s))

    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        client = ArxivClient()
        with pytest.raises(ArxivUnavailable):
            client.title_search("anything")

    assert call_count[0] == 4
    assert sleeps == [3.0, 3.0, 3.0]


def test_5xx_skips_immediately():
    from arxiv_client import ArxivClient, ArxivUnavailable

    call_count = [0]

    def mock_urlopen(*args, **kwargs):
        call_count[0] += 1
        raise urllib.error.HTTPError(
            url="http://export.arxiv.org/api/query", code=503, msg="SU",
            hdrs={}, fp=None,
        )

    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        client = ArxivClient()
        with pytest.raises(ArxivUnavailable):
            client.title_search("anything")

    assert call_count[0] == 1


def test_network_error_raises_unavailable():
    from arxiv_client import ArxivClient, ArxivUnavailable

    def mock_urlopen(*args, **kwargs):
        raise urllib.error.URLError("connection refused")

    with patch("urllib.request.urlopen", side_effect=mock_urlopen):
        client = ArxivClient()
        with pytest.raises(ArxivUnavailable):
            client.title_search("anything")


def test_malformed_xml_body_raises_unavailable():
    from arxiv_client import ArxivClient, ArxivUnavailable

    with patch("urllib.request.urlopen", return_value=_mock_resp(
            b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>trunc')):
        client = ArxivClient()
        with pytest.raises(ArxivUnavailable):
            client.title_search("any title")


def test_non_atom_200_body_raises_unavailable():
    from arxiv_client import ArxivClient, ArxivUnavailable

    html_error_page = b"<html><body><h1>503 Service Unavailable</h1></body></html>"
    with patch("urllib.request.urlopen", return_value=_mock_resp(html_error_page)):
        client = ArxivClient()
        with pytest.raises(ArxivUnavailable):
            client.title_search("any title")


def test_genuine_empty_atom_feed_is_miss_not_unavailable():
    from arxiv_client import ArxivClient

    empty_feed = b'<feed xmlns="http://www.w3.org/2005/Atom"><title>arXiv Query</title></feed>'
    with patch("urllib.request.urlopen", return_value=_mock_resp(empty_feed)):
        client = ArxivClient()
        assert client.title_search("nonexistent paper") is None


def test_oserror_during_read_raises_unavailable():
    from arxiv_client import ArxivClient, ArxivUnavailable

    mock_response = MagicMock()
    mock_response.read.side_effect = OSError("socket dropped mid-read")
    mock_response.__enter__ = MagicMock(return_value=mock_response)
    mock_response.__exit__ = MagicMock(return_value=None)

    with patch("urllib.request.urlopen", return_value=mock_response):
        client = ArxivClient()
        with pytest.raises(ArxivUnavailable):
            client.title_search("any title")


def test_truncated_read_raises_unavailable():
    from arxiv_client import ArxivClient, ArxivUnavailable

    mock_response = MagicMock()
    mock_response.read.side_effect = http.client.IncompleteRead(
        partial=b"<feed>", expected=200
    )
    mock_response.__enter__ = MagicMock(return_value=mock_response)
    mock_response.__exit__ = MagicMock(return_value=None)

    with patch("urllib.request.urlopen", return_value=mock_response):
        client = ArxivClient()
        with pytest.raises(ArxivUnavailable):
            client.title_search("any title")


def test_throttle_uses_monotonic_clock(monkeypatch):
    from arxiv_client import ArxivClient

    monotonic_calls = []
    time_calls = []

    monkeypatch.setattr("arxiv_client.time.monotonic",
                        lambda: (monotonic_calls.append(1), 100.0)[1])
    monkeypatch.setattr("arxiv_client.time.time",
                        lambda: (time_calls.append(1), 100.0)[1])

    client = ArxivClient()
    client._throttle()
    client._last_request_at = 90.0
    client._throttle()

    assert len(monotonic_calls) >= 1, "throttle must read time.monotonic"
    assert len(time_calls) == 0, "throttle must NOT read time.time (NTP-unsafe)"
