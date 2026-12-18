#!/usr/bin/env python3

import fnmatch
import json
import os
import sys
from pathlib import Path

MANIFEST_FILENAME = "ars_phase_scope_manifest.json"

STRUCTURED_WRITE_TOOLS = {"Write", "Edit", "MultiEdit"}

INSPECTED_TOOLS = STRUCTURED_WRITE_TOOLS | {"Bash"}

INFRA_PROTECTED_GLOBS = [
    "hooks/hooks.json",
    "hooks/*.sh",
    ".claude-plugin/plugin.json",
    "**/ars_write_scope_guard.py",
    "ars_write_scope_guard.py",
    "**/ars_phase_scope_manifest.json",
    "ars_phase_scope_manifest.json",
    "**/check_v3_10_134_write_scope.py",
    "check_v3_10_134_write_scope.py",
    "deep-research/agents/*.md",
    "academic-paper/agents/*.md",
    "academic-paper-reviewer/agents/*.md",
    "academic-pipeline/agents/*.md",
    "shared/agents/*.md",
    "agents/*.md",
]


def _normalize_target(raw_path, cwd, workspace_root):
    if not os.path.isabs(raw_path):
        raw_path = os.path.join(cwd, raw_path)
    normalized = os.path.realpath(raw_path)

    real_ws = os.path.realpath(workspace_root)
    try:
        common = os.path.commonpath([normalized, real_ws])
    except ValueError:
        return None, True
    if common != real_ws:
        return None, True
    rel = os.path.relpath(normalized, real_ws)
    if rel == ".":
        return None, True
    return rel, False


def _match_segments(path_segs, pat_segs):
    n, m = len(path_segs), len(pat_segs)
    stack = [(0, 0)]
    seen = set()
    while stack:
        i, j = stack.pop()
        if (i, j) in seen:
            continue
        seen.add((i, j))
        if j == m:
            if i == n:
                return True
            continue
        head = pat_segs[j]
        if head == "**":
            if i < n:
                stack.append((i + 1, j + 1))
                stack.append((i + 1, j))
            continue
        if i < n and fnmatch.fnmatch(path_segs[i], head):
            stack.append((i + 1, j + 1))
    return False


def _matches_any(rel_path, globs):
    if os.sep == "\\":
        rel_path = rel_path.replace("\\", "/")
    segs = [s for s in rel_path.split("/") if s not in ("", ".")]
    for g in globs:
        pat = [s for s in g.split("/") if s != ""]
        if _match_segments(segs, pat):
            return True
    return False


def _infra_protected_target(raw_path, cwd, plugin_root):
    if not plugin_root:
        return False
    rp = raw_path
    if not os.path.isabs(rp):
        rp = os.path.join(cwd, rp)
    normalized = os.path.realpath(rp)
    real_plugin = os.path.realpath(plugin_root)
    try:
        common = os.path.commonpath([normalized, real_plugin])
    except ValueError:
        return False
    if common != real_plugin:
        return False
    rel = os.path.relpath(normalized, real_plugin)
    if rel == ".":
        return False
    return _matches_any(rel, INFRA_PROTECTED_GLOBS)


def _allow_unconstrained(agent_type):
    result = {"decision": "allow", "reason": ""}
    if not agent_type:
        result["absent_agent_type_advisory"] = True
    return result


def _extract_structured_target(tool_input):
    if not isinstance(tool_input, dict):
        return None
    fp = tool_input.get("file_path")
    return fp if isinstance(fp, str) and fp else None


def evaluate_decision(payload, manifest, workspace_root, plugin_root=None):
    if not plugin_root:
        plugin_root = workspace_root
    if not isinstance(payload, dict):
        return {"decision": "allow", "reason": ""}
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        tool_input = {}
    cwd = payload.get("cwd") or workspace_root
    agent_type = payload.get("agent_type")
    agents = (manifest or {}).get("agents", {})
    is_bucket_a = bool(agent_type) and agent_type in agents

    if tool_name not in INSPECTED_TOOLS:
        return {"decision": "allow", "reason": ""}

    if tool_name == "Bash":
        if is_bucket_a:
            return {
                "decision": "deny",
                "reason": (f"ARS scope guard: {agent_type} (a single-phase agent) may not use "
                           "Bash. Use the Grep/Glob tools to search and the Write/Edit/MultiEdit "
                           "tools to make file changes — those are scope-enforced deterministically. "
                           "Bash is denied wholesale because neither 'writes a file' nor 'is "
                           "read-only' is a property that can be decided reliably from a command "
                           "string (a tool can spawn a subprocess or be steered by an env var); "
                           "all-deny is the only policy that cannot fail open (spec §3.2/§3.3/§7)."),
                "bash_denied": True,
            }
        return {"decision": "allow", "reason": ""}

    raw = _extract_structured_target(tool_input)
    if raw is None:
        return {
            "decision": "deny",
            "reason": (f"ARS scope guard: {tool_name} payload carried no top-level "
                       "file_path (unexpected schema) — denying to avoid silent "
                       "fail-open. Re-verify the tool_input shape."),
            "schema_drift_advisory": True,
        }
    if _infra_protected_target(raw, cwd, plugin_root):
        return {
            "decision": "deny",
            "reason": (f"ARS scope guard: {raw} is part of the ARS plugin's enforcement "
                       "infrastructure and may not be written by any agent."),
        }

    rel, escaped = _normalize_target(raw, cwd, workspace_root)
    if escaped:
        if is_bucket_a:
            return {
                "decision": "deny",
                "reason": (f"ARS scope guard: {agent_type} write target {raw!r} escapes the "
                           "workspace root (path traversal) — denied."),
            }
        return _allow_unconstrained(agent_type)

    if not is_bucket_a:
        return _allow_unconstrained(agent_type)

    allowed = agents[agent_type].get("allowed_write_globs", [])
    if not _matches_any(rel, allowed):
        return {
            "decision": "deny",
            "reason": (f"ARS scope guard: {agent_type} may not write {rel} "
                       f"(outside allowed_write_globs {allowed})."),
        }
    return {"decision": "allow", "reason": ""}


def render_hook_output(decision):
    if decision.get("decision") == "deny":
        return json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": decision.get("reason", ""),
            }
        })
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse"}})


def _load_manifest():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, MANIFEST_FILENAME)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main():
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        print(render_hook_output({"decision": "allow", "reason": ""}))
        return 0

    if not isinstance(payload, dict):
        print(render_hook_output({"decision": "allow", "reason": ""}))
        return 0

    if payload.get("tool_name", "") not in INSPECTED_TOOLS:
        print(render_hook_output({"decision": "allow", "reason": ""}))
        return 0

    workspace_root = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()

    plugin_root = os.environ.get("CLAUDE_PLUGIN_ROOT") or str(
        Path(__file__).resolve().parents[1])

    try:
        manifest = _load_manifest()
    except (OSError, json.JSONDecodeError):
        sys.stderr.write("[ARS write-scope guard] manifest unreadable; passing through.\n")
        print(render_hook_output({"decision": "allow", "reason": ""}))
        return 0

    decision = evaluate_decision(payload, manifest, workspace_root, plugin_root)

    if decision.get("absent_agent_type_advisory"):
        sys.stderr.write("[ARS write-scope guard] write tool fired with no agent_type; "
                         "allowed (main session) but surfaced per no-silent-no-op rule.\n")
    if decision.get("schema_drift_advisory"):
        sys.stderr.write("[ARS write-scope guard] structured write tool lacked a top-level "
                         "file_path; denied to avoid silent fail-open.\n")

    print(render_hook_output(decision))
    return 0


if __name__ == "__main__":
    sys.exit(main())
