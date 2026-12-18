#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as e:  # pragma: no cover
    print(f"Missing dependency: {e}. Install with: pip install pyyaml", file=sys.stderr)
    sys.exit(2)


_RFC3339_MS_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"


def utc_now_ms() -> str:
    return rfc3339_ms(datetime.now(timezone.utc))


def parse_rfc3339_ms(s: str) -> datetime:
    if not (len(s) == 24 and s.endswith("Z") and s[-5] == "." and s[10] == "T"):
        raise ValueError(f"not RFC 3339 ms UTC ('...Z' with .NNN): {s!r}")
    return datetime.strptime(s[:-1] + "000", _RFC3339_MS_FORMAT).replace(tzinfo=timezone.utc)


def rfc3339_ms(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime(_RFC3339_MS_FORMAT)[:-3] + "Z"


def bump_ms(dt: datetime, n: int = 1) -> datetime:
    return dt + timedelta(milliseconds=n)


def next_verified_at_ms(passport_audit_artifacts: list[dict[str, Any]] | None) -> str:
    now = parse_rfc3339_ms(utc_now_ms())
    if not passport_audit_artifacts:
        return rfc3339_ms(now)

    latest_str = max(
        entry["verdict"]["verified_at"] for entry in passport_audit_artifacts
    )
    latest = parse_rfc3339_ms(latest_str)
    bumped = bump_ms(latest, 1)
    return rfc3339_ms(max(now, bumped))


def _load_passport_audit_artifacts(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise ValueError(f"failed to read {path}: {e}") from e

    suffix = path.suffix.lower()
    try:
        if suffix == ".json":
            data = json.loads(text)
        else:
            data = yaml.load(text, Loader=yaml.BaseLoader)  # noqa: S506 - intentional, str-only
    except (yaml.YAMLError, json.JSONDecodeError) as e:
        raise ValueError(f"failed to parse {path}: {e}") from e

    if not isinstance(data, dict):
        return []
    artifacts = data.get("audit_artifact") or []
    if not isinstance(artifacts, list):
        return []
    return artifacts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Print the next verified_at value (RFC 3339 UTC ms) strictly "
            "greater than every prior audit_artifact[] entry's verified_at "
            "in the given Material Passport (§5.4)."
        ),
    )
    parser.add_argument(
        "--passport",
        required=True,
        type=Path,
        help="Path to passport YAML or JSON containing audit_artifact[].",
    )
    args = parser.parse_args(argv)

    if not args.passport.exists():
        print(f"ERROR: passport not found: {args.passport}", file=sys.stderr)
        return 2

    try:
        artifacts = _load_passport_audit_artifacts(args.passport)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    print(next_verified_at_ms(artifacts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
