
from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    task_kind TEXT NOT NULL,
    strategy TEXT NOT NULL,
    success INTEGER NOT NULL,
    duration_s REAL DEFAULT 0.0,
    meta_json TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_outcomes_lookup
ON outcomes (task_kind, strategy);
"""


class MetaLearner:

    def __init__(self, db_path: Path | None = None) -> None:
        from olivia.config import settings

        self.db_path = db_path or settings.data_dir() / "meta.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._session() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def record(
        self,
        task_kind: str,
        strategy: str,
        success: bool,
        duration_s: float = 0.0,
        meta: dict | None = None,
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO outcomes (ts, task_kind, strategy, success, duration_s, meta_json)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    task_kind,
                    strategy,
                    int(success),
                    float(duration_s),
                    json.dumps(meta or {}, default=str),
                ),
            )

    def observed_win_rate(self, task_kind: str, strategy: str) -> float | None:
        with self._session() as conn:
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(success), 0) FROM outcomes"
                " WHERE task_kind = ? AND strategy = ?",
                (task_kind, strategy),
            ).fetchone()
        n, wins = row
        if n == 0:
            return None
        return (wins + 1.0) / (n + 2.0)

    def win_rate(self, task_kind: str, strategy: str, default: float = 0.5) -> float:
        observed = self.observed_win_rate(task_kind, strategy)
        return default if observed is None else observed

    def rank_strategies(
        self,
        task_kind: str,
        candidates: list[str],
        default: float = 0.5,
    ) -> list[str]:
        scores = {strat: self.win_rate(task_kind, strat, default=default) for strat in candidates}
        return sorted(candidates, key=lambda s: scores[s], reverse=True)

    def stats(self) -> dict:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT task_kind, strategy, COUNT(*), COALESCE(SUM(success), 0)"
                " FROM outcomes GROUP BY task_kind, strategy"
            ).fetchall()
        by_task: dict[str, dict] = {}
        total = 0
        for task_kind, strategy, n, wins in rows:
            by_task.setdefault(task_kind, {})[strategy] = {
                "n": n,
                "wins": wins,
                "win_rate": round((wins + 1.0) / (n + 2.0), 3),
            }
            total += n
        return {"total": total, "by_task": by_task}


_singleton: MetaLearner | None = None


def get_meta_learner() -> MetaLearner:
    global _singleton
    if _singleton is None:
        _singleton = MetaLearner()
    return _singleton
