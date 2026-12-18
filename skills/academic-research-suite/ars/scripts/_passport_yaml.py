#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path
from typing import Any

from ruamel.yaml import YAML


_yaml = YAML()
_yaml.preserve_quotes = True
_yaml.indent(mapping=2, sequence=4, offset=2)


def load_passport(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return _yaml.load(f)


def dump_passport(path: Path, doc: Any) -> None:
    with path.open("w", encoding="utf-8") as f:
        _yaml.dump(doc, f)
