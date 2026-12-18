#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from check_agents_mirror_sync import MIRRORS  # noqa: E402
from check_stage_capability_matrix import (  # noqa: E402
    _MEASURED_LICENSED_STEMS,
    _NEVER_LICENSED_STEMS,
    _PERCENT_RE,
)
from check_version_consistency import AGENT_CLAIM_RE  # noqa: E402

REPO_ROOT = _SCRIPTS_DIR.parent

_WHOLE_WORD_STEMS = frozenset({"proven"})

_SURFACE_ONLY_PHRASES = (
    ("production-grade", r"\bproduction[- ]grade\b"),
    ("agent ensemble", r"\bagent ensembles?\b"),
)

FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (
        stem,
        re.compile(
            r"\b" + re.escape(stem)
            + (r"\b" if stem in _WHOLE_WORD_STEMS else ""),
            re.IGNORECASE,
        ),
    )
    for stem in _NEVER_LICENSED_STEMS + _MEASURED_LICENSED_STEMS
) + tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in _SURFACE_ONLY_PHRASES
)

_PLUGIN_EXPOSED_RE = re.compile(r"(\d+)\s+plugin-exposed", re.IGNORECASE)


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r}")


def _load_manifest(path: Path, errors: list[str]) -> dict | None:
    if not path.is_file():
        errors.append(f"D1: {path} is missing — the claim surface cannot "
                      f"silently leave this lint's coverage")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"),
                          parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        errors.append(f"D1: {path} failed to parse as JSON ({exc})")
        return None
    if not isinstance(data, dict):
        errors.append(f"D1: {path} top level is not a JSON object")
        return None
    return data


def _check_description(surface: str, value, errors: list[str]) -> None:
    if not isinstance(value, str) or not value.strip():
        errors.append(f"D2: {surface} description is missing, empty, or "
                      f"not a string")
        return
    for label, pattern in FORBIDDEN_PATTERNS:
        if pattern.search(value):
            errors.append(
                f"D3: {surface} description contains unlicensed claim "
                f"language ({label!r}) — distribution surfaces must stay "
                f"within the evidence record "
                f"(docs/STAGE_CAPABILITY_MATRIX.md); see #753"
            )
    if _PERCENT_RE.search(value.lower()):
        errors.append(
            f"D3: {surface} description carries a percentage figure — "
            f"descriptions can never carry the measurement provenance the "
            f"capability matrix requires for numeric claims; see #753"
        )
    for m in _PLUGIN_EXPOSED_RE.finditer(value):
        if int(m.group(1)) != len(MIRRORS):
            errors.append(
                f"D5: {surface} description claims {m.group(1)} "
                f"plugin-exposed agents but the check_agents_mirror_sync "
                f"MIRRORS roster has {len(MIRRORS)}"
            )


def run(root: Path) -> list[str]:
    errors: list[str] = []
    plugin_dir = root / ".claude-plugin"

    plugin = _load_manifest(plugin_dir / "plugin.json", errors)
    if plugin is not None:
        description = plugin.get("description")
        _check_description("plugin.json", description, errors)
        if isinstance(description, str) and not AGENT_CLAIM_RE.search(
            description
        ):
            errors.append(
                "D4: plugin.json description carries no agent-count token "
                "invariant 8 can bind ('N-agent' / 'N prompt roles', "
                "canonical casing) — a reworded or dropped count detaches "
                "the advertised number from the tree (#414); see #753"
            )

    marketplace = _load_manifest(plugin_dir / "marketplace.json", errors)
    if marketplace is not None:
        _check_description(
            "marketplace.json", marketplace.get("description"), errors
        )
        plugins = marketplace.get("plugins")
        if not isinstance(plugins, list) or not plugins:
            errors.append("D2: marketplace.json plugins[] is missing or "
                          "empty — the per-plugin description surface cannot "
                          "silently leave this lint's coverage")
        else:
            for i, entry in enumerate(plugins):
                if not isinstance(entry, dict):
                    errors.append(f"D2: marketplace.json plugins[{i}] is "
                                  f"not an object")
                    continue
                _check_description(
                    f"marketplace.json plugins[{i}]",
                    entry.get("description"),
                    errors,
                )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    errors = run(args.root)
    if errors:
        for e in errors:
            print(f"check_distribution_surface_claims: {e}", file=sys.stderr)
        return 1
    print("PASSED: check_distribution_surface_claims — distribution-surface "
          "descriptions stay within the evidence record")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
