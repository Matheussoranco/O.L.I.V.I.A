#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys

try:
    from verification_cache import VerificationCache
except ImportError:
    from scripts.verification_cache import VerificationCache


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ars-cache-invalidate",
        description="Drop cached verification entries for a citation_key.",
    )
    parser.add_argument(
        "citation_key",
        help="The citation_key whose cached resolver entries to invalidate.",
    )
    args = parser.parse_args(argv)

    cache = VerificationCache()
    cache.invalidate(args.citation_key)
    print(f"[ars-cache-invalidate] cleared cache for '{args.citation_key}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
