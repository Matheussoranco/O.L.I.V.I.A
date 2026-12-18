#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("ARS_VERIFICATION_CACHE_PATH", str(tmp_path / "cli-v.db"))
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))


def _no_network_clients():
    def default():
        m = MagicMock()
        m.doi_lookup_with_title_check.return_value = None
        m.title_search.return_value = None
        m.arxiv_id_lookup.return_value = None
        m.lookup.return_value = {"matched": False}
        return m
    return {n: default() for n in
            ("crossref", "openalex", "semantic_scholar", "arxiv")}


def _entry(**overrides):
    base = {
        "citation_key": "a", "title": "T",
        "authors": [{"family": "Doe", "given": "J"}], "year": 2020,
        "source_pointer": "kb://refs/a",
        "doi": "10.5555/x", "obtained_via": "folder-scan",
    }
    base.update(overrides)
    return base


def _write_passport(tmp_path, corpus):
    p = tmp_path / "passport.yaml"
    p.write_text(yaml.safe_dump({"literature_corpus": corpus}), encoding="utf-8")
    return p


def test_cli_fixture_is_schema_valid():
    import json
    from jsonschema import Draft202012Validator
    schema = json.loads((
        REPO_ROOT / "shared" / "contracts" / "passport"
        / "literature_corpus_entry.schema.json"
    ).read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(_entry()))
    assert errors == [], f"_entry fixture must be a valid corpus entry: {errors}"


def test_cli_refuses_without_prose_join(tmp_path, capsys):
    from verify_passport import run
    passport = _write_passport(tmp_path, [_entry()])
    rc = run([str(passport)], clients_factory=_no_network_clients)
    assert rc != 0
    err = capsys.readouterr().err
    assert "ref_slug" in err or "prose" in err


def test_cli_synthetic_ref_slug_uses_citation_key(tmp_path, capsys):
    from verify_passport import run
    passport = _write_passport(tmp_path, [_entry(citation_key="a")])
    rc = run([str(passport), "--synthetic-ref-slug", "citation_key"],
             clients_factory=_no_network_clients)
    assert rc == 0
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert len(out) == 1
    assert out[0]["citation_key"] == "a"
    assert out[0]["ref_slug"] == "a"
    assert out[0]["lookup_verified"] == "false"
    assert out[0]["anchor_present"] is False
    assert "synthetic" in captured.err.lower() or "diagnostic" in captured.err.lower()


def test_cli_missing_file_errors(tmp_path):
    from verify_passport import run
    rc = run([str(tmp_path / "nope.yaml")], clients_factory=_no_network_clients)
    assert rc != 0


def test_cli_requires_path_arg():
    from verify_passport import run
    with pytest.raises(SystemExit):
        run([], clients_factory=_no_network_clients)
