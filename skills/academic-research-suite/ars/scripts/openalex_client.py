#!/usr/bin/env python3
from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping

try:
    from _text_similarity import (
        _BACKOFF_SECONDS,
        _MAX_RETRIES,
        _TITLE_SIMILARITY_THRESHOLD,
        _similarity,
        exact_normalized_title,
        generic_title,
    )
except ImportError:
    from scripts._text_similarity import (
        _BACKOFF_SECONDS,
        _MAX_RETRIES,
        _TITLE_SIMILARITY_THRESHOLD,
        _similarity,
        exact_normalized_title,
        generic_title,
    )


_API_BASE = "https://api.openalex.org"
_API_HOST = "api.openalex.org"
_API_KEY_ENV = "OPENALEX_API_KEY"
_POLITE_EMAIL_ENV = "OPENALEX_POLITE_EMAIL"
_FIELDS = "id,title,authorships,publication_year,doi,primary_location,is_retracted"

_AUTHENTICATED_MIN_INTERVAL = 0.1
_ANONYMOUS_MIN_INTERVAL = 1.0


def _require_api_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != _API_HOST:
        redacted = urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, "", "")
        )
        raise OpenAlexUnavailable(f"Refusing non-OpenAlex URL: {redacted}")


def _daily_budget_exhausted(headers: Any) -> bool:
    if headers is None:
        return False
    value = headers.get("X-RateLimit-Remaining")
    if value is None:
        return False
    try:
        return int(value) == 0
    except (ValueError, TypeError):
        return False


class OpenAlexUnavailable(Exception):
    pass


class OpenAlexClient:

    def __init__(
        self, polite_email: str | None = None, api_key: str | None = None,
    ):
        self._api_key = api_key or os.environ.get(_API_KEY_ENV)
        self._polite_email = polite_email or os.environ.get(_POLITE_EMAIL_ENV)
        self._min_interval = (
            _AUTHENTICATED_MIN_INTERVAL
            if (self._api_key or self._polite_email)
            else _ANONYMOUS_MIN_INTERVAL
        )
        self._last_request_at: float | None = None

    def _throttle(self) -> None:
        if self._last_request_at is None:
            return
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)

    def _get(self, path: str, query: Mapping[str, str]) -> dict[str, Any]:
        params = dict(query)
        if self._api_key:
            params["api_key"] = self._api_key
        if self._polite_email:
            params["mailto"] = self._polite_email
        url = f"{_API_BASE}{path}?{urllib.parse.urlencode(params)}"
        _require_api_url(url)
        req = urllib.request.Request(url, headers={"User-Agent": "ARS-v3.9.0"})

        self._throttle()
        self._last_request_at = time.monotonic()

        for attempt in range(_MAX_RETRIES + 1):
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:  # nosec B310
                    try:
                        body = resp.read()
                        return json.loads(body.decode("utf-8"))
                    except (
                        OSError,
                        http.client.HTTPException,
                        UnicodeDecodeError,
                        json.JSONDecodeError,
                    ) as e:
                        raise OpenAlexUnavailable(
                            f"OpenAlex response read/parse failed: {e}"
                        ) from e
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return {}
                if e.code == 429:
                    if _daily_budget_exhausted(e.headers):
                        raise OpenAlexUnavailable(
                            "OpenAlex daily budget exhausted "
                            "(X-RateLimit-Remaining: 0, refills midnight UTC)"
                        ) from e
                    if attempt < _MAX_RETRIES:
                        time.sleep(_BACKOFF_SECONDS * (2 ** attempt))
                        self._last_request_at = time.monotonic()
                        continue
                raise OpenAlexUnavailable(f"OpenAlex HTTP {e.code}: {e.reason}") from e
            except (urllib.error.URLError, TimeoutError) as e:
                raise OpenAlexUnavailable(f"OpenAlex network error: {e}") from e

        raise OpenAlexUnavailable("OpenAlex rate limit exhausted after retries")

    def doi_lookup_with_title_check(
        self, doi: str, expected_title: str,
    ) -> dict[str, Any] | None:
        quoted_doi = urllib.parse.quote(doi, safe="")
        data = self._get(f"/works/doi:{quoted_doi}", {"select": _FIELDS})
        title = data.get("title") or ""
        if _similarity(title, expected_title) >= _TITLE_SIMILARITY_THRESHOLD:
            return data
        return None

    def title_search(self, title: str, year: int | None = None) -> dict[str, Any] | None:
        if generic_title(title):
            return None
        data = self._get("/works", {
            "search": title,
            "per-page": "5",
            "select": _FIELDS,
        })
        candidates = data.get("results", [])
        scored = []
        for cand in candidates:
            cand_title = cand.get("title") or ""
            sim = _similarity(cand_title, title)
            if sim < _TITLE_SIMILARITY_THRESHOLD:
                continue
            if not exact_normalized_title(title, cand_title):
                continue
            year_match = year is not None and cand.get("publication_year") == year
            score = sim + (0.05 if year_match else 0.0)
            scored.append((cand, score))
        if not scored:
            return None
        scored.sort(key=lambda cand_score: (-cand_score[1],))
        return scored[0][0]
