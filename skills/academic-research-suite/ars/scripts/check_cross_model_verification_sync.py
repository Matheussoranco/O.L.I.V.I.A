from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "shared" / "cross_model_verification.md"
GUARD_DIR = REPO / "scripts" / "cross_model_verification"

REQUIRED_FILTERS = [
    "openai_has_completed_web_search.jq",
    "openai_text.jq",
    "openai_sources.jq",
    "gemini_is_grounded.jq",
    "gemini_sources.jq",
]

REQUIRED_BRANCHES = [
    "NOT_SEARCHED",
    "CROSS-MODEL-ERROR",
]


def _strip_trailing_comment(line: str) -> str:
    in_single = in_double = False
    prev = ""
    for i, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and (i == 0 or prev.isspace()):
            return line[:i].rstrip()
        prev = ch
    return line


def _bash_blocks(text: str) -> list[list[str]]:
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for raw in text.splitlines():
        stripped = raw.strip()
        if current is None and stripped.startswith("```bash"):
            current = []
            continue
        if current is not None and stripped == "```":
            blocks.append(current)
            current = None
            continue
        if current is not None and not stripped.startswith("#"):
            code = _strip_trailing_comment(raw)
            if code.strip():
                current.append(code)
    if current is not None:
        blocks.append(current)
    return blocks


def _bash_code_lines(text: str) -> list[str]:
    lines: list[str] = []
    for block in _bash_blocks(text):
        lines.extend(block)
    return lines


def main() -> int:
    failures: list[str] = []

    if not DOC.is_file():
        print(f"[cross-model-sync] FAIL: doc not found: {DOC}")
        return 1
    text = DOC.read_text(encoding="utf-8")

    bash_code = "\n".join(_bash_code_lines(text))

    on_disk = {p.name for p in GUARD_DIR.glob("*.jq")}
    listed = set(REQUIRED_FILTERS)
    for name in sorted(listed - on_disk):
        failures.append(f"REQUIRED_FILTERS lists {name} but it is not on disk in {GUARD_DIR.name}/")
    for name in sorted(on_disk - listed):
        failures.append(
            f"{name} exists in {GUARD_DIR.name}/ but is not in REQUIRED_FILTERS "
            f"(add it so the lint pins its doc reference)"
        )

    for name in REQUIRED_FILTERS:
        if not re.search(r"jq\b[^\n']*-f\s+\S*" + re.escape(name), bash_code):
            failures.append(
                f"doc does not load {name} via `jq -f` in an executable bash line "
                f"(prose/comment mentions don't count)"
            )

    for branch in REQUIRED_BRANCHES:
        if branch not in text:
            failures.append(f"doc dropped required safety branch: {branch}")

    GROUNDING_TOKENS = (
        "web_search_call", "url_citation", "groundingSupports",
        "groundingChunkIndices", "groundingChunks", "webSearchQueries",
    )
    for m in re.finditer(r"jq\s+((?:-[A-Za-z]+\s+)*)(['\"])(.*?)\2", bash_code, re.DOTALL):
        flags, program = m.group(1), m.group(3)
        if re.search(r"(?<!\S)-f(?!\S)", flags):
            continue
        hit = next((t for t in GROUNDING_TOKENS if t in program), None)
        if hit:
            failures.append(
                f"doc inlines a jq program referencing {hit!r}; load the canonical .jq via "
                f"`jq -f` instead so the guard stays behavior-tested"
            )


    if re.search(r"(?<![A-Z_])OPENAI_BASE_URL=", bash_code) or re.search(
        r"\$\{?OPENAI_BASE_URL\b", bash_code
    ):
        failures.append(
            "executable bash reads/sets OPENAI_BASE_URL; the compatible path must use "
            "ARS_OPENAI_COMPAT_BASE_URL (reading the standard SDK var silently downgrades "
            "existing first-party users — the #453 passive-downgrade regression)"
        )

    if "/v1/v1" in bash_code:
        failures.append("executable bash contains a literal '/v1/v1' (double-/v1 endpoint bug)")
    if re.search(r"api\.openai\.com[^\n]*chat/completions", bash_code):
        failures.append(
            "compatible endpoint must not fall back to api.openai.com/chat/completions; "
            "require ARS_OPENAI_COMPAT_BASE_URL"
        )

    if "openai_compatible" in bash_code:
        compat_blocks = [
            "\n".join(b) for b in _bash_blocks(text)
            if "ARS_OPENAI_COMPAT_BASE_URL%/}/chat/completions" in "\n".join(b)
        ]
        if not compat_blocks:
            failures.append(
                "compatible path is present (openai_compatible) but the lint could not locate "
                "the compatible call block by its endpoint identifier — keep the "
                "`ARS_OPENAI_COMPAT_BASE_URL%/}/chat/completions` endpoint line so the wiring "
                "check stays live"
            )
        else:
            compat_code = "\n".join(compat_blocks)
            if not re.search(
                r"\|\s*python3?\s+(?:-\S+\s+)*\S*normalize_compat_verdict\.py", compat_code
            ):
                failures.append(
                    "the compatible block must pipe the model text into "
                    "normalize_compat_verdict.py (`... | python3 .../normalize_compat_verdict.py`); "
                    "a comment mention or unpiped reference does not count — verdict normalization "
                    "must call the canonical, behavior-tested unit, not re-implement it in bash"
                )

    if failures:
        print(f"[cross-model-sync] FAIL: {len(failures)} issue(s):")
        for f in failures:
            print(f"  - {f}")
        return 1

    print(
        f"[cross-model-sync] PASS: doc references all {len(REQUIRED_FILTERS)} canonical filters "
        f"via jq -f and retains the {', '.join(REQUIRED_BRANCHES)} branches"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
