#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

try:
    import yaml
except ImportError as e:  # pragma: no cover
    print(f"Missing dependency: {e}. Install with: pip install pyyaml", file=sys.stderr)
    sys.exit(2)


RUN_ID_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}Z-[0-9a-f]{4}$"
)
RFC3339_MS_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$"
)
THREAD_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")

REPO_ROOT = Path(__file__).resolve().parent.parent
PASSPORT_SCHEMAS = REPO_ROOT / "shared/contracts/passport"
AUDIT_SCHEMAS = REPO_ROOT / "shared/contracts/audit"

ENTRY_SCHEMA_PATH = PASSPORT_SCHEMAS / "audit_artifact_entry.schema.json"
JSONL_SCHEMA_PATH = AUDIT_SCHEMAS / "audit_jsonl.schema.json"
SIDECAR_SCHEMA_PATH = AUDIT_SCHEMAS / "audit_sidecar.schema.json"
VERDICT_SCHEMA_PATH = AUDIT_SCHEMAS / "audit_verdict.schema.json"

AUDIT_TEMPLATE_PATH = "shared/templates/codex_audit_multifile_template.md"


def _load_parse_audit_verdict():
    import importlib.util as _ilu

    here = Path(__file__).resolve().parent
    target = here / "parse_audit_verdict.py"
    spec = _ilu.spec_from_file_location("parse_audit_verdict", target)
    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"could not load parse_audit_verdict from {target}; "
            "Phase 6.1 dependency missing — Phase 6.3 gate cannot run "
            "without the stream-shape validator"
        )
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_stream_shape_validator():
    module = _load_parse_audit_verdict()
    return module.validate_stream_shape, module.ParseError



@dataclass
class LintError:

    rule_id: str
    message: str
    location: str = "<unknown>"
    severity: str = "error"

    def render(self) -> str:
        prefix = self.rule_id if self.severity == "error" else f"{self.rule_id} info"
        return f"[{prefix}] {self.location}: {self.message}"


@dataclass
class LintContext:

    mode: str
    entry: dict[str, Any] | None = None
    entry_path: Path | None = None
    sidecar: dict[str, Any] | None = None
    sidecar_path: Path | None = None
    verdict: dict[str, Any] | None = None
    verdict_path: Path | None = None
    jsonl_events: list[dict[str, Any]] | None = None
    jsonl_path: Path | None = None
    output_dir: Path | None = None
    passport_audit_artifacts: list[dict[str, Any]] | None = None
    passport_path: Path | None = None
    repo_root: Path = field(default_factory=lambda: REPO_ROOT)




def _sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _safe_get(d: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(d, dict):
            return None
        d = d.get(key)
        if d is None:
            return None
    return d


def _load_yaml_or_json(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    return yaml.load(text, Loader=_StrTimestampSafeLoader)


class _StrTimestampSafeLoader(yaml.SafeLoader):
    pass


def _yaml_str_timestamp_constructor(loader: yaml.Loader, node: yaml.Node) -> str:
    return loader.construct_scalar(node)


_StrTimestampSafeLoader.add_constructor(
    "tag:yaml.org,2002:timestamp", _yaml_str_timestamp_constructor
)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"jsonl row {lineno}: {e}") from e
            if not isinstance(row, dict):
                raise ValueError(f"jsonl row {lineno}: not a JSON object")
            out.append(row)
    return out


def _bare_run_id_from_basename(filename: str, ext: str) -> str | None:
    if not filename.endswith(ext):
        return None
    return filename[: -len(ext)]




def check_a1(entry: dict[str, Any] | None, verdict: dict[str, Any] | None,
             location: str = "<entry>") -> list[LintError]:
    findings: list[LintError] = []
    for label, doc in (("entry.verdict", _safe_get(entry, "verdict")), ("verdict_file", verdict)):
        if doc is None:
            continue
        status = doc.get("status") if "status" in doc else doc.get("verdict_status")
        counts = doc.get("finding_counts") or {}
        p1 = counts.get("p1")
        p2 = counts.get("p2")
        p3 = counts.get("p3")
        if status is None or not all(isinstance(x, int) for x in (p1, p2, p3)):
            continue
        failure_reason = doc.get("failure_reason")
        has_failure = isinstance(failure_reason, str) and len(failure_reason) > 0

        loc = f"{location}:{label}"
        if status == "PASS":
            if not (p1 == 0 and p2 == 0 and p3 == 0):
                findings.append(LintError("A1",
                    f"PASS requires p1==p2==p3==0 (got p1={p1},p2={p2},p3={p3})", loc))
            if has_failure:
                findings.append(LintError("A1",
                    "PASS forbids failure_reason", loc))
        elif status == "MINOR":
            if not (p1 == 0 and p2 == 0 and 1 <= p3 <= 3):
                findings.append(LintError("A1",
                    f"MINOR requires p1==0 AND p2==0 AND 1<=p3<=3 (got p1={p1},p2={p2},p3={p3}); "
                    f"zero-count MINOR is malformed — wrapper classifies zero findings as PASS",
                    loc))
            if has_failure:
                findings.append(LintError("A1",
                    "MINOR forbids failure_reason", loc))
        elif status == "MATERIAL":
            if not (p1 > 0 or p2 > 0 or p3 > 3):
                findings.append(LintError("A1",
                    f"MATERIAL requires p1>0 OR p2>0 OR p3>3 (got p1={p1},p2={p2},p3={p3})", loc))
            if has_failure:
                findings.append(LintError("A1",
                    "MATERIAL forbids failure_reason", loc))
        elif status == "AUDIT_FAILED":
            if not (p1 == 0 and p2 == 0 and p3 == 0):
                findings.append(LintError("A1",
                    f"AUDIT_FAILED requires p1==p2==p3==0 (got p1={p1},p2={p2},p3={p3})", loc))
            if not has_failure:
                findings.append(LintError("A1",
                    "AUDIT_FAILED requires failure_reason (non-empty)", loc))
    return findings


def check_a2(entry: dict[str, Any] | None, verdict: dict[str, Any] | None,
             location: str = "<entry>") -> list[LintError]:
    findings: list[LintError] = []
    for label, doc in (("entry.verdict", _safe_get(entry, "verdict")), ("verdict_file", verdict)):
        if doc is None:
            continue
        status = doc.get("status") if "status" in doc else doc.get("verdict_status")
        if status is None:
            continue
        failure_reason = doc.get("failure_reason")
        has_failure = isinstance(failure_reason, str) and len(failure_reason) > 0
        loc = f"{location}:{label}"
        if status == "AUDIT_FAILED" and not has_failure:
            findings.append(LintError("A2",
                "AUDIT_FAILED requires non-empty failure_reason", loc))
        if status != "AUDIT_FAILED" and has_failure:
            findings.append(LintError("A2",
                f"failure_reason forbidden when status={status!r}", loc))
    return findings


def check_a3(entry: dict[str, Any] | None, verdict: dict[str, Any] | None,
             location: str = "<entry>") -> list[LintError]:
    findings: list[LintError] = []
    for label, doc in (("entry.verdict", _safe_get(entry, "verdict")), ("verdict_file", verdict)):
        if doc is None:
            continue
        rnd = doc.get("round")
        target = doc.get("target_rounds")
        if not isinstance(rnd, int) or not isinstance(target, int):
            continue
        if rnd > target:
            findings.append(LintError("A3",
                f"round={rnd} > target_rounds={target}", f"{location}:{label}"))
    return findings


def check_a4(entry: dict[str, Any] | None, mode: str,
             location: str = "<entry>") -> list[LintError]:
    if entry is None:
        return []
    if "acknowledgement" not in entry:
        return []
    findings: list[LintError] = []
    if mode == "proposal":
        findings.append(LintError("A4",
            "proposal arm forbids acknowledgement", location))
        return findings
    if mode != "persisted":
        return []
    status = _safe_get(entry, "verdict", "status")
    if status != "MATERIAL":
        findings.append(LintError("A4",
            f"acknowledgement requires verdict.status==MATERIAL (got {status!r})", location))
    return findings


def check_a5(verdict: dict[str, Any] | None,
             location: str = "<verdict>") -> list[LintError]:
    if verdict is None:
        return []
    counts = verdict.get("finding_counts") or {}
    findings_list = verdict.get("findings")
    if not isinstance(findings_list, list):
        return []
    out: list[LintError] = []
    actual = {"P1": 0, "P2": 0, "P3": 0}
    for f in findings_list:
        sev = f.get("severity") if isinstance(f, dict) else None
        if sev in actual:
            actual[sev] += 1
    for n in (1, 2, 3):
        declared = counts.get(f"p{n}")
        seen = actual[f"P{n}"]
        if isinstance(declared, int) and declared != seen:
            out.append(LintError("A5",
                f"finding_counts.p{n}={declared} disagrees with findings[severity==P{n}].count={seen}",
                location))
    return out


def check_a6(verdict: dict[str, Any] | None,
             location: str = "<verdict>") -> list[LintError]:
    if verdict is None:
        return []
    status = verdict.get("verdict_status")
    findings_list = verdict.get("findings")
    if status == "AUDIT_FAILED" and isinstance(findings_list, list) and len(findings_list) > 0:
        return [LintError("A6",
            f"AUDIT_FAILED requires findings==[] (got {len(findings_list)} entries)",
            location)]
    return []


def check_a7(events: list[dict[str, Any]] | None,
             location: str = "<jsonl>") -> list[LintError]:
    if events is None:
        return []
    findings: list[LintError] = []
    started: dict[str, int] = {}
    started_dups: list[tuple[str, int]] = []
    completed: dict[str, int] = {}
    completed_dups: list[tuple[str, int]] = []

    for idx, ev in enumerate(events):
        ev_type = ev.get("type")
        if ev_type == "item.started":
            item = ev.get("item") or {}
            iid = item.get("id")
            itype = item.get("type")
            if not isinstance(iid, str):
                continue
            if itype == "agent_message":
                continue
            if iid in started:
                started_dups.append((iid, idx))
            else:
                started[iid] = idx
        elif ev_type == "item.completed":
            item = ev.get("item") or {}
            iid = item.get("id")
            itype = item.get("type")
            if not isinstance(iid, str):
                continue
            if itype == "agent_message":
                continue
            if iid in completed:
                completed_dups.append((iid, idx))
            else:
                completed[iid] = idx

    for iid, row in started_dups:
        findings.append(LintError("A7",
            f"duplicate item.started for item.id={iid!r} at row {row}", location))
    for iid, row in completed_dups:
        findings.append(LintError("A7",
            f"duplicate item.completed for item.id={iid!r} at row {row}", location))

    for iid, row in completed.items():
        if iid not in started:
            findings.append(LintError("A7",
                f"orphan item.completed for item.id={iid!r} at row {row} (no prior item.started)",
                location))

    for iid, row in started.items():
        if iid not in completed:
            findings.append(LintError("A7",
                f"unmatched item.started for item.id={iid!r} at row {row} (no item.completed)",
                location))
        else:
            crow = completed[iid]
            srow = started[iid]
            if crow <= srow:
                findings.append(LintError("A7",
                    f"item.completed (row {crow}) precedes or equals item.started (row {srow}) for id={iid!r}",
                    location))
    return findings




def check_b1(sidecar: dict[str, Any] | None, events: list[dict[str, Any]] | None,
             verdict: dict[str, Any] | None, location: str = "<sidecar/jsonl>") -> list[LintError]:
    if sidecar is None or events is None:
        return []
    side_tid = _safe_get(sidecar, "stream", "jsonl_thread_id")
    v_status = (_safe_get(verdict, "verdict_status")
                if verdict is not None else None)
    if v_status == "AUDIT_FAILED":
        return []
    jsonl_tid = None
    for ev in events:
        if ev.get("type") == "thread.started":
            jsonl_tid = ev.get("thread_id")
            break
    if side_tid is None or jsonl_tid is None:
        return [LintError("B1",
            f"missing thread_id (sidecar={side_tid!r}, jsonl={jsonl_tid!r})",
            location)]
    if side_tid != jsonl_tid:
        return [LintError("B1",
            f"sidecar.stream.jsonl_thread_id={side_tid!r} != JSONL.thread.started.thread_id={jsonl_tid!r}",
            location)]
    return []


def check_b2(entry: dict[str, Any] | None, sidecar: dict[str, Any] | None,
             repo_root: Path, location: str = "<entry/sidecar>") -> list[LintError]:
    if entry is None or sidecar is None:
        return []
    findings: list[LintError] = []
    entry_sha = entry.get("deliverable_sha")
    deliv_path = entry.get("deliverable_path")
    primaries = _safe_get(sidecar, "prompt", "bundle", "primary_deliverables") or []
    side_sha = None
    for p in primaries:
        if isinstance(p, dict) and p.get("path") == deliv_path:
            side_sha = p.get("sha")
            break
    if side_sha is None:
        return [LintError("B2",
            f"sidecar.prompt.bundle.primary_deliverables has no entry for {deliv_path!r}",
            location)]
    if entry_sha != side_sha:
        findings.append(LintError("B2",
            f"entry.deliverable_sha={entry_sha!r} != sidecar primary[{deliv_path!r}].sha={side_sha!r}",
            location))
    if isinstance(deliv_path, str):
        disk_path = repo_root / deliv_path
        if disk_path.exists():
            disk_sha = _sha256_file(disk_path)
            if disk_sha is not None and disk_sha != entry_sha:
                findings.append(LintError("B2",
                    f"current_file_SHA256({deliv_path!r})={disk_sha!r} != entry.deliverable_sha={entry_sha!r}",
                    location))
    return findings


def compute_bundle_manifest(primary: list[dict[str, Any]],
                            supporting: list[dict[str, Any]],
                            template_path: str,
                            template_sha: str) -> tuple[str, str]:
    lines: list[tuple[str, str, str]] = []
    for p in primary:
        if isinstance(p, dict) and "path" in p and "sha" in p:
            lines.append(("primary", str(p["path"]), str(p["sha"])))
    for p in supporting:
        if isinstance(p, dict) and "path" in p and "sha" in p:
            lines.append(("supporting", str(p["path"]), str(p["sha"])))
    lines.append(("template", template_path, template_sha))
    lines.sort(key=lambda t: (t[0], t[1]))
    text = "".join(f"{role}:{path}:{sha}\n" for role, path, sha in lines)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return text, sha


def check_b3(sidecar: dict[str, Any] | None, repo_root: Path,
             location: str = "<sidecar>") -> list[LintError]:
    if sidecar is None:
        return []
    bundle = _safe_get(sidecar, "prompt", "bundle")
    if not isinstance(bundle, dict):
        return []
    declared_sha = bundle.get("bundle_manifest_sha")
    primary = bundle.get("primary_deliverables") or []
    supporting = bundle.get("supporting_context") or []
    template_path = _safe_get(sidecar, "prompt", "audit_template_path") or AUDIT_TEMPLATE_PATH
    template_sha = _safe_get(sidecar, "prompt", "audit_template_sha")
    if template_sha is None:
        return [LintError("B3",
            "sidecar.prompt.audit_template_sha missing", location)]

    _, sha_from_declared = compute_bundle_manifest(primary, supporting, template_path, template_sha)
    findings: list[LintError] = []
    if declared_sha != sha_from_declared:
        findings.append(LintError("B3",
            f"declared bundle_manifest_sha={declared_sha!r} disagrees with manifest of declared file SHAs (computed={sha_from_declared!r})",
            location))

    if not (repo_root / ".git").exists():
        return findings

    live_primary: list[dict[str, Any]] = []
    live_supporting: list[dict[str, Any]] = []
    missing_bundle_files: list[str] = []
    for role, items, sink in (("primary", primary, live_primary), ("supporting", supporting, live_supporting)):
        for p in items:
            if not isinstance(p, dict):
                continue
            path = p.get("path")
            if not isinstance(path, str):
                continue
            disk_path = repo_root / path
            if disk_path.exists():
                disk_sha = _sha256_file(disk_path)
                sink.append({"path": path, "sha": disk_sha or p.get("sha")})
            else:
                missing_bundle_files.append(f"{role}:{path}")
    template_disk = repo_root / template_path
    if template_disk.exists():
        live_template_sha = _sha256_file(template_disk) or template_sha
    else:
        missing_bundle_files.append(f"template:{template_path}")
        live_template_sha = template_sha

    if missing_bundle_files:
        findings.append(LintError("B3",
            f"bundle file(s) missing on disk; cannot verify live manifest: "
            f"{missing_bundle_files} — treat as stale/unverifiable",
            location))
        return findings

    _, sha_live = compute_bundle_manifest(live_primary, live_supporting, template_path, live_template_sha)
    if declared_sha != sha_live:
        findings.append(LintError("B3",
            f"declared bundle_manifest_sha={declared_sha!r} disagrees with live bundle (computed={sha_live!r}) — bundle file changed since audit",
            location))
    return findings


def check_b4(sidecar: dict[str, Any] | None, repo_root: Path,
             location: str = "<sidecar>") -> list[LintError]:
    if sidecar is None:
        return []
    git_sha = _safe_get(sidecar, "runner", "git_sha")
    if not isinstance(git_sha, str):
        return []
    if not (
        (repo_root / ".git").exists()
        or (repo_root / "scripts" / "check_audit_artifact_consistency.py").is_file()
    ):
        return []
    inside = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True, timeout=10,
    )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return []
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), "cat-file", "-e", f"{git_sha}^{{commit}}"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return [LintError("B4",
                f"runner.git_sha={git_sha!r} does not resolve to a real commit",
                location)]
    except (subprocess.SubprocessError, OSError) as e:
        return [LintError("B4",
            f"git resolve failed for {git_sha!r}: {e}", location)]
    return []


def check_b5(sidecar: dict[str, Any] | None,
             location: str = "<sidecar>") -> list[LintError]:
    if sidecar is None:
        return []
    timing = sidecar.get("timing") or {}
    started = timing.get("started_at")
    ended = timing.get("ended_at")
    duration_raw = timing.get("duration_seconds")
    if not (isinstance(started, str) and isinstance(ended, str)):
        return []
    try:
        duration = float(duration_raw)
    except (TypeError, ValueError):
        return [LintError("B5",
            f"duration_seconds not numeric: {duration_raw!r}", location)]
    if not (RFC3339_MS_RE.match(started) and RFC3339_MS_RE.match(ended)):
        return []
    from datetime import datetime, timezone
    fmt = "%Y-%m-%dT%H:%M:%S.%fZ"
    try:
        dt_s = datetime.strptime(started, fmt).replace(tzinfo=timezone.utc)
        dt_e = datetime.strptime(ended, fmt).replace(tzinfo=timezone.utc)
    except ValueError:
        return []
    delta = (dt_e - dt_s).total_seconds()
    if abs(delta - duration) > 1.0:
        return [LintError("B5",
            f"timing arithmetic: ended_at - started_at = {delta:.3f}s, duration_seconds = {duration:.3f}s (±1s tolerance exceeded)",
            location)]
    return []


def check_b6(sidecar: dict[str, Any] | None, verdict: dict[str, Any] | None,
             location: str = "<sidecar/verdict>") -> list[LintError]:
    if sidecar is None:
        return []
    exit_code = _safe_get(sidecar, "process", "exit_code")
    if not isinstance(exit_code, int):
        return []
    v_status = _safe_get(verdict, "verdict_status") if verdict else None
    if exit_code != 0 and v_status != "AUDIT_FAILED":
        return [LintError("B6",
            f"process.exit_code={exit_code} non-zero with verdict_status={v_status!r} (only AUDIT_FAILED permits non-zero exit)",
            location)]
    if exit_code == 0 and v_status == "AUDIT_FAILED":
        pass
    return []


def check_b7(entry: dict[str, Any] | None, sidecar: dict[str, Any] | None,
             entry_path: Path | None, sidecar_path: Path | None,
             jsonl_path: Path | None, verdict_path: Path | None,
             mode: str, location: str = "<artifacts>",
             repo_root: Path | None = None,
             verdict: dict[str, Any] | None = None) -> list[LintError]:
    if entry is None or sidecar is None:
        return []
    findings: list[LintError] = []
    entry_run_id = entry.get("run_id")
    side_run_id = sidecar.get("run_id")
    if entry_run_id != side_run_id:
        findings.append(LintError("B7",
            f"entry.run_id={entry_run_id!r} != sidecar.run_id={side_run_id!r}",
            location))
    if verdict is not None:
        v_run_id = verdict.get("run_id")
        if v_run_id is not None and v_run_id != side_run_id:
            findings.append(LintError("B7",
                f"verdict.run_id={v_run_id!r} != sidecar.run_id={side_run_id!r} "
                f"(swap-one-verdict-file forgery seam — verdict file was renamed "
                f"into <run_id>.verdict.yaml but internal run_id belongs to a "
                f"different run)",
                location))

    canonical = side_run_id if isinstance(side_run_id, str) else entry_run_id
    if not isinstance(canonical, str):
        return findings

    files_to_check: list[tuple[Path, str, str]] = []
    if sidecar_path is not None:
        files_to_check.append((sidecar_path, ".meta.json", "sidecar"))
    if jsonl_path is not None:
        files_to_check.append((jsonl_path, ".jsonl", "jsonl"))
    if verdict_path is not None:
        files_to_check.append((verdict_path, ".verdict.yaml", "verdict"))
    if mode == "proposal" and entry_path is not None:
        files_to_check.append((entry_path, ".audit_artifact_entry.json", "entry"))

    for path, ext, role in files_to_check:
        bare = _bare_run_id_from_basename(path.name, ext)
        if bare is None:
            findings.append(LintError("B7",
                f"{role} file {path.name!r} does not end with {ext!r}",
                location))
        elif bare != canonical:
            findings.append(LintError("B7",
                f"{role} file basename stem={bare!r} != canonical run_id={canonical!r}",
                location))

    artifact_paths = entry.get("artifact_paths") if isinstance(entry, dict) else None
    cli_loaded_paths = {
        "jsonl": jsonl_path,
        "sidecar": sidecar_path,
        "verdict": verdict_path,
    }
    if isinstance(artifact_paths, dict):
        for key, ext in (("jsonl", ".jsonl"),
                         ("sidecar", ".meta.json"),
                         ("verdict", ".verdict.yaml")):
            recorded = artifact_paths.get(key)
            if not isinstance(recorded, str) or not recorded:
                continue
            recorded_basename = recorded.rsplit("/", 1)[-1]
            bare = _bare_run_id_from_basename(recorded_basename, ext)
            if bare is None:
                findings.append(LintError("B7",
                    f"entry.artifact_paths.{key}={recorded!r} basename does not end with {ext!r}",
                    location))
                continue
            if bare != canonical:
                findings.append(LintError("B7",
                    f"entry.artifact_paths.{key}={recorded!r} basename stem={bare!r} "
                    f"!= canonical run_id={canonical!r} (artifact-paths forgery seam)",
                    location))
                continue
            if repo_root is not None:
                resolved = (repo_root / recorded).resolve()
                if not resolved.exists():
                    findings.append(LintError("B7",
                        f"entry.artifact_paths.{key}={recorded!r} resolves to "
                        f"{resolved} which does not exist on disk — recorded "
                        f"path is the contract orchestrator follows post-merge",
                        location))
                    continue
                cli_path = cli_loaded_paths.get(key)
                if cli_path is not None and cli_path.exists():
                    cli_resolved = cli_path.resolve()
                    if resolved != cli_resolved and not resolved.samefile(cli_resolved):
                        findings.append(LintError("B7",
                            f"entry.artifact_paths.{key}={recorded!r} resolves to "
                            f"{resolved} but CLI loaded {cli_resolved} — declared "
                            f"path is the evidence the orchestrator will verify; "
                            f"loading from a different location masks divergence",
                            location))
    return findings


def check_b8(entry: dict[str, Any] | None, mode: str,
             location: str = "<entry>") -> list[LintError]:
    if entry is None or mode != "persisted":
        return []
    ack = entry.get("acknowledgement")
    if not isinstance(ack, dict):
        return []
    verified_at = _safe_get(entry, "verdict", "verified_at")
    ack_at = ack.get("acknowledged_at")
    if verified_at != ack_at:
        return [LintError("B8",
            f"verified_at={verified_at!r} != acknowledgement.acknowledged_at={ack_at!r} (must be same instant by D3 construction)",
            location)]
    return []


def check_b9(entry: dict[str, Any] | None, sidecar: dict[str, Any] | None,
             location: str = "<entry/sidecar>") -> list[LintError]:
    if entry is None or sidecar is None:
        return []
    if "bundle_id" not in entry:
        return []
    entry_bid = entry.get("bundle_id")
    side_bid = _safe_get(sidecar, "prompt", "bundle", "bundle_id")
    if entry_bid != side_bid:
        return [LintError("B9",
            f"entry.bundle_id={entry_bid!r} != sidecar.prompt.bundle.bundle_id={side_bid!r}",
            location)]
    return []


def check_b10(entry: dict[str, Any] | None, verdict: dict[str, Any] | None,
              mode: str, location: str = "<entry/verdict>") -> list[LintError]:
    if entry is None or verdict is None or mode != "persisted":
        return []
    ack = entry.get("acknowledgement")
    if not isinstance(ack, dict):
        return []
    declared = ack.get("finding_ids")
    if not isinstance(declared, list):
        return [LintError("B10",
            f"acknowledgement.finding_ids must be array (got {type(declared).__name__})",
            location)]
    if len(declared) == 0:
        return [LintError("B10",
            "acknowledgement.finding_ids must be non-empty", location)]
    findings_list = verdict.get("findings") or []
    real_ids = {f.get("id") for f in findings_list if isinstance(f, dict)}
    declared_set = set(declared)
    out: list[LintError] = []
    missing_in_real = declared_set - real_ids
    if missing_in_real:
        out.append(LintError("B10",
            f"acknowledgement.finding_ids contains unknown ids {sorted(missing_in_real)} (not in verdict.findings[].id)",
            location))
    missing_in_declared = real_ids - declared_set
    if missing_in_declared:
        out.append(LintError("B10",
            f"acknowledgement.finding_ids missing full coverage: {sorted(missing_in_declared)} not acknowledged",
            location))
    return out




def check_c1(entry: dict[str, Any] | None, verdict: dict[str, Any] | None,
             location: str = "<entry/verdict>") -> list[LintError]:
    if entry is None or verdict is None:
        return []
    ev = entry.get("verdict") or {}
    findings: list[LintError] = []

    pairs = [
        ("status", "verdict_status"),
        ("round", "round"),
        ("target_rounds", "target_rounds"),
        ("finding_counts", "finding_counts"),
        ("failure_reason", "failure_reason"),
    ]
    for entry_key, vfile_key in pairs:
        ev_val = ev.get(entry_key)
        vf_val = verdict.get(vfile_key)
        if entry_key == "failure_reason":
            if (ev_val is None) != (vf_val is None):
                findings.append(LintError("C1",
                    f"failure_reason presence drift: entry={ev_val!r}, verdict_file={vf_val!r}",
                    location))
            elif ev_val is not None and ev_val != vf_val:
                findings.append(LintError("C1",
                    f"failure_reason drift: entry={ev_val!r}, verdict_file={vf_val!r}",
                    location))
            continue
        if ev_val != vf_val:
            findings.append(LintError("C1",
                f"{entry_key} drift: entry={ev_val!r}, verdict_file={vf_val!r} (verdict file wins)",
                location))
    return findings


def check_c2(entry: dict[str, Any] | None, sidecar: dict[str, Any] | None,
             location: str = "<entry/sidecar>") -> list[LintError]:
    if entry is None or sidecar is None:
        return []
    e_sha = entry.get("bundle_manifest_sha")
    s_sha = _safe_get(sidecar, "prompt", "bundle", "bundle_manifest_sha")
    if e_sha != s_sha:
        return [LintError("C2",
            f"entry.bundle_manifest_sha={e_sha!r} != sidecar.bundle_manifest_sha={s_sha!r}",
            location)]
    return []


def check_c3(new_entry: dict[str, Any] | None, prior_entry: dict[str, Any] | None,
             location: str = "<entry/prior>") -> list[LintError]:
    if new_entry is None or prior_entry is None:
        return []
    findings: list[LintError] = []
    copied_fields = ("stage", "agent", "deliverable_path", "deliverable_sha",
                     "run_id", "bundle_manifest_sha", "artifact_paths")
    for f in copied_fields:
        if new_entry.get(f) != prior_entry.get(f):
            findings.append(LintError("C3",
                f"ack entry must copy {f} byte-for-byte: prior={prior_entry.get(f)!r}, new={new_entry.get(f)!r}",
                location))
    new_v = new_entry.get("verdict") or {}
    prior_v = prior_entry.get("verdict") or {}
    inner_fields = ("status", "round", "target_rounds", "finding_counts", "failure_reason")
    for f in inner_fields:
        if new_v.get(f) != prior_v.get(f):
            findings.append(LintError("C3",
                f"ack entry must copy verdict.{f} byte-for-byte: prior={prior_v.get(f)!r}, new={new_v.get(f)!r}",
                location))
    if (new_v.get("verified_at") is not None and
        new_v.get("verified_at") == prior_v.get("verified_at")):
        findings.append(LintError("C3",
            f"ack entry verified_at={new_v.get('verified_at')!r} must be freshly set (>= prior + 1ms via D3); equals prior",
            location))
    return findings


def check_c4(entry: dict[str, Any] | None, sidecar: dict[str, Any] | None,
             location: str = "<entry/sidecar>") -> list[LintError]:
    if entry is None or sidecar is None:
        return []
    findings: list[LintError] = []
    entry_sha = entry.get("deliverable_sha")
    deliv_path = entry.get("deliverable_path")
    primaries = _safe_get(sidecar, "prompt", "bundle", "primary_deliverables") or []
    side_sha = None
    for p in primaries:
        if isinstance(p, dict) and p.get("path") == deliv_path:
            side_sha = p.get("sha")
            break
    if side_sha is None:
        findings.append(LintError("C4",
            f"sidecar.prompt.bundle.primary_deliverables has no entry for {deliv_path!r}",
            location))
    elif entry_sha != side_sha:
        findings.append(LintError("C4",
            f"entry.deliverable_sha={entry_sha!r} != sidecar primary[{deliv_path!r}].sha={side_sha!r}",
            location))
    return findings




def check_d1(passport_audit_artifacts: list[dict[str, Any]] | None,
             location: str = "<passport>") -> list[LintError]:
    if not passport_audit_artifacts:
        return []
    findings: list[LintError] = []
    seen: dict[tuple, list[str]] = {}
    for entry in passport_audit_artifacts:
        if not isinstance(entry, dict):
            continue
        key = (entry.get("stage"), entry.get("agent"),
               entry.get("deliverable_sha"), entry.get("run_id"))
        va = _safe_get(entry, "verdict", "verified_at")
        if va is None:
            continue
        seen.setdefault(key, []).append(va)
    for key, vas in seen.items():
        if len(vas) != len(set(vas)):
            findings.append(LintError("D1",
                f"duplicate verified_at in (stage,agent,sha,run_id)={key}: {vas} — D3 monotonic helper should prevent this",
                location))
    return findings


def check_d2(proposals: list[dict[str, Any]] | None,
             location: str = "<output-dir>") -> list[LintError]:
    if not proposals:
        return []
    findings: list[LintError] = []
    by_started: dict[str, list[str]] = {}
    for p in proposals:
        st = _safe_get(p, "sidecar", "timing", "started_at")
        rid = _safe_get(p, "entry", "run_id")
        if not isinstance(st, str) or not isinstance(rid, str):
            continue
        by_started.setdefault(st, []).append(rid)
    for st, rids in by_started.items():
        if len(rids) > 1:
            findings.append(LintError("D2",
                f"proposals share started_at={st!r}: {sorted(rids)} — falling back to run_id lex-max tie-breaker",
                location))
    return findings


def check_d3(passport_audit_artifacts: list[dict[str, Any]] | None,
             location: str = "<passport>") -> list[LintError]:
    if not passport_audit_artifacts:
        return []
    findings: list[LintError] = []
    seen: list[str] = []
    for idx, entry in enumerate(passport_audit_artifacts):
        if not isinstance(entry, dict):
            continue
        va = _safe_get(entry, "verdict", "verified_at")
        if not isinstance(va, str):
            continue
        for prior_idx, prior_va in enumerate(seen):
            if va <= prior_va:
                findings.append(LintError("D3",
                    f"audit_artifact[{idx}].verified_at={va!r} not > audit_artifact[{prior_idx}].verified_at={prior_va!r}",
                    location))
                break
        seen.append(va)
    return findings


def check_d4(persisted_round: int | None, proposal_round: int | None,
             location: str = "<entry>") -> list[LintError]:
    if persisted_round is None or proposal_round is None:
        return []
    if proposal_round > persisted_round:
        return [LintError("D4",
            f"unmerged proposal round={proposal_round} supersedes persisted round={persisted_round} "
            f"— orchestrator must preempt Path A and run Path B with supersession_required=true",
            location)]
    return []




def check_e1_e2_e6(passport_audit_artifacts: list[dict[str, Any]] | None,
                   location: str = "<passport>") -> list[LintError]:
    if not passport_audit_artifacts:
        return []
    findings: list[LintError] = []
    for idx, entry in enumerate(passport_audit_artifacts):
        if not isinstance(entry, dict):
            findings.append(LintError("E1/E2/E6",
                f"audit_artifact[{idx}] is not an object (type={type(entry).__name__})",
                location))
            continue
        verdict = entry.get("verdict") or {}
        if "verified_at" not in verdict:
            findings.append(LintError("E1/E2/E6",
                f"audit_artifact[{idx}].verdict missing verified_at — non-orchestrator writer suspected",
                location))
        if "verified_by" not in verdict:
            findings.append(LintError("E1/E2/E6",
                f"audit_artifact[{idx}].verdict missing verified_by — non-orchestrator writer suspected",
                location))
        elif verdict.get("verified_by") != "pipeline_orchestrator_agent":
            findings.append(LintError("E1/E2/E6",
                f"audit_artifact[{idx}].verdict.verified_by={verdict.get('verified_by')!r} not 'pipeline_orchestrator_agent'",
                location))
        if verdict.get("status") == "AUDIT_FAILED":
            findings.append(LintError("E5",
                f"audit_artifact[{idx}].verdict.status='AUDIT_FAILED' is forbidden in "
                f"passport audit_artifact[] (§3.2: AUDIT_FAILED is proposal-arm only; "
                f"persisted ledger never carries failed-audit entries)",
                location))
    return findings


def check_e3_e4(entry: dict[str, Any] | None, mode: str,
                location: str = "<entry>") -> list[LintError]:
    if entry is None or mode != "proposal":
        return []
    findings: list[LintError] = []
    verdict = entry.get("verdict") or {}
    if "verified_at" in verdict:
        findings.append(LintError("E3/E4",
            "proposal entry carries verdict.verified_at (Pattern C3 attack surface)",
            location))
    if "verified_by" in verdict:
        findings.append(LintError("E3/E4",
            "proposal entry carries verdict.verified_by (Pattern C3 attack surface)",
            location))
    return findings


def check_e5(entry: dict[str, Any] | None, mode: str,
             location: str = "<entry>") -> list[LintError]:
    if entry is None or mode != "persisted":
        return []
    status = _safe_get(entry, "verdict", "status")
    if status == "AUDIT_FAILED":
        return [LintError("E5",
            "persisted entry MUST NOT carry status=AUDIT_FAILED (proposal-arm only)",
            location)]
    return []


def check_e7(entry: dict[str, Any] | None, location: str = "<entry>") -> list[LintError]:
    if entry is None:
        return []
    if "acknowledgement" not in entry:
        return []
    status = _safe_get(entry, "verdict", "status")
    if status != "MATERIAL":
        return [LintError("E7",
            f"ack entry must keep verdict.status='MATERIAL'; got {status!r} (no synthetic MATERIAL_ACKNOWLEDGED)",
            location)]
    return []




def check_f1(run_id: Any, location: str = "<entry>") -> list[LintError]:
    if not isinstance(run_id, str):
        return [LintError("F1",
            f"run_id missing or not string (got {type(run_id).__name__})",
            location)]
    if not RUN_ID_RE.match(run_id):
        return [LintError("F1",
            f"run_id={run_id!r} does not match {RUN_ID_RE.pattern}",
            location)]
    return []


def check_f2(jsonl_path: Path | None, sidecar_path: Path | None,
             verdict_path: Path | None, entry_path: Path | None,
             mode: str, location: str = "<artifacts>") -> list[LintError]:
    findings: list[LintError] = []
    expectations: list[tuple[Path | None, str, str]] = [
        (jsonl_path, ".jsonl", "jsonl"),
        (sidecar_path, ".meta.json", "sidecar"),
        (verdict_path, ".verdict.yaml", "verdict"),
    ]
    if mode == "proposal":
        expectations.append((entry_path, ".audit_artifact_entry.json", "entry"))

    for path, ext, role in expectations:
        if path is None:
            continue
        if not path.name.endswith(ext):
            findings.append(LintError("F2",
                f"{role} file {path.name!r} does not end with {ext!r}",
                location))
            continue
        bare = path.name[: -len(ext)]
        if not RUN_ID_RE.match(bare):
            findings.append(LintError("F2",
                f"{role} file basename stem={bare!r} not bare run_id (no stage/agent prefix allowed)",
                location))
    return findings


def check_f3(sidecar: dict[str, Any] | None, sidecar_path: Path | None,
             location: str = "<sidecar>") -> list[LintError]:
    if sidecar is None or sidecar_path is None:
        return []
    side_run_id = sidecar.get("run_id")
    bare = _bare_run_id_from_basename(sidecar_path.name, ".meta.json")
    if bare is None:
        return [LintError("F3",
            f"sidecar file {sidecar_path.name!r} does not end with .meta.json",
            location)]
    if side_run_id != bare:
        return [LintError("F3",
            f"sidecar.run_id={side_run_id!r} != file basename stem={bare!r}",
            location)]
    return []




def run_checks(ctx: LintContext) -> list[LintError]:
    findings: list[LintError] = []
    mode = ctx.mode

    if mode == "jsonl-stream":
        findings.extend(check_a7(ctx.jsonl_events, location=str(ctx.jsonl_path or "<jsonl>")))
        return findings

    entry_loc = str(ctx.entry_path or "<entry>")
    verdict_loc = str(ctx.verdict_path or "<verdict>")
    sidecar_loc = str(ctx.sidecar_path or "<sidecar>")

    findings.extend(check_a1(ctx.entry, ctx.verdict, location=entry_loc))
    findings.extend(check_a2(ctx.entry, ctx.verdict, location=entry_loc))
    findings.extend(check_a3(ctx.entry, ctx.verdict, location=entry_loc))
    findings.extend(check_a4(ctx.entry, mode, location=entry_loc))
    findings.extend(check_a5(ctx.verdict, location=verdict_loc))
    findings.extend(check_a6(ctx.verdict, location=verdict_loc))
    if ctx.jsonl_events is not None:
        v_status_for_a7 = (ctx.verdict or {}).get("verdict_status")
        if v_status_for_a7 != "AUDIT_FAILED":
            findings.extend(check_a7(ctx.jsonl_events, location=str(ctx.jsonl_path or "<jsonl>")))
        v_status = (ctx.verdict or {}).get("verdict_status")
        if v_status != "AUDIT_FAILED":
            module = _load_parse_audit_verdict()
            ParseError = module.ParseError
            try:
                module.validate_stream_shape(ctx.jsonl_events)
            except ParseError as e:
                findings.append(LintError(
                    "L2-3/L2-4",
                    f"jsonl stream-shape rejected: {e} — non-AUDIT_FAILED "
                    f"verdict requires a complete stream (thread.started → "
                    f"turn.started → … → turn.completed with valid usage)",
                    str(ctx.jsonl_path or "<jsonl>"),
                ))
            else:
                try:
                    verdict_text = module.extract_verdict_text(ctx.jsonl_events)
                except ParseError as e:
                    findings.append(LintError(
                        "L2-4",
                        f"verdict text extraction failed: {e} — non-AUDIT_FAILED "
                        f"bundle requires a parseable agent_message in the JSONL",
                        str(ctx.jsonl_path or "<jsonl>"),
                    ))
                else:
                    try:
                        module.parse_section6(verdict_text, current_round=None)
                    except ParseError as e:
                        findings.append(LintError(
                            "L2-4",
                            f"verdict text Section 6 parse failed: {e} — "
                            f"agent_message did not contain a parseable "
                            f"audit-template Section 6 verdict block",
                            str(ctx.jsonl_path or "<jsonl>"),
                        ))

    is_audit_failed = (ctx.verdict or {}).get("verdict_status") == "AUDIT_FAILED"

    findings.extend(check_b1(ctx.sidecar, ctx.jsonl_events, ctx.verdict, location=sidecar_loc))
    if not is_audit_failed:
        findings.extend(check_b2(ctx.entry, ctx.sidecar, ctx.repo_root, location=entry_loc))
        findings.extend(check_b3(ctx.sidecar, ctx.repo_root, location=sidecar_loc))
        findings.extend(check_b4(ctx.sidecar, ctx.repo_root, location=sidecar_loc))
        findings.extend(check_b5(ctx.sidecar, location=sidecar_loc))
    findings.extend(check_b6(ctx.sidecar, ctx.verdict, location=sidecar_loc))
    if not is_audit_failed:
        findings.extend(check_b7(ctx.entry, ctx.sidecar, ctx.entry_path, ctx.sidecar_path,
                                  ctx.jsonl_path, ctx.verdict_path, mode, location=entry_loc,
                                  repo_root=ctx.repo_root, verdict=ctx.verdict))
    findings.extend(check_b8(ctx.entry, mode, location=entry_loc))
    findings.extend(check_b9(ctx.entry, ctx.sidecar, location=entry_loc))
    findings.extend(check_b10(ctx.entry, ctx.verdict, mode, location=entry_loc))

    findings.extend(check_c1(ctx.entry, ctx.verdict, location=entry_loc))
    findings.extend(check_c2(ctx.entry, ctx.sidecar, location=entry_loc))
    if mode == "persisted" and ctx.passport_audit_artifacts is not None and ctx.entry is not None:
        if "acknowledgement" in ctx.entry:
            prior = _find_latest_material_entry_for_ack(
                ctx.passport_audit_artifacts, ctx.entry)
            if prior is None:
                findings.append(LintError(
                    "C3",
                    f"acknowledgement entry has no prior MATERIAL entry to copy "
                    f"from: no passport entry matches "
                    f"(stage={ctx.entry.get('stage')!r}, "
                    f"agent={ctx.entry.get('agent')!r}, "
                    f"deliverable_sha={ctx.entry.get('deliverable_sha')!r}, "
                    f"run_id={ctx.entry.get('run_id')!r}) — §5.4 ack mechanism "
                    f"requires the prior MATERIAL entry to exist before append",
                    entry_loc,
                ))
            else:
                findings.extend(check_c3(ctx.entry, prior, location=entry_loc))
    findings.extend(check_c4(ctx.entry, ctx.sidecar, location=entry_loc))

    if ctx.passport_audit_artifacts is not None:
        findings.extend(check_d1(ctx.passport_audit_artifacts, location=str(ctx.passport_path or "<passport>")))
        findings.extend(check_d3(ctx.passport_audit_artifacts, location=str(ctx.passport_path or "<passport>")))
        findings.extend(check_e1_e2_e6(ctx.passport_audit_artifacts, location=str(ctx.passport_path or "<passport>")))

    if mode == "persisted" and ctx.output_dir is not None and ctx.output_dir.is_dir() and ctx.entry is not None:
        proposals = _scan_unmerged_proposals(ctx.output_dir, ctx.entry,
                                              exclude_path=ctx.entry_path)
        if proposals:
            findings.extend(check_d2(proposals, location=str(ctx.output_dir)))
            persisted_round = _safe_get(ctx.entry, "verdict", "round")
            for p in proposals:
                proposal_round = _safe_get(p, "entry", "verdict", "round")
                findings.extend(check_d4(
                    persisted_round if isinstance(persisted_round, int) else None,
                    proposal_round if isinstance(proposal_round, int) else None,
                    location=str(p.get("entry_path") or "<proposal-entry>"),
                ))

    findings.extend(check_e3_e4(ctx.entry, mode, location=entry_loc))
    findings.extend(check_e5(ctx.entry, mode, location=entry_loc))
    findings.extend(check_e7(ctx.entry, location=entry_loc))

    if ctx.entry is not None:
        findings.extend(check_f1(ctx.entry.get("run_id"), location=entry_loc))
    findings.extend(check_f2(ctx.jsonl_path, ctx.sidecar_path, ctx.verdict_path,
                              ctx.entry_path, mode, location=entry_loc))
    findings.extend(check_f3(ctx.sidecar, ctx.sidecar_path, location=sidecar_loc))

    return findings


def _find_latest_material_entry_for_ack(
    artifacts: list[dict[str, Any]], ack_entry: dict[str, Any]
) -> dict[str, Any] | None:
    key = (ack_entry.get("stage"), ack_entry.get("agent"),
           ack_entry.get("deliverable_sha"), ack_entry.get("run_id"))
    candidates = []
    for e in artifacts:
        if not isinstance(e, dict):
            continue
        if "acknowledgement" in e:
            continue
        if (e.get("stage"), e.get("agent"), e.get("deliverable_sha"),
                e.get("run_id")) != key:
            continue
        if _safe_get(e, "verdict", "status") != "MATERIAL":
            continue
        candidates.append(e)
    if not candidates:
        return None
    return max(candidates, key=lambda e: _safe_get(e, "verdict", "verified_at") or "")


def _scan_unmerged_proposals(
    output_dir: Path, persisted_entry: dict[str, Any],
    exclude_path: Path | None = None,
) -> list[dict[str, Any]]:
    key = (persisted_entry.get("stage"), persisted_entry.get("agent"),
           persisted_entry.get("deliverable_sha"))
    proposals: list[dict[str, Any]] = []
    try:
        candidates = sorted(output_dir.glob("*.audit_artifact_entry.json"))
    except OSError:
        return proposals
    exclude_resolved = exclude_path.resolve() if exclude_path is not None else None
    for entry_path in candidates:
        if exclude_resolved is not None:
            try:
                if entry_path.resolve() == exclude_resolved:
                    continue
            except OSError:
                pass
        try:
            entry_data = json.loads(entry_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(entry_data, dict):
            continue
        verdict = entry_data.get("verdict") or {}
        if "verified_at" in verdict or "verified_by" in verdict:
            continue
        if (entry_data.get("stage"), entry_data.get("agent"),
                entry_data.get("deliverable_sha")) != key:
            continue
        sidecar_path = entry_path.parent / entry_path.name.replace(
            ".audit_artifact_entry.json", ".meta.json")
        sidecar_data: dict[str, Any] = {}
        if sidecar_path.exists():
            try:
                sidecar_data = _load_yaml_or_json(sidecar_path)
                if not isinstance(sidecar_data, dict):
                    sidecar_data = {}
            except Exception:
                sidecar_data = {}
        proposals.append({
            "entry": entry_data,
            "sidecar": sidecar_data,
            "entry_path": entry_path,
        })
    return proposals




def validate_against_schema(doc: Any, schema_path: Path) -> list[LintError]:
    try:
        from jsonschema import Draft202012Validator
        with schema_path.open("r", encoding="utf-8") as f:
            schema = json.load(f)
        validator = Draft202012Validator(
            schema, format_checker=Draft202012Validator.FORMAT_CHECKER
        )
        out: list[LintError] = []
        for err in validator.iter_errors(doc):
            out.append(LintError("SCHEMA",
                f"{err.message} (path={list(err.absolute_path)})",
                str(schema_path.name)))
        return out
    except Exception as e:  # pragma: no cover
        return [LintError("SCHEMA", f"validator error: {e}", str(schema_path.name))]




def run_example_harness(repo_root: Path) -> list[LintError]:
    findings: list[LintError] = []
    design_dir = repo_root / "docs/design"
    if not design_dir.exists():
        return [LintError("F4", f"docs/design not found at {design_dir}", str(design_dir))]

    fence_re = re.compile(r"^```(\w+)?\s*$")
    for md_path in sorted(design_dir.glob("*.md")):
        try:
            text = md_path.read_text(encoding="utf-8")
        except OSError as e:
            findings.append(LintError("F4", f"cannot read: {e}", str(md_path)))
            continue
        lines = text.splitlines()
        in_fence = False
        fence_lang = None
        fence_start = 0
        buffer: list[str] = []
        for lineno, line in enumerate(lines, start=1):
            m = fence_re.match(line)
            if m:
                if not in_fence:
                    in_fence = True
                    fence_lang = (m.group(1) or "").lower()
                    fence_start = lineno
                    buffer = []
                else:
                    block = "\n".join(buffer)
                    findings.extend(_classify_and_validate_block(
                        block, fence_lang, md_path, fence_start))
                    in_fence = False
                    fence_lang = None
                    buffer = []
            elif in_fence:
                buffer.append(line)
    return findings


def _classify_and_validate_block(
    block: str, lang: str | None, md_path: Path, fence_start: int
) -> list[LintError]:
    out: list[LintError] = []
    location = f"{md_path}:{fence_start}"
    stripped = block.strip()
    if not stripped:
        return []

    looks_like_jsonl = (
        ("\n" in stripped) and all(
            s.strip().startswith("{") for s in stripped.splitlines() if s.strip()
        )
    )
    if looks_like_jsonl and ('"type":"thread.started"' in stripped or
                             '"type":"turn.started"' in stripped or
                             '"type":"item.completed"' in stripped):
        try:
            with JSONL_SCHEMA_PATH.open("r", encoding="utf-8") as fh:
                jsonl_schema = json.load(fh)
            from jsonschema import Draft202012Validator
            validator = Draft202012Validator(
                jsonl_schema, format_checker=Draft202012Validator.FORMAT_CHECKER
            )
            for ln_idx, line in enumerate(stripped.splitlines(), start=fence_start + 1):
                line = line.strip()
                if not line:
                    continue
                if "..." in line:
                    out.append(LintError("F4",
                        f"schematic JSONL line contains '...' placeholder (skipped from validation)",
                        f"{md_path}:{ln_idx}",
                        severity="info"))
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as e:
                    out.append(LintError("F4",
                        f"invalid JSON in fenced JSONL: {e}",
                        f"{md_path}:{ln_idx}"))
                    continue
                for err in validator.iter_errors(row):
                    out.append(LintError("F4",
                        f"jsonl row drift from schema: {err.message}",
                        f"{md_path}:{ln_idx}"))
        except Exception as e:  # pragma: no cover
            out.append(LintError("F4", f"jsonl harness error: {e}", location))
        return out

    if lang == "yaml":
        audit_signature_keys = (
            "audit_artifact:", "verdict_status:", "codex_cli_version:",
            "primary_deliverables:", "audit_template_path:",
        )
        if not any(sig in stripped for sig in audit_signature_keys):
            return out
        try:
            doc = yaml.load(stripped, Loader=_StrTimestampSafeLoader)
        except yaml.YAMLError as e:
            out.append(LintError("F4", f"yaml parse error: {e}", location))
            return out
        if not isinstance(doc, dict):
            return out
        if "verdict_status" in doc:
            out.extend([_relabel(f, "F4") for f in
                        validate_against_schema(doc, VERDICT_SCHEMA_PATH)])
            out[-len(out) or 0:] = [_with_location(f, location) for f in out[-len(out) or 0:]]
        elif "codex_cli_version" in doc:
            out.extend([_with_location(_relabel(f, "F4"), location) for f in
                        validate_against_schema(doc, SIDECAR_SCHEMA_PATH)])
        elif "audit_artifact" in doc:
            entries = doc.get("audit_artifact") or []
            if isinstance(entries, list):
                for idx, e in enumerate(entries):
                    if isinstance(e, dict):
                        loc = f"{location}:audit_artifact[{idx}]"
                        out.extend([_with_location(_relabel(f, "F4"), loc) for f in
                                    validate_against_schema(e, ENTRY_SCHEMA_PATH)])
        elif {"stage", "agent", "deliverable_path", "run_id"} <= set(doc.keys()):
            out.extend([_with_location(_relabel(f, "F4"), location) for f in
                        validate_against_schema(doc, ENTRY_SCHEMA_PATH)])
        return out

    if lang == "json":
        try:
            doc = json.loads(stripped)
        except json.JSONDecodeError:
            return out
        if not isinstance(doc, dict):
            return out
        if "verdict_status" in doc:
            out.extend([_with_location(_relabel(f, "F4"), location) for f in
                        validate_against_schema(doc, VERDICT_SCHEMA_PATH)])
        elif "codex_cli_version" in doc:
            out.extend([_with_location(_relabel(f, "F4"), location) for f in
                        validate_against_schema(doc, SIDECAR_SCHEMA_PATH)])
        elif {"stage", "agent", "deliverable_path", "run_id"} <= set(doc.keys()):
            out.extend([_with_location(_relabel(f, "F4"), location) for f in
                        validate_against_schema(doc, ENTRY_SCHEMA_PATH)])
        return out

    return out


def _relabel(f: LintError, rule_id: str) -> LintError:
    return LintError(rule_id, f.message, f.location)


def _with_location(f: LintError, location: str) -> LintError:
    return LintError(f.rule_id, f.message, location)




class _ExUsageParser(argparse.ArgumentParser):

    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        sys.exit(64)


def _build_parser() -> argparse.ArgumentParser:
    p = _ExUsageParser(
        description="Lint audit-artifact contract per ARS v3.6.7 §3.7 invariants.")
    p.add_argument("--mode", choices=("proposal", "persisted", "jsonl-stream"))
    p.add_argument("--example-validation-harness", action="store_true",
                   help="Walk docs/design/*.md and validate fenced example payloads.")
    p.add_argument("--entry", type=Path,
                   help="Path to entry JSON (proposal or persisted).")
    p.add_argument("--sidecar", type=Path,
                   help="Path to sidecar .meta.json. Auto-discovered via run_id when --output-dir given.")
    p.add_argument("--verdict", type=Path,
                   help="Path to verdict .verdict.yaml. Auto-discovered.")
    p.add_argument("--jsonl", type=Path,
                   help="Path to JSONL file. Auto-discovered, or explicitly required by jsonl-stream mode.")
    p.add_argument("--output-dir", type=Path,
                   help="Directory containing the four artifact files (used for auto-discovery).")
    p.add_argument("--passport-path", type=Path,
                   help="Passport YAML/JSON. Enables D1/D3/E2/E6 ledger checks.")
    p.add_argument("--run-id", type=str,
                   help="Used with --output-dir for auto-discovery.")
    p.add_argument("--repo-root", type=Path, default=REPO_ROOT,
                   help="Repo root for B2/B3/B4 disk verification.")
    return p


def _autodiscover(output_dir: Path | None, run_id: str | None,
                  jsonl: Path | None, sidecar: Path | None,
                  verdict: Path | None, entry: Path | None,
                  mode: str) -> tuple[Path | None, Path | None, Path | None, Path | None]:
    if output_dir is None:
        return jsonl, sidecar, verdict, entry
    if run_id is None and entry is not None and entry.exists():
        try:
            data = json.loads(entry.read_text(encoding="utf-8"))
            run_id = data.get("run_id")
        except Exception:
            pass
    if run_id is None:
        return jsonl, sidecar, verdict, entry
    if jsonl is None:
        jsonl = output_dir / f"{run_id}.jsonl"
    if sidecar is None:
        sidecar = output_dir / f"{run_id}.meta.json"
    if verdict is None:
        verdict = output_dir / f"{run_id}.verdict.yaml"
    if entry is None:
        candidate = output_dir / f"{run_id}.audit_artifact_entry.json"
        consumed = output_dir / "consumed" / f"{run_id}.audit_artifact_entry.json"
        if candidate.exists():
            entry = candidate
        elif consumed.exists():
            entry = consumed
        else:
            entry = candidate
    return jsonl, sidecar, verdict, entry


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.example_validation_harness:
        repo_root = args.repo_root or REPO_ROOT
        findings = run_example_harness(repo_root)
        for f in findings:
            print(f.render())
        return 1 if any(f.severity == "error" for f in findings) else 0

    if args.mode is None:
        print("ERROR: either --mode or --example-validation-harness is required",
              file=sys.stderr)
        return 64

    if args.mode == "jsonl-stream":
        if args.jsonl is None:
            print("ERROR: --mode jsonl-stream requires --jsonl", file=sys.stderr)
            return 64
        if not args.jsonl.exists():
            print(f"ERROR: jsonl not found: {args.jsonl}", file=sys.stderr)
            return 2
        try:
            events = _load_jsonl(args.jsonl)
        except ValueError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
        ctx = LintContext(mode="jsonl-stream", jsonl_events=events,
                          jsonl_path=args.jsonl, repo_root=args.repo_root or REPO_ROOT)
        findings = run_checks(ctx)
        for f in findings:
            print(f.render())
            print(f.render(), file=sys.stderr)
        return 1 if any(f.severity == "error" for f in findings) else 0

    jsonl, sidecar, verdict, entry = _autodiscover(
        args.output_dir, args.run_id, args.jsonl, args.sidecar,
        args.verdict, args.entry, args.mode,
    )

    if entry is None:
        print(
            f"ERROR: --mode {args.mode} requires --entry (or --output-dir + --run-id)",
            file=sys.stderr,
        )
        return 64

    try:
        entry_data = json.loads(entry.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"ERROR: cannot load entry {entry}: {e}", file=sys.stderr)
        return 2

    if not isinstance(entry_data, dict):
        print(
            f"ERROR: entry {entry} is not a JSON object "
            f"(got {type(entry_data).__name__}); audit_artifact_entry must be "
            "an object per audit_artifact_entry.schema.json",
            file=sys.stderr,
        )
        return 2

    schema_findings: list[LintError] = list(
        validate_against_schema(entry_data, ENTRY_SCHEMA_PATH)
    )

    verdict_block = entry_data.get("verdict") if isinstance(entry_data, dict) else None
    if isinstance(verdict_block, dict):
        if args.mode == "persisted":
            if "verified_at" not in verdict_block:
                schema_findings.append(LintError(
                    "E3", "--mode persisted: entry.verdict.verified_at is required "
                          "(entry has proposal-arm shape; orchestrator-side fields missing)",
                    str(entry)))
            if "verified_by" not in verdict_block:
                schema_findings.append(LintError(
                    "E3", "--mode persisted: entry.verdict.verified_by is required "
                          "(entry has proposal-arm shape; orchestrator-side fields missing)",
                    str(entry)))
            if verdict_block.get("status") == "AUDIT_FAILED":
                schema_findings.append(LintError(
                    "E5", "--mode persisted: entry.verdict.status='AUDIT_FAILED' is "
                          "forbidden (AUDIT_FAILED entries are proposal-arm only per "
                          "§3.2 lifecycle-conditional table)",
                    str(entry)))
        elif args.mode == "proposal":
            if "verified_at" in verdict_block:
                schema_findings.append(LintError(
                    "E4", "--mode proposal: entry.verdict.verified_at must be absent "
                          "(orchestrator-only field; wrapper-emitted proposal carrying it "
                          "is Pattern C3 attack surface)",
                    str(entry)))
            if "verified_by" in verdict_block:
                schema_findings.append(LintError(
                    "E4", "--mode proposal: entry.verdict.verified_by must be absent "
                          "(orchestrator-only field; Pattern C3 attack surface)",
                    str(entry)))
            if "acknowledgement" in entry_data:
                schema_findings.append(LintError(
                    "A4", "--mode proposal: entry.acknowledgement must be absent "
                          "(orchestrator-only write per §5.4)",
                    str(entry)))

    artifact_paths = entry_data.get("artifact_paths") if isinstance(entry_data, dict) else None
    if isinstance(artifact_paths, dict):
        repo_root = args.repo_root or REPO_ROOT
        if jsonl is None:
            recorded = artifact_paths.get("jsonl")
            if isinstance(recorded, str) and recorded:
                jsonl = (repo_root / recorded).resolve()
        if sidecar is None:
            recorded = artifact_paths.get("sidecar")
            if isinstance(recorded, str) and recorded:
                sidecar = (repo_root / recorded).resolve()
        if verdict is None:
            recorded = artifact_paths.get("verdict")
            if isinstance(recorded, str) and recorded:
                verdict = (repo_root / recorded).resolve()

    def _missing_companion(role: str, path: Path | None) -> None:
        if path is None:
            schema_findings.append(LintError(
                "B7",
                f"audit bundle missing {role} (auto-discover failed and no explicit "
                f"--{role} given) — proposal/persisted mode requires {role} for "
                f"Layer 2/3 verification",
                f"<{args.mode}>",
            ))
        elif not path.exists():
            schema_findings.append(LintError(
                "B7",
                f"audit bundle missing {role} at {path} — proposal/persisted mode "
                f"requires {role} for Layer 2/3 verification",
                str(path),
            ))

    _missing_companion("sidecar", sidecar)
    _missing_companion("verdict", verdict)
    _missing_companion("jsonl", jsonl)

    sidecar_data = None
    if sidecar is not None and sidecar.exists():
        try:
            sidecar_data = _load_yaml_or_json(sidecar)
        except Exception as e:
            print(f"ERROR: cannot load sidecar {sidecar}: {e}", file=sys.stderr)
            return 2
        schema_findings.extend(
            validate_against_schema(sidecar_data, SIDECAR_SCHEMA_PATH)
        )
        if not isinstance(sidecar_data, dict):
            sidecar_data = None

    verdict_data = None
    if verdict is not None and verdict.exists():
        try:
            verdict_data = _load_yaml_or_json(verdict)
        except Exception as e:
            print(f"ERROR: cannot load verdict {verdict}: {e}", file=sys.stderr)
            return 2
        schema_findings.extend(
            validate_against_schema(verdict_data, VERDICT_SCHEMA_PATH)
        )
        if not isinstance(verdict_data, dict):
            verdict_data = None

    events = None
    if jsonl is not None and jsonl.exists():
        verdict_status_for_jsonl = (
            verdict_data.get("verdict_status") if isinstance(verdict_data, dict) else None
        )
        if verdict_status_for_jsonl == "AUDIT_FAILED":
            try:
                events = _load_jsonl(jsonl)
            except ValueError:
                events = None
        else:
            try:
                events = _load_jsonl(jsonl)
            except ValueError as e:
                print(f"ERROR: cannot load jsonl {jsonl}: {e}", file=sys.stderr)
                return 2
            for row_idx, row in enumerate(events, start=1):
                schema_findings.extend([
                    LintError(err.rule_id, err.message,
                              f"{jsonl}:row={row_idx}")
                    for err in validate_against_schema(row, JSONL_SCHEMA_PATH)
                ])

    passport_audit_artifacts = None
    if args.passport_path is not None and args.passport_path.exists():
        try:
            passport_data = _load_yaml_or_json(args.passport_path)
            if isinstance(passport_data, dict):
                aa = passport_data.get("audit_artifact")
                if isinstance(aa, list):
                    passport_audit_artifacts = aa
        except Exception as e:
            print(f"ERROR: cannot load passport {args.passport_path}: {e}", file=sys.stderr)
            return 2

    ctx = LintContext(
        mode=args.mode,
        entry=entry_data, entry_path=entry,
        sidecar=sidecar_data, sidecar_path=sidecar,
        verdict=verdict_data, verdict_path=verdict,
        jsonl_events=events, jsonl_path=jsonl,
        output_dir=args.output_dir,
        passport_audit_artifacts=passport_audit_artifacts,
        passport_path=args.passport_path,
        repo_root=args.repo_root or REPO_ROOT,
    )

    has_schema_error = any(
        f.rule_id == "SCHEMA" and f.severity == "error" for f in schema_findings
    )
    if has_schema_error:
        for f in schema_findings:
            print(f.render())
        return 1

    findings = schema_findings + run_checks(ctx)
    for f in findings:
        print(f.render())
    return 1 if any(f.severity == "error" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
