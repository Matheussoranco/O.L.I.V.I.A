#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_TTL_DAYS = 90

_STALE_ADVISORY_ENV = "ARS_CACHE_STALE_ADVISORY_DAYS"
_STALE_ADVISORY_DEFAULT_DAYS = 30


def stale_advisory_days() -> int:
    raw = os.environ.get(_STALE_ADVISORY_ENV)
    if raw is None:
        return _STALE_ADVISORY_DEFAULT_DAYS
    try:
        value = int(raw)
    except ValueError:
        return _STALE_ADVISORY_DEFAULT_DAYS
    if value < 0:
        return _STALE_ADVISORY_DEFAULT_DAYS
    return value

_DEFAULT_PATH = Path.home() / ".cache" / "ars" / "verification.db"
_ENV_PATH = "ARS_VERIFICATION_CACHE_PATH"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS verification_cache (
    citation_key           TEXT NOT NULL,
    resolver_name          TEXT NOT NULL,
    query_form             TEXT NOT NULL,
    response_json          TEXT NOT NULL,
    verification_timestamp TEXT NOT NULL,
    PRIMARY KEY (citation_key, resolver_name, query_form)
)
"""


def _parse_ts(verification_timestamp: str) -> datetime | None:
    try:
        stored = datetime.fromisoformat(verification_timestamp)
    except (ValueError, TypeError):
        return None
    if stored.tzinfo is None:
        stored = stored.replace(tzinfo=timezone.utc)
    return stored


def _resolve_path(path: str | None) -> Path:
    if path is not None:
        return Path(path)
    env = os.environ.get(_ENV_PATH)
    if env:
        return Path(env)
    return _DEFAULT_PATH


class VerificationCache:

    def __init__(self, path: str | None = None) -> None:
        self.path = str(_resolve_path(path))
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def get(
        self, citation_key: str, resolver_name: str, query_form: str,
    ) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT response_json, verification_timestamp "
                "FROM verification_cache "
                "WHERE citation_key = ? AND resolver_name = ? AND query_form = ?",
                (citation_key, resolver_name, query_form),
            ).fetchone()
        if row is None:
            return None
        response_json, ts = row
        if self._is_expired(ts):
            return None
        try:
            value = json.loads(response_json)
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(value, dict):
            return None
        return value

    def put(
        self,
        citation_key: str,
        resolver_name: str,
        query_form: str,
        response: dict[str, Any],
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO verification_cache "
                "(citation_key, resolver_name, query_form, response_json, "
                " verification_timestamp) VALUES (?, ?, ?, ?, ?)",
                (
                    citation_key,
                    resolver_name,
                    query_form,
                    json.dumps(response),
                    now,
                ),
            )

    def invalidate(self, citation_key: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "DELETE FROM verification_cache WHERE citation_key = ?",
                (citation_key,),
            )

    def entry_age_days(self, citation_key: str) -> float | None:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT verification_timestamp FROM verification_cache "
                "WHERE citation_key = ?",
                (citation_key,),
            ).fetchall()
        ages = []
        now = datetime.now(timezone.utc)
        for (ts,) in rows:
            if self._is_expired(ts):
                continue
            stored = _parse_ts(ts)
            if stored is None:
                continue
            ages.append(max(0.0, (now - stored).total_seconds() / 86400.0))
        return max(ages) if ages else None

    def row_age_days(
        self, citation_key: str, resolver_name: str, query_form: str,
    ) -> float | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT verification_timestamp FROM verification_cache "
                "WHERE citation_key = ? AND resolver_name = ? AND query_form = ?",
                (citation_key, resolver_name, query_form),
            ).fetchone()
        if row is None or self._is_expired(row[0]):
            return None
        stored = _parse_ts(row[0])
        if stored is None:
            return None
        return max(
            0.0, (datetime.now(timezone.utc) - stored).total_seconds() / 86400.0
        )

    def stale_report(
        self, citation_keys: list[str],
    ) -> dict[str, dict[str, Any]]:
        threshold = stale_advisory_days()
        report: dict[str, dict[str, Any]] = {}
        for key in citation_keys:
            age = self.entry_age_days(key)
            if age is None:
                continue
            rounded = round(age, 1)
            report[key] = {
                "cache_age_days": rounded,
                "cache_stale_advisory": bool(threshold and rounded > threshold),
            }
        return report

    @staticmethod
    def _is_expired(verification_timestamp: str) -> bool:
        stored = _parse_ts(verification_timestamp)
        if stored is None:
            return True
        return datetime.now(timezone.utc) - stored > timedelta(days=_TTL_DAYS)
