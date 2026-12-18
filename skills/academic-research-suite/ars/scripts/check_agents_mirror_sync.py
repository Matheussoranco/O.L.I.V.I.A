#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

MIRRORS = {
    "agents/report_compiler_agent.md":
        "deep-research/agents/report_compiler_agent.md",
    "agents/research_architect_agent.md":
        "deep-research/agents/research_architect_agent.md",
    "agents/synthesis_agent.md":
        "deep-research/agents/synthesis_agent.md",
}


def check(root: Path) -> list[str]:
    errors: list[str] = []

    roster = set(MIRRORS)
    agents_dir = root / "agents"
    on_disk = (
        {p.relative_to(root).as_posix() for p in agents_dir.glob("*.md")}
        if agents_dir.is_dir() else set()
    )
    for mirror in sorted(roster - on_disk):
        errors.append(
            f"{mirror}: rostered mirror is missing — the plugin would "
            f"silently un-ship this agent (restore with `cp "
            f"{MIRRORS[mirror]} {mirror}`)"
        )
    for extra in sorted(on_disk - roster):
        errors.append(
            f"{extra}: not in the MIRRORS roster — an unrostered agents/ "
            "file has no declared source to stay in sync with. Add it to "
            "the roster in check_agents_mirror_sync.py (a deliberate "
            "plugin-surface change) or remove it."
        )

    for mirror, source in sorted(MIRRORS.items()):
        mp = root / mirror
        if not mp.exists() and not mp.is_symlink():
            continue
        if mp.is_symlink():
            errors.append(
                f"{mirror}: is a symlink — #413 regression (breaks Windows "
                f"checkouts and zip installs). Replace with a real copy: "
                f"`rm {mirror} && cp {source} {mirror}`"
            )
            continue
        sp = root / source
        if not sp.is_file():
            errors.append(
                f"{source}: canonical source for {mirror} is missing"
            )
            continue
        if mp.read_bytes() != sp.read_bytes():
            errors.append(
                f"{mirror}: byte-drift from {source} — edit the source, "
                f"then re-copy: `cp {source} {mirror}`"
            )

    return errors


def main() -> int:
    errors = check(REPO_ROOT)
    if errors:
        print("agents/ mirror sync check failed (#413):")
        for err in errors:
            print(f"- {err}")
        return 1
    print("agents/ mirror sync check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
