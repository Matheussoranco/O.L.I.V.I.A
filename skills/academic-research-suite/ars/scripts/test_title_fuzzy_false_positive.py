#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from unittest.mock import MagicMock, patch


def _mock_response(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__ = MagicMock(return_value=None)
    return resp


def test_superstring_title_is_rejected_as_distinct_work():
    from crossref_client import CrossrefClient

    cited_title = "Deep Residual Learning for Image Recognition"
    surfaced_distinct_work = {
        "title": ["Deep Residual Learning for Image Recognition on Embedded Devices"],
        "DOI": "10.0000/not-the-cited-work",
    }
    payload = {"message": {"items": [surfaced_distinct_work]}}

    with patch("urllib.request.urlopen", return_value=_mock_response(payload)):
        client = CrossrefClient()
        result = client.title_search(cited_title)

    assert result is None, (
        "title_search accepted a distinct work (superstring title) as a match — "
        "false positive. The cited work is unindexed; the resolver surfaced a "
        "different paper."
    )


def test_negated_title_is_rejected_as_distinct_work():
    from crossref_client import CrossrefClient

    cited_title = "Attention Is All You Need"
    surfaced_distinct_work = {
        "title": ["Attention Is Not All You Need"],
        "DOI": "10.0000/different-negated-work",
    }
    payload = {"message": {"items": [surfaced_distinct_work]}}

    with patch("urllib.request.urlopen", return_value=_mock_response(payload)):
        client = CrossrefClient()
        result = client.title_search(cited_title)

    assert result is None, (
        "title_search accepted a semantically negated title as a match — "
        "false positive on a distinct work."
    )


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
