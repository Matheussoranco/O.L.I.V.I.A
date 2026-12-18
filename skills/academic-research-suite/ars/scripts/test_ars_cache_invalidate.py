#!/usr/bin/env python3
from __future__ import annotations

import pytest


@pytest.fixture()
def seeded_cache(tmp_path, monkeypatch):
    from verification_cache import VerificationCache

    db = tmp_path / "verification.db"
    monkeypatch.setenv("ARS_VERIFICATION_CACHE_PATH", str(db))
    c = VerificationCache()
    c.put("smith2024", "crossref", "doi:10.5/x|title:T", {"matched": True})
    c.put("smith2024", "arxiv", "arxiv:1.2|title:T", {"matched": False})
    c.put("jones2024", "crossref", "doi:10.5/y|title:U", {"matched": True})
    return c, db


def test_invalidate_removes_named_citation(seeded_cache, monkeypatch):
    from ars_cache_invalidate import main
    from verification_cache import VerificationCache

    cache, db = seeded_cache
    rc = main(["smith2024"])
    assert rc == 0

    fresh = VerificationCache()
    assert fresh.get("smith2024", "crossref", "doi:10.5/x|title:T") is None
    assert fresh.get("smith2024", "arxiv", "arxiv:1.2|title:T") is None
    assert fresh.get("jones2024", "crossref", "doi:10.5/y|title:U") is not None


def test_invalidate_unknown_citation_is_noop_success(seeded_cache):
    from ars_cache_invalidate import main

    rc = main(["never-cached"])
    assert rc == 0


def test_missing_argument_is_usage_error(seeded_cache):
    from ars_cache_invalidate import main

    with pytest.raises(SystemExit):
        main([])
