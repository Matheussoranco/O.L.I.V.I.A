from __future__ import annotations

import re

_VERDICT_RE = re.compile(r"\b(VERIFIED|NOT_FOUND|MISMATCH|NOT_SEARCHED)\b", re.IGNORECASE)

_PASS_THROUGH = {"NOT_FOUND", "MISMATCH"}


def normalize_compat_verdict(raw: str) -> dict:
    raw = raw or ""
    m = _VERDICT_RE.search(raw)
    token = m.group(1).upper() if m else None
    status = token if token in _PASS_THROUGH else "NOT_SEARCHED"
    return {"status": status, "context": raw}


def _main() -> int:
    import sys, json
    raw = sys.stdin.read()
    result = normalize_compat_verdict(raw)
    print(json.dumps({
        "status": result["status"],
        "provider": "openai_compatible",
        "context": result["context"],
    }, ensure_ascii=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main())
