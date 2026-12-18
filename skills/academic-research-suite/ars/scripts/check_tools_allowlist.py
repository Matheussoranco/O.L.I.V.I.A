#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

PINNED_TOOLS_LINE = "tools: Read, Write, Edit, Grep, Glob"
CANONICAL_TOOLS = ("Read", "Write", "Edit", "Grep", "Glob")

ALLOWLISTED_FILES = (
    "deep-research/agents/report_compiler_agent.md",
    "deep-research/agents/research_architect_agent.md",
    "deep-research/agents/synthesis_agent.md",
    "agents/report_compiler_agent.md",
    "agents/research_architect_agent.md",
    "agents/synthesis_agent.md",
)

AGENT_DIRS = (
    "deep-research/agents",
    "academic-paper/agents",
    "academic-paper-reviewer/agents",
    "academic-pipeline/agents",
    "shared/agents",
    "agents",
)

MANIFEST = "scripts/ars_phase_scope_manifest.json"


def _read_raw(path: Path) -> str:
    return path.read_bytes().decode("utf-8").lstrip("﻿")


def _frontmatter(text: str) -> str | None:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].splitlines()[0] != "---":
        return None
    body_start = len(lines[0])
    offset = body_start
    for raw in lines[1:]:
        content = raw.splitlines()[0] if raw.splitlines() else raw
        if content == "---":
            return text[body_start:offset]
        offset += len(raw)
    return None


def _mapping_node(block: str) -> yaml.MappingNode | None:
    try:
        node = yaml.compose(block, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError):
        return None
    return node if isinstance(node, yaml.MappingNode) else None


_UNRESOLVED = object()


def _scalar_py(scalar: yaml.ScalarNode) -> object:
    try:
        return yaml.SafeLoader("").construct_object(scalar)
    except yaml.YAMLError:
        return _UNRESOLVED


_MERGE_TAG = "tag:yaml.org,2002:merge"


def _uses_merge_or_alias(node: yaml.Node) -> bool:
    seen: set[int] = set()

    def walk(nd: yaml.Node) -> bool:
        if nd is None:
            return False
        if nd.tag == _MERGE_TAG:
            return True
        if id(nd) in seen:
            return True
        seen.add(id(nd))
        if isinstance(nd, yaml.SequenceNode):
            return any(walk(i) for i in nd.value)
        if isinstance(nd, yaml.MappingNode):
            return any(walk(k) or walk(v) for k, v in nd.value)
        return False

    try:
        return walk(node)
    except RecursionError:
        return True


def _key_values(node: yaml.MappingNode, key: str) -> list[yaml.Node]:
    return [v for k, v in node.value
            if isinstance(k, yaml.ScalarNode) and _scalar_py(k) == key]


def _key_nodes(node: yaml.MappingNode, key: str) -> list[yaml.ScalarNode]:
    return [k for k, v in node.value
            if isinstance(k, yaml.ScalarNode) and _scalar_py(k) == key]


def _node_to_py(value_node: yaml.Node) -> object:
    if isinstance(value_node, yaml.ScalarNode):
        return _scalar_py(value_node)
    if isinstance(value_node, yaml.SequenceNode):
        if not all(isinstance(i, yaml.ScalarNode) for i in value_node.value):
            return _UNRESOLVED
        return [_scalar_py(i) for i in value_node.value]
    return _UNRESOLVED


def _fold(text: str) -> str:
    stripped = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", stripped)


def _normalized_tools(value: object) -> list[str] | None:
    if isinstance(value, str):
        items: list[str] = _fold(value).split(",")
    elif isinstance(value, list) and all(isinstance(i, str) for i in value):
        items = [_fold(i) for i in value]
    else:
        return None
    out = []
    for item in items:
        base = item.split("(", 1)[0].strip()
        if base:
            out.append(base)
    return out


def _raw_tools_line(block: str, key_node: yaml.ScalarNode) -> str | None:
    idx = key_node.start_mark.index
    if not (0 <= idx <= len(block)):
        return None
    start = block.rfind("\n", 0, idx) + 1
    end = block.find("\n", idx)
    return block[start:] if end == -1 else block[start:end]


def _tools_value(node: yaml.MappingNode) -> object:
    values = _key_values(node, "tools")
    if not values:
        return _UNRESOLVED
    return _node_to_py(values[-1])


def _name_value(node: yaml.MappingNode) -> str:
    values = _key_values(node, "name")
    if not values:
        return ""
    py = _node_to_py(values[-1])
    return str(py).strip() if isinstance(py, str) else ""


def _bucket_a_names(root: Path) -> tuple[set[str] | None, str | None]:
    mp = root / MANIFEST
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, (
            f"{MANIFEST}: unreadable or unparseable ({exc}) — invariant 2 "
            "(frontmatter/guard reconciliation) cannot run; failing closed."
        )
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, dict):
        return None, (
            f"{MANIFEST}: no `agents` mapping — invariant 2 cannot run; "
            "failing closed."
        )
    return set(agents), None


def check(root: Path) -> list[str]:
    errors: list[str] = []

    for rel in ALLOWLISTED_FILES:
        path = root / rel
        if not path.is_file():
            errors.append(
                f"{rel}: allowlisted agent file is missing — the #514 "
                "surface changed; update ALLOWLISTED_FILES in "
                "check_tools_allowlist.py deliberately or restore the file."
            )
            continue
        block = _frontmatter(_read_raw(path))
        if block is None:
            errors.append(f"{rel}: no YAML frontmatter block found.")
            continue
        node = _mapping_node(block)
        if node is None:
            errors.append(
                f"{rel}: frontmatter does not compose to a YAML mapping — "
                "the tools allowlist cannot be verified; failing closed."
            )
            continue
        if _uses_merge_or_alias(node):
            errors.append(
                f"{rel}: frontmatter uses a YAML merge key / alias — these "
                "resolve to keys the pin cannot see (a `<<` can inject a "
                "`tools` value); not supported in agent frontmatter, "
                "failing closed."
            )
            continue
        tools_nodes = _key_values(node, "tools")
        if not tools_nodes:
            errors.append(
                f"{rel}: frontmatter has no `tools:` key — the #514 "
                "allowlist was dropped (a silent capability widening: the "
                "agent would inherit ALL tools). Restore "
                f"`{PINNED_TOOLS_LINE}`."
            )
        elif len(tools_nodes) > 1:
            errors.append(
                f"{rel}: {len(tools_nodes)} `tools` keys in frontmatter "
                "(duplicate-preserving parse — quoted / escaped variants "
                "included) — exactly one expected; a duplicate key overrides "
                "the pinned value under YAML last-wins resolution."
            )
        else:
            normalized = _normalized_tools(_node_to_py(tools_nodes[0]))
            if normalized != list(CANONICAL_TOOLS):
                errors.append(
                    f"{rel}: the `tools` value diverges from the canonical "
                    f"{', '.join(CANONICAL_TOOLS)} — the effective allowlist "
                    "is not what #514 froze."
                )
        key_nodes = _key_nodes(node, "tools")
        if len(key_nodes) == 1:
            raw_line = _raw_tools_line(block, key_nodes[0])
            if raw_line != PINNED_TOOLS_LINE:
                found = raw_line if raw_line is not None else \
                    "(tools key not on its own line)"
                errors.append(
                    f"{rel}: the `tools` line is not byte-equal to the frozen "
                    f"#514 form.\n    expected: {PINNED_TOOLS_LINE}\n    "
                    f"found:    {found!r}\n  Changing the allowlist is a "
                    "deliberate security-surface change: update "
                    "PINNED_TOOLS_LINE in check_tools_allowlist.py in the "
                    "same commit."
                )

    bucket_a, manifest_err = _bucket_a_names(root)
    if manifest_err:
        errors.append(manifest_err)
        return errors
    for rel_dir in AGENT_DIRS:
        d = root / rel_dir
        if not d.is_dir():
            continue
        for sub in sorted(d.rglob("*")):
            if sub.is_symlink() and sub.is_dir():
                errors.append(
                    f"{sub.relative_to(root).as_posix()}: directory symlink "
                    "under an agent dir — rglob does not descend into it, so a "
                    "Bucket A agent declaring Bash could hide behind it; "
                    "failing closed. Replace with real files."
                )
        for path in sorted(d.rglob("*.md")):
            rel = path.relative_to(root).as_posix()
            block = _frontmatter(_read_raw(path))
            if block is None:
                continue
            node = _mapping_node(block)
            if node is None:
                errors.append(
                    f"{rel}: agent frontmatter does not compose to a YAML "
                    "mapping — cannot confirm it is not a Bucket A agent "
                    "advertising Bash; failing closed."
                )
                continue
            if _uses_merge_or_alias(node):
                errors.append(
                    f"{rel}: agent frontmatter uses a YAML merge key / alias "
                    "— cannot soundly confirm it is not a Bucket A agent "
                    "advertising Bash; failing closed."
                )
                continue
            name_nodes = _key_values(node, "name")
            resolved_names = {_node_to_py(n) for n in name_nodes}
            if not resolved_names & bucket_a:
                continue
            if len(name_nodes) > 1:
                errors.append(
                    f"{rel}: {len(name_nodes)} `name` keys in frontmatter, one "
                    "resolving to a Bucket A agent — duplicate-key resolution "
                    "is parser-dependent; failing closed."
                )
                continue
            if len(_key_values(node, "tools")) > 1:
                errors.append(
                    f"{rel}: Bucket A agent has {len(_key_values(node, 'tools'))} "
                    "`tools` keys — duplicate-key resolution is "
                    "parser-dependent and one could hide Bash behind another; "
                    "failing closed."
                )
                continue
            tools_value = _tools_value(node)
            if tools_value is _UNRESOLVED:
                if _key_values(node, "tools"):
                    errors.append(
                        f"{rel}: Bucket A agent has a `tools` value of "
                        "unrecognized shape — cannot verify it excludes "
                        "Bash; failing closed."
                    )
                continue
            declared = _normalized_tools(tools_value)
            if declared is None:
                errors.append(
                    f"{rel}: Bucket A agent has a `tools` value of "
                    "unrecognized shape — cannot verify it excludes Bash; "
                    "failing closed."
                )
            elif "Bash" in declared:
                errors.append(
                    f"{rel}: frontmatter declares Bash but this is a Bucket "
                    f"A agent in {MANIFEST} — the runtime guard denies "
                    "Bucket A agents ALL Bash (zero fail-open), so this "
                    "grant is either dead (hook-active) or a silent widening "
                    "(hook-less). Remove Bash from the tools list."
                )

    return errors


def main() -> int:
    errors = check(REPO_ROOT)
    if errors:
        print("tools allowlist check failed (#524):")
        for err in errors:
            print(f"- {err}")
        return 1
    print("tools allowlist check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
