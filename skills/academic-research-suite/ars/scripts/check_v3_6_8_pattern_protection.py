#!/usr/bin/env python3

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_v3_6_7_pattern_protection import (  # noqa: E402
    PROTECTION_BLOCK as V3_6_7_PROTECTION_BLOCK,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
V3_6_7_MANIFEST = REPO_ROOT / "scripts" / "v3_6_7_inversion_manifest.json"
V3_6_8_MANIFEST = REPO_ROOT / "scripts" / "v3_6_8_inversion_manifest.json"
CODEX_BASELINE = REPO_ROOT / "scripts" / "codex_v3_6_7_block_baseline.json"

_BOM = b"\xef\xbb\xbf"


def _run_git(args: list[str], cwd: Path = REPO_ROOT) -> tuple[int, str, str]:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def _resolve_default_branch() -> tuple[str | None, str | None]:
    rc, out, _ = _run_git(["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"])
    if rc == 0 and out.startswith("origin/"):
        return out[len("origin/"):], None
    env_default = os.environ.get("GITHUB_DEFAULT_BRANCH")
    if env_default:
        return env_default, None
    return None, (
        "[ARS-V3.7.1 LINT ERROR: default branch unresolvable; clone must "
        "include origin/HEAD or set GITHUB_DEFAULT_BRANCH env]"
    )


def _ensure_full_clone() -> str | None:
    rc, out, _ = _run_git(["rev-parse", "--is-shallow-repository"])
    if rc != 0:
        return f"[ARS-V3.7.1 LINT ERROR: cannot determine clone depth: {out!r}]"
    if out.strip().lower() != "true":
        return None
    default_branch, err = _resolve_default_branch()
    if err is not None:
        return err
    rc, out, stderr = _run_git(["fetch", "--unshallow", "origin", default_branch])
    if rc != 0:
        return (
            "[ARS-V3.7.1 LINT ERROR: shallow clone detected; set fetch-depth: "
            f"0 in checkout step before running v3.7.1 byte-equivalence "
            f"check (unshallow attempt failed: {stderr!r})]"
        )
    return None


def _v3_6_7_base_commit() -> tuple[str | None, str | None]:
    rc, out, stderr = _run_git([
        "log", "-1", "--format=%H", "--",
        "scripts/v3_6_7_inversion_manifest.json",
    ])
    if rc != 0 or not out:
        return None, (
            "[ARS-V3.7.1 LINT ERROR: cannot derive v3.6.7 base commit "
            f"from `git log -1 -- scripts/v3_6_7_inversion_manifest.json`: "
            f"rc={rc} stderr={stderr!r}]"
        )
    return out.strip(), None


def _detect_pr_base_ref() -> str | None:
    env_base = os.environ.get("GITHUB_BASE_REF")
    if env_base:
        return f"origin/{env_base}"
    default_branch, _ = _resolve_default_branch()
    if default_branch:
        return f"origin/{default_branch}"
    return None


def _v3_6_7_manifest_unchanged_in_pr() -> tuple[bool, str | None]:
    pr_base = _detect_pr_base_ref()
    if pr_base is None:
        return True, None
    rc_mb, mb, _ = _run_git(["merge-base", pr_base, "HEAD"])
    if rc_mb != 0 or not mb:
        return True, None
    mb = mb.strip()
    rel = "scripts/v3_6_7_inversion_manifest.json"

    rc_log, log_out, log_err = _run_git([
        "log", "--format=%H", f"{mb}..HEAD", "--", rel,
    ])
    if rc_log != 0:
        return False, (
            "[ARS-V3.7.1 LINT ERROR: anti-self-baseline guard cannot list "
            f"manifest-touching commits in {mb[:12]}..HEAD: rc={rc_log} "
            f"stderr={log_err!r}]"
        )
    touching = [c for c in log_out.splitlines() if c.strip()]
    if touching:
        commits_str = ", ".join(c[:12] for c in touching[:5])
        suffix = f" (and {len(touching) - 5} more)" if len(touching) > 5 else ""
        return False, (
            "[ARS-V3.7.1 LINT ERROR: anti-self-baseline guard tripped: "
            f"v3.6.7 manifest touched by {len(touching)} commit(s) in "
            f"{mb[:12]}..HEAD: {commits_str}{suffix}. The byte-equivalence "
            "SHA gate uses the manifest's most recent modifying commit as "
            "its baseline; allowing ANY manifest touch in the PR (even one "
            "later reverted) would let the gate hash modified content "
            "against itself. Land manifest amendments in a SEPARATE PR "
            "under a v3.7+ amendment process so the next SHA gate run "
            "sees the new manifest as its baseline. "
            "(round-2 + round-4 codex P2 closure)]"
        )

    head_path = REPO_ROOT / rel
    head_bytes = head_path.read_bytes() if head_path.exists() else None
    base_bytes, err = _read_blob_at_commit(mb, rel)
    if err is not None:
        return False, (
            "[ARS-V3.7.1 LINT ERROR: anti-self-baseline guard tripped: "
            "v3.6.7 manifest does not exist at PR base commit "
            f"{mb[:12]}. Manifest creation / re-creation is not a "
            "v3.7.1-work-PR action. Land manifest changes in a separate "
            "amendment PR (round-2 codex P2 closure)]"
        )
    if head_bytes is None:
        return False, (
            "[ARS-V3.7.1 LINT ERROR: anti-self-baseline guard tripped: "
            "v3.6.7 manifest is missing at PR HEAD but present at PR base. "
            "Deletion is not a v3.7.1-work-PR action]"
        )
    if head_bytes != base_bytes:
        return False, (
            "[ARS-V3.7.1 LINT ERROR: anti-self-baseline guard tripped: "
            "v3.6.7 manifest bytes differ between HEAD and PR base, but "
            "no commit in merge-base..HEAD lists it as a path. This is a "
            "history-shape anomaly — investigate before proceeding]"
        )
    return True, None


def _strip_file_bom(file_bytes: bytes) -> bytes:
    if file_bytes.startswith(_BOM):
        return file_bytes[len(_BOM):]
    return file_bytes


_normalize_bytes = _strip_file_bom


def _extract_block_bytes(file_bytes: bytes) -> bytes | None:
    file_bytes = _strip_file_bom(file_bytes)
    text = file_bytes.decode("utf-8", errors="replace")

    heading_re = re.compile(
        r"(?im)^[ \t]*#{1,3}[ \t]+" + re.escape(V3_6_7_PROTECTION_BLOCK)
    )
    match = heading_re.search(text)
    if match is None:
        return None
    line_start = match.start()

    next_heading_re = re.compile(r"(?m)^[ \t]*#{1,3}[ \t]+")
    eol = text.find("\n", match.end())
    search_start = (eol + 1) if eol >= 0 else len(text)
    next_match = next_heading_re.search(text, pos=search_start)
    block_end = next_match.start() if next_match else len(text)
    block_with_prefix = text[line_start:block_end]
    return block_with_prefix.encode("utf-8")


def _read_blob_at_commit(commit: str, repo_relpath: str) -> tuple[bytes | None, str | None]:
    result = subprocess.run(
        ["git", "show", f"{commit}:{repo_relpath}"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        return None, (
            f"[ARS-V3.7.1 LINT ERROR: `git show {commit}:{repo_relpath}` "
            f"failed: {stderr!r}]"
        )
    return result.stdout, None


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _is_codex_distribution() -> bool:
    manifest_path = REPO_ROOT.parent / "manifest.json"
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    return isinstance(manifest, dict) and manifest.get("generated_for") == "codex"


def _load_codex_baseline() -> tuple[dict[str, object] | None, str | None]:
    if not CODEX_BASELINE.exists():
        return None, (
            "[ARS-V3.7.1 LINT ERROR: Codex v3.6.7 block baseline missing at "
            f"{CODEX_BASELINE.relative_to(REPO_ROOT)}]"
        )
    try:
        data = json.loads(CODEX_BASELINE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return None, f"[ARS-V3.7.1 LINT ERROR: Codex v3.6.7 block baseline unreadable: {exc}]"
    files = data.get("files")
    if not isinstance(files, dict):
        return None, "[ARS-V3.7.1 LINT ERROR: Codex baseline 'files' must be an object]"
    return data, None


def check_codex_byte_equivalence(verbose: bool = True) -> int:
    baseline, err = _load_codex_baseline()
    if err is not None:
        print(err)
        return 1

    expected_manifest_sha = baseline.get("manifest_sha256")
    if not isinstance(expected_manifest_sha, str):
        print("[ARS-V3.7.1 LINT ERROR: Codex baseline missing manifest_sha256]")
        return 1
    if not V3_6_7_MANIFEST.exists():
        print("[ARS-V3.7.1 LINT ERROR: v3.6.7 manifest missing at PR HEAD]")
        return 1
    current_manifest_sha = _sha256(V3_6_7_MANIFEST.read_bytes())
    if current_manifest_sha != expected_manifest_sha:
        print(
            "[ARS-V3.7.1 LINT ERROR: anti-self-baseline guard tripped: "
            "v3.6.7 manifest bytes differ from the packaged Codex baseline]"
        )
        return 1

    files_v367, err = _load_v3_6_7_manifest()
    if err is not None:
        print(err)
        return 1
    baseline_files = baseline["files"]
    if set(files_v367) != set(baseline_files):
        print(
            "[ARS-V3.7.1 LINT ERROR: Codex baseline file set does not match "
            "scripts/v3_6_7_inversion_manifest.json]"
        )
        return 1

    failures: list[str] = []
    for rel in files_v367:
        head_path = REPO_ROOT / rel
        if not head_path.exists():
            failures.append(
                f"  [{rel}] missing at PR HEAD (deletion of v3.6.7-protected "
                "file would re-open v3.6.7 convergence; restore the file)"
            )
            continue
        head_block = _extract_block_bytes(head_path.read_bytes())
        if head_block is None:
            failures.append(
                f"  [{rel}] PATTERN PROTECTION (v3.6.7) marker missing at "
                "PR HEAD (the v3.6.7-tagged block was renamed or removed; "
                "boundary rule violated — v3.7.1 must NOT mutate v3.6.7 blocks)"
            )
            continue
        expected = baseline_files[rel]
        if not isinstance(expected, dict) or not isinstance(expected.get("block_sha256"), str):
            failures.append(f"  [{rel}] Codex baseline entry is malformed")
            continue
        head_sha = _sha256(head_block)
        base_sha = expected["block_sha256"]
        if head_sha != base_sha:
            failures.append(
                f"  [{rel}] BYTE-EQUIVALENCE FAIL\n"
                f"      HEAD     SHA-256: {head_sha}\n"
                f"      v3.6.7   SHA-256: {base_sha}\n"
                f"      v3.6.7-tagged PATTERN PROTECTION block changed; "
                f"v3.7.1 boundary rule violated. Restore the block or land "
                f"a v3.6.7+ amendment manifest first."
            )
        elif verbose:
            print(f"  [{rel}] PASS (sha256={head_sha[:12]})")

    if failures:
        print("[ARS-V3.7.1 LINT ERROR: v3.6.7 PATTERN PROTECTION block byte-equivalence failures]")
        for line in failures:
            print(line)
        return 1
    if verbose:
        print(f"[v3.7.1 SHA gate] PASSED ({len(files_v367)} v3.6.7 protected file(s))")
    return 0


def _load_v3_6_7_manifest() -> tuple[list[str] | None, str | None]:
    if not V3_6_7_MANIFEST.exists():
        return None, (
            "[ARS-V3.7.1 LINT ERROR: v3.6.7 manifest missing at "
            f"{V3_6_7_MANIFEST.relative_to(REPO_ROOT)}]"
        )
    try:
        data = json.loads(V3_6_7_MANIFEST.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return None, f"[ARS-V3.7.1 LINT ERROR: v3.6.7 manifest unreadable: {exc}]"
    files = data.get("files")
    if not isinstance(files, list) or not all(isinstance(p, str) for p in files):
        return None, (
            "[ARS-V3.7.1 LINT ERROR: v3.6.7 manifest 'files' must be a list "
            "of strings]"
        )
    return files, None


def _load_v3_6_8_manifest() -> tuple[dict | None, str | None]:
    if not V3_6_8_MANIFEST.exists():
        return None, (
            "[ARS-V3.7.1 LINT ERROR: v3.6.8 manifest missing at "
            f"{V3_6_8_MANIFEST.relative_to(REPO_ROOT)}]"
        )
    try:
        data = json.loads(V3_6_8_MANIFEST.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return None, f"[ARS-V3.7.1 LINT ERROR: v3.6.8 manifest unreadable: {exc}]"
    if data.get("scope") != "v3.6.8-only":
        return None, (
            "[ARS-V3.7.1 LINT ERROR: v3.6.8 manifest 'scope' must be "
            f"'v3.6.8-only', got {data.get('scope')!r}]"
        )
    files = data.get("files")
    if not isinstance(files, list) or not all(isinstance(p, str) for p in files):
        return None, (
            "[ARS-V3.7.1 LINT ERROR: v3.6.8 manifest 'files' must be a list "
            "of strings (may be empty until Step 3a populates)]"
        )
    return data, None



TWO_LAYER_BLOCK_HEADING = "## Two-Layer Citation Emission (v3.7.1)"

_NON_IDENT_BEFORE = r"(?<![A-Za-z0-9])"
_NON_IDENT_AFTER = r"(?![A-Za-z0-9])"
_FORBIDDEN_RESOLVER_TERMS = (
    re.compile(_NON_IDENT_BEFORE + r"finalizers?" + _NON_IDENT_AFTER, re.IGNORECASE),
    re.compile(_NON_IDENT_BEFORE + r"orchestrators?" + _NON_IDENT_AFTER, re.IGNORECASE),
    re.compile(_NON_IDENT_BEFORE + r"stage[\s\-_]?gates?" + _NON_IDENT_AFTER, re.IGNORECASE),
    re.compile(_NON_IDENT_BEFORE + r"terminal[\s\-_]?gates?" + _NON_IDENT_AFTER, re.IGNORECASE),
    re.compile(_NON_IDENT_BEFORE + r"resolvers?" + _NON_IDENT_AFTER, re.IGNORECASE),
)

_FRONTMATTER_TARGET_RE = (
    r"front[\s\-_]?matter"
)
_FRONTMATTER_READ_VERB_RE = re.compile(
    _NON_IDENT_BEFORE + r"(?P<verb>"
    r"read|reads?|reading|"
    r"look\s*up|looks?\s*up|looking\s*up|"
    r"dereference|dereferences?|dereferencing|"
    r"consult|consults?|consulting|"
    r"open|opens?|opening|"
    r"parse|parses?|parsing|"
    r"load|loads?|loading|"
    r"access|accesses|accessing|"
    r"query|queries|querying|"
    r"fetch|fetches|fetching"
    r")" + _NON_IDENT_AFTER + r"[\s\S]{0,80}?" + _NON_IDENT_BEFORE
    + _FRONTMATTER_TARGET_RE + _NON_IDENT_AFTER,
    re.IGNORECASE,
)
_FRONTMATTER_NEGATION_TOKENS_RE = re.compile(
    r"\b(?:never|do\s+not|don'?t|must\s+not|mustn'?t|"
    r"cannot|can'?t|may\s+not|shall\s+not|forbidden|"
    r"NEVER|DO\s+NOT|MUST\s+NOT)\b",
    re.IGNORECASE,
)
_FRONTMATTER_NEGATION_WINDOW = 30


_SENTENCE_TERMINATOR_RE = re.compile(
    r"[.;!?]\s|[.;!?]$|\n\s*\n|\n[ \t]*[-*+][ \t]+|\n[ \t]*\d+\.[ \t]+"
)


def _negation_anchored_to_verb(block: str, verb_pos: int) -> bool:
    window_start = max(0, verb_pos - _FRONTMATTER_NEGATION_WINDOW)
    window = block[window_start:verb_pos]
    last_term = None
    for m in _SENTENCE_TERMINATOR_RE.finditer(window):
        last_term = m
    if last_term is not None:
        window = window[last_term.end():]
    return _FRONTMATTER_NEGATION_TOKENS_RE.search(window) is not None


_TWO_LAYER_TITLE_EXACT_RE = re.compile(
    r"(?m)^[ \t]*(?P<level>#{1,6})[ \t]+Two-Layer Citation Emission \(v3\.7\.1\)[ \t]*$"
)
_TWO_LAYER_TITLE_DRIFT_RE = re.compile(
    r"(?m)^[ \t]*(?P<level>#{1,6})[ \t]+Two-Layer Citation Emission \(v3\.7\.1\)"
    r"(?P<trailing>[^\n]*)$"
)


def _find_all_two_layer_block_positions(text: str) -> list[int]:
    positions: list[int] = []
    for m in _TWO_LAYER_TITLE_DRIFT_RE.finditer(text):
        trailing = m.group("trailing")
        if trailing.strip() == "":
            positions.append(m.start())
        else:
            positions.append(m.start())
    return positions


def _find_drift_titles(text: str) -> list[tuple[int, str]]:
    drifts: list[tuple[int, str]] = []
    for m in _TWO_LAYER_TITLE_DRIFT_RE.finditer(text):
        trailing = m.group("trailing")
        if trailing.strip() != "":
            line = text[m.start(): m.end()]
            drifts.append((m.start(), line))
    return drifts


def _find_canonical_h2_position(text: str) -> int | None:
    for m in _TWO_LAYER_TITLE_EXACT_RE.finditer(text):
        if m.group("level") == "##":
            return m.start()
    return None


def _extract_two_layer_block(text: str) -> tuple[str | None, int | None, int | None]:
    line_start = _find_canonical_h2_position(text)
    if line_start is None:
        return None, None, None
    next_h_re = re.compile(r"(?m)^[ \t]*#{1,3}[ \t]+")
    head_eol = text.find("\n", line_start + len(TWO_LAYER_BLOCK_HEADING))
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    next_match = next_h_re.search(text, pos=search_start)
    block_end = next_match.start() if next_match else len(text)
    return text[line_start:block_end], line_start, block_end


def _split_into_sentences(block: str) -> list[str]:
    normalized = re.sub(r"\n[ \t]*[-*+][ \t]+", ". ", block)
    parts = re.split(r"(?:[.;!?]\s+)|(?:\n\n)", normalized)
    return [p.strip() for p in parts if p.strip()]


def check_step3a_invariants(verbose: bool = True) -> int:
    data, err = _load_v3_6_8_manifest()
    if err is not None:
        print(err)
        return 1
    files: list[str] = data["files"]
    if not files:
        if verbose:
            print(
                "[v3.7.1 Step 3a invariants] manifest 'files' empty — Step 3a "
                "has not populated yet (vacuous PASS)"
            )
        return 0

    failures: list[str] = []
    for rel in files:
        agent_path = REPO_ROOT / rel
        if not agent_path.exists():
            failures.append(
                f"  [{rel}] manifest references missing file"
            )
            continue
        text = agent_path.read_text(encoding="utf-8")
        positions = _find_all_two_layer_block_positions(text)
        drifts = _find_drift_titles(text)
        for _, drift_line in drifts:
            failures.append(
                f"  [{rel}] FAIL: heading-drift detected: "
                f"{drift_line.strip()!r}. Any heading whose title begins "
                f"with 'Two-Layer Citation Emission (v3.7.1)' but carries "
                f"trailing text is a duplicate-by-drift — its body sits "
                f"outside the canonical block scan range and could carry "
                f"contradictory instructions. Rename or remove."
            )
        exact_count = len(positions) - len(drifts)
        if exact_count > 1:
            failures.append(
                f"  [{rel}] FAIL: {exact_count} exact-title "
                f"'{TWO_LAYER_BLOCK_HEADING}' headings found; exactly one "
                f"is required per Step 3a (duplicates risk contradictory "
                f"instructions silently passing per-block invariants)"
            )
        block, _, _ = _extract_two_layer_block(text)
        if block is None:
            failures.append(
                f"  [{rel}] Two-Layer Citation Emission block missing "
                f"(expected H2 heading '{TWO_LAYER_BLOCK_HEADING}')"
            )
            continue

        has_ref_marker = "<!--ref:" in block
        has_author_year = bool(
            re.search(r"author[\s-]year|author,\s*year", block, re.IGNORECASE)
        )
        if not has_ref_marker:
            failures.append(
                f"  [{rel}] invariant (i) FAIL: two-layer form missing "
                f"hidden-layer marker `<!--ref:slug-->`. The block must "
                f"specify the HTML-comment literal `<!--ref:` so agents emit "
                f"the hidden-layer marker."
            )
        if not has_author_year:
            failures.append(
                f"  [{rel}] invariant (i) FAIL: two-layer form missing "
                f"visible-layer anchor (author-year / author, year). The "
                f"block must name the visible-layer form."
            )

        for pattern in _FORBIDDEN_RESOLVER_TERMS:
            m = pattern.search(block)
            if m is not None:
                failures.append(
                    f"  [{rel}] invariant (ii) FAIL: block mentions "
                    f"'{m.group(0)}' (strict partial-inversion: agent must "
                    f"NOT name the resolver layer / finalizer / orchestrator "
                    f"/ stage gate / terminal gate / resolver)"
                )

        for verb_match in _FRONTMATTER_READ_VERB_RE.finditer(block):
            verb_pos = verb_match.start("verb")
            if _negation_anchored_to_verb(block, verb_pos):
                continue
            excerpt_start = max(0, verb_pos - 30)
            excerpt_end = min(len(block), verb_match.end() + 30)
            excerpt = block[excerpt_start:excerpt_end].replace("\n", " ")
            failures.append(
                f"  [{rel}] invariant (iii) FAIL: block instructs agent to "
                f"'{verb_match.group(0).strip()}' frontmatter without "
                f"a directly anchored negation. Agent must learn slug ONLY "
                f"from corpus context in its prompt; frontmatter access is "
                f"forbidden in this block. Excerpt: {excerpt!r}"
            )

        if verbose and not any(rel in f for f in failures):
            print(f"  [{rel}] Step 3a invariants PASS")

    if failures:
        print("[ARS-V3.7.1 LINT ERROR: Step 3a Two-Layer Citation Emission invariants]")
        for line in failures:
            print(line)
        return 1
    if verbose:
        print(
            f"[v3.7.1 Step 3a invariants] PASSED ({len(files)} manifest agent(s))"
        )
    return 0


def check_byte_equivalence(verbose: bool = True) -> int:
    if _is_codex_distribution():
        return check_codex_byte_equivalence(verbose=verbose)

    err = _ensure_full_clone()
    if err is not None:
        print(err)
        return 1

    ok, err = _v3_6_7_manifest_unchanged_in_pr()
    if not ok:
        print(err)
        return 1

    base_commit, err = _v3_6_7_base_commit()
    if err is not None:
        print(err)
        return 1
    if verbose:
        print(f"[v3.7.1 SHA gate] v3.6.7 base commit: {base_commit[:12]}")

    files_v367, err = _load_v3_6_7_manifest()
    if err is not None:
        print(err)
        return 1
    if not files_v367:
        print(
            "[ARS-V3.7.1 LINT ERROR: v3.6.7 manifest carries empty file list; "
            "expected the three v3.6.7-frozen agent files]"
        )
        return 1

    _, err = _load_v3_6_8_manifest()
    if err is not None:
        print(err)
        return 1

    failures: list[str] = []
    for rel in files_v367:
        head_path = REPO_ROOT / rel
        if not head_path.exists():
            failures.append(
                f"  [{rel}] missing at PR HEAD (deletion of v3.6.7-protected "
                "file would re-open v3.6.7 convergence; restore the file)"
            )
            continue
        head_bytes_full = head_path.read_bytes()
        head_block = _extract_block_bytes(head_bytes_full)
        if head_block is None:
            failures.append(
                f"  [{rel}] PATTERN PROTECTION (v3.6.7) marker missing at "
                "PR HEAD (the v3.6.7-tagged block was renamed or removed; "
                "boundary rule violated — v3.7.1 must NOT mutate v3.6.7 blocks)"
            )
            continue
        base_bytes_full, err = _read_blob_at_commit(base_commit, rel)
        if err is not None:
            failures.append(f"  [{rel}] {err}")
            continue
        base_block = _extract_block_bytes(base_bytes_full)
        if base_block is None:
            failures.append(
                f"  [{rel}] PATTERN PROTECTION (v3.6.7) marker missing at "
                f"v3.6.7 base commit {base_commit[:12]} — manifest "
                "derivation produced an inconsistent base"
            )
            continue
        head_sha = _sha256(head_block)
        base_sha = _sha256(base_block)
        if head_sha != base_sha:
            failures.append(
                f"  [{rel}] BYTE-EQUIVALENCE FAIL\n"
                f"      HEAD     SHA-256: {head_sha}\n"
                f"      v3.6.7   SHA-256: {base_sha}\n"
                f"      v3.6.7-tagged PATTERN PROTECTION block changed; "
                f"v3.7.1 boundary rule violated. Restore the block or land "
                f"a v3.6.7+ amendment manifest first."
            )
        elif verbose:
            print(f"  [{rel}] PASS (sha256={head_sha[:12]})")

    if failures:
        print("[ARS-V3.7.1 LINT ERROR: v3.6.7 PATTERN PROTECTION block byte-equivalence failures]")
        for line in failures:
            print(line)
        return 1
    if verbose:
        print(f"[v3.7.1 SHA gate] PASSED ({len(files_v367)} v3.6.7 protected file(s))")
    return 0


def main() -> int:
    rc_sha = check_byte_equivalence()
    rc_invariants = check_step3a_invariants()
    return 1 if (rc_sha or rc_invariants) else 0


if __name__ == "__main__":
    sys.exit(main())
