#!/usr/bin/env python3

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Optional




def read_bytes_or_die(path: str) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        print(f"audit_snapshot: file not found: {path}", file=sys.stderr)
        sys.exit(2)
    except PermissionError:
        print(f"audit_snapshot: permission denied: {path}", file=sys.stderr)
        sys.exit(2)


def reject_if_binary(path: str, content: bytes) -> None:
    if b"\0" in content:
        print(
            f"audit_snapshot: file contains NUL bytes (binary not supported): {path}",
            file=sys.stderr,
        )
        sys.exit(64)


def sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _extract_template_sections(template_str: str, section_numbers: list[int]) -> str:
    import re as _re

    def _mask_fences(s: str) -> str:
        fence_re = _re.compile(
            r"^([ \t]*)(```|~~~)[^\n]*\n.*?^\1\2[ \t]*$",
            _re.DOTALL | _re.MULTILINE,
        )
        def _repl(m: _re.Match[str]) -> str:
            return "".join(" " if ch != "\n" else "\n" for ch in m.group(0))
        return fence_re.sub(_repl, s)

    masked = _mask_fences(template_str)

    boundary_re = _re.compile(r"^## (?:Section (\d+)( —|$)|.+)", _re.MULTILINE)
    matches = list(boundary_re.finditer(masked))
    if not matches:
        return template_str

    section_starts: list[tuple[int, int]] = []
    for i, m in enumerate(matches):
        if m.group(1) is not None:
            section_starts.append((int(m.group(1)), i))

    requested = set(section_numbers)
    if not requested.issubset({n for n, _ in section_starts}):
        missing = requested - {n for n, _ in section_starts}
        raise ValueError(
            f"audit_snapshot: requested template sections {sorted(missing)} not found "
            f"(template has Sections {sorted({n for n, _ in section_starts})})"
        )

    parts: list[str] = []
    for sec_num, match_idx in section_starts:
        if sec_num not in requested:
            continue
        start = matches[match_idx].start()
        end = (
            matches[match_idx + 1].start()
            if match_idx + 1 < len(matches)
            else len(template_str)
        )
        parts.append(template_str[start:end].rstrip() + "\n\n")
    return "".join(parts)


_SECTION_4F_BY_AGENT = {
    "synthesis_agent": (
        "(f) Cross-section consistency check: for every source cited in 2+ "
        "sections of the primary deliverable, verify the source's "
        "characterization is compatible across sections; flag any pair of "
        "sections that pull the source's effect in incompatible directions "
        "(Pattern A1)."
    ),
    "research_architect_agent": (
        "(f) Construct-equivalence test: for every survey item labelled "
        "'reverse-coded', verify it meets the construct-equivalence "
        "definition in `shared/references/psychometric_terminology_glossary.md`."
    ),
    "report_compiler_agent": (
        "(f) Mandatory three-part check: (i) word count = "
        "`len(body.split())` <= publisher cap minus 3-5% buffer per "
        "`shared/references/word_count_conventions.md`; (ii) every entry of "
        "the upstream `protected_hedges` block per "
        "`shared/references/protected_hedging_phrases.md` appears verbatim "
        "in the abstract; (iii) no claim in the abstract is less hedged than "
        "its anchor in the body. Failure of any sub-check is a P1 finding."
    ),
}


def render_prompt(
    audit_template: bytes,
    primary_paths: list[str],
    primary_contents: list[bytes],
    supporting_paths: list[str],
    supporting_contents: list[bytes],
    round_n: int,
    target_rounds: int,
    git_sha: str,
    stage: int,
    agent: str,
    prior_findings: Optional[bytes],
) -> bytes:
    section_4f = _SECTION_4F_BY_AGENT.get(
        agent,
        f"(f) Bundle-specific check (no agent-specific clause registered for {agent}; "
        "treat 4(f) as N/A and run only (a)-(e)).",
    )

    if round_n <= 1:
        prior_summary = "none (first round, baseline audit)"
    elif prior_findings is not None:
        prior_summary = (
            "(prior findings attached as supporting context — see file listing "
            "below; verify each carries-forward / closes per (a) and (e))"
        )
    else:
        prior_summary = "(no previous-findings file provided)"

    primary_listing = "\n".join(f"- {p}" for p in primary_paths) or "- (none)"
    supporting_listing = (
        "\n".join(f"- {p}" for p in supporting_paths) if supporting_paths else "- (none)"
    )

    template_str = audit_template.decode("utf-8", errors="replace")
    section_0 = _extract_template_sections(template_str, [0])
    section_3_to_7 = _extract_template_sections(template_str, [3, 6, 7])

    rendered_intro = (
        f"# ARS v3.6.7 cross-model audit — round {round_n} of {target_rounds}\n"
        f"# Stage: {stage} | Agent: {agent}\n"
        f"# Git SHA at audit start: {git_sha}\n\n"
        f"{section_0}"
        f"## Section 1 — Round metadata\n\n"
        f"Audit round: {round_n} of {target_rounds}\n"
        f"Previous rounds: {prior_summary}\n"
        f"Bundle scope: Stage {stage} deliverable for {agent}\n\n"
        f"## Section 2 — Bundle inventory\n\n"
        f"Authoritative context (commit {git_sha}):\n\n"
        f"Primary deliverables (audit target):\n{primary_listing}\n\n"
        f"Supporting context (do not audit; reference only):\n{supporting_listing}\n\n"
        f"## Section 4 — Round {round_n} job\n\n"
        f"(a) Verify each round-{round_n - 1} finding closed correctly. List by ID.\n"
        f"(b) Audit for new issues introduced by round-{round_n - 1} corrections (cascade audit).\n"
        f"(c) Run the 7 audit dimensions (§3.1-§3.7) plus the bundle-specific Section 4(f) check on the primary deliverables. Report each finding with the dimension or `4(f)` that surfaced it.\n"
        f"(d) Anchoring-bias residual check on closed findings.\n"
        f"(e) PARTIAL-vs-CLOSED check.\n"
        f"{section_4f}\n\n"
        f"## Section 5 — Convergence target\n\n"
        f"Convergence target: ZERO findings of ANY severity in one round.\n\n"
    )

    parts: list[bytes] = []
    parts.append(rendered_intro.encode("utf-8"))
    parts.append(section_3_to_7.encode("utf-8"))
    parts.append(b"\n\n## Primary deliverables (audit target)\n\n")
    for path, content in zip(primary_paths, primary_contents):
        parts.append(f"--- PRIMARY: {path} ---\n".encode("utf-8"))
        parts.append(content)
        parts.append(b"\n")
    if supporting_paths:
        parts.append(b"\n## Supporting context (reference only)\n\n")
        for path, content in zip(supporting_paths, supporting_contents):
            parts.append(f"--- SUPPORTING: {path} ---\n".encode("utf-8"))
            parts.append(content)
            parts.append(b"\n")
    return b"".join(parts)


def write_manifest(
    out_path: str,
    primary_shas: list[tuple[str, str]],
    supporting_shas: list[tuple[str, str]],
    audit_template_path: str,
    audit_template_sha: str,
) -> str:
    lines: list[str] = []
    for path, sha in primary_shas:
        lines.append(f"primary:{path}:{sha}")
    for path, sha in supporting_shas:
        lines.append(f"supporting:{path}:{sha}")
    lines.append(f"template:{audit_template_path}:{audit_template_sha}")
    lines.sort()
    manifest_text = "\n".join(lines) + "\n"
    manifest_bytes = manifest_text.encode("utf-8")
    try:
        with open(out_path, "wb") as f:
            f.write(manifest_bytes)
    except OSError as e:
        print(f"audit_snapshot: manifest write failed: {e}", file=sys.stderr)
        sys.exit(2)
    return sha256_hex(manifest_bytes)


def write_prompt(out_path: str, prompt_bytes: bytes) -> None:
    try:
        with open(out_path, "wb") as f:
            f.write(prompt_bytes)
    except OSError as e:
        print(f"audit_snapshot: prompt write failed: {e}", file=sys.stderr)
        sys.exit(2)


def dedupe_preserving_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out




def cmd_snapshot(args: argparse.Namespace) -> int:
    primary = list(args.primary or [])
    supporting = list(args.supporting or [])
    if args.previous_findings:
        supporting.append(args.previous_findings)
    supporting = dedupe_preserving_order(supporting)

    if not primary:
        print("audit_snapshot: --primary is required", file=sys.stderr)
        return 64
    if not args.audit_template:
        print("audit_snapshot: --audit-template is required", file=sys.stderr)
        return 64
    if not args.output_dir or not args.run_id:
        print("audit_snapshot: --output-dir and --run-id are required", file=sys.stderr)
        return 64

    audit_template_bytes = read_bytes_or_die(args.audit_template)
    reject_if_binary(args.audit_template, audit_template_bytes)
    audit_template_sha = sha256_hex(audit_template_bytes)

    primary_contents: list[bytes] = []
    primary_shas: list[tuple[str, str]] = []
    for p in primary:
        content = read_bytes_or_die(p)
        reject_if_binary(p, content)
        primary_contents.append(content)
        primary_shas.append((p, sha256_hex(content)))

    supporting_contents: list[bytes] = []
    supporting_shas: list[tuple[str, str]] = []
    for s in supporting:
        content = read_bytes_or_die(s)
        reject_if_binary(s, content)
        supporting_contents.append(content)
        supporting_shas.append((s, sha256_hex(content)))

    prior_findings_bytes: Optional[bytes] = None
    if args.previous_findings:
        for path, content in zip([s for s, _ in supporting_shas], supporting_contents):
            if path == args.previous_findings:
                prior_findings_bytes = content
                break

    try:
        prompt_bytes = render_prompt(
            audit_template_bytes,
            [p for p, _ in primary_shas],
            primary_contents,
            [s for s, _ in supporting_shas],
            supporting_contents,
            args.round,
            args.target_rounds,
            args.git_sha or "unknown",
            args.stage,
            args.agent,
            prior_findings_bytes,
        )
    except ValueError as e:
        print(f"audit_snapshot: prompt render failed: {e}", file=sys.stderr)
        return 64

    manifest_path = os.path.join(args.output_dir, f"{args.run_id}.manifest.txt")
    bundle_manifest_sha = write_manifest(
        manifest_path,
        primary_shas,
        supporting_shas,
        args.audit_template,
        audit_template_sha,
    )
    prompt_path = os.path.join(args.output_dir, f"{args.run_id}.prompt.txt")
    write_prompt(prompt_path, prompt_bytes)

    summary = {
        "manifest_path": manifest_path,
        "manifest_sha": bundle_manifest_sha,
        "prompt_path": prompt_path,
        "audit_template_path": args.audit_template,
        "audit_template_sha": audit_template_sha,
        "primary_files": [{"path": p, "sha": sha} for p, sha in primary_shas],
        "supporting_files": [{"path": s, "sha": sha} for s, sha in supporting_shas],
    }
    json.dump(summary, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    if not args.manifest:
        print("audit_snapshot: --manifest is required for --verify", file=sys.stderr)
        return 64

    try:
        with open(args.manifest, encoding="utf-8") as f:
            manifest_text = f.read()
    except OSError as e:
        print(f"audit_snapshot: manifest read failed: {e}", file=sys.stderr)
        return 2

    mutated_paths: list[str] = []
    for line in manifest_text.splitlines():
        line = line.strip()
        if not line:
            continue
        if ":" not in line:
            continue
        if len(line) < 65 or line[-65] != ":":
            continue
        path_with_role = line[:-65]
        expected_sha = line[-64:]
        role_sep = path_with_role.find(":")
        if role_sep == -1:
            continue
        path = path_with_role[role_sep + 1 :]

        try:
            with open(path, "rb") as f:
                actual_sha = sha256_hex(f.read())
        except FileNotFoundError:
            mutated_paths.append(path)
            continue
        if actual_sha != expected_sha:
            mutated_paths.append(path)

    if mutated_paths:
        for p in mutated_paths:
            print(p)
        return 1
    return 0




def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="ARS v3.6.7 audit bundle snapshot helper. "
        "Modes: --snapshot (initial) or --verify (post-codex)."
    )
    sub = p.add_subparsers(dest="mode", required=True)

    snap = sub.add_parser("snapshot", help="Snapshot bundle, write manifest + prompt")
    snap.add_argument("--primary", action="append", required=True, help="Primary deliverable path (repeatable)")
    snap.add_argument("--supporting", action="append", default=[], help="Supporting context path (repeatable)")
    snap.add_argument("--previous-findings", help="Optional --previous-findings path (auto-injected into supporting with dedup)")
    snap.add_argument("--audit-template", required=True, help="Audit template path (single)")
    snap.add_argument("--output-dir", required=True, help="Where to write manifest.txt and prompt.txt")
    snap.add_argument("--run-id", required=True, help="Audit run identifier")
    snap.add_argument("--round", type=int, required=True, help="Current audit round")
    snap.add_argument("--target-rounds", type=int, required=True, help="Total target rounds")
    snap.add_argument("--git-sha", help="Repo HEAD short SHA (informational, embedded in prompt)")
    snap.add_argument("--stage", type=int, required=True, help="Stage transition (1-6) the audit gates")
    snap.add_argument(
        "--agent",
        required=True,
        choices=["synthesis_agent", "research_architect_agent", "report_compiler_agent"],
        help="Which v3.6.7 downstream agent produced the deliverable (selects Section 4(f) clause)",
    )

    ver = sub.add_parser("verify", help="Verify bundle files against snapshot manifest")
    ver.add_argument("--manifest", required=True, help="Path to <run_id>.manifest.txt")

    return p


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.mode == "snapshot":
        return cmd_snapshot(args)
    elif args.mode == "verify":
        return cmd_verify(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
