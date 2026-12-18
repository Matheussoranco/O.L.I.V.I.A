from __future__ import annotations

import sys
from pathlib import Path


REQUIRED_COMMANDS = ("ars-mark-read.md", "ars-unmark-read.md")

REQUIRED_TOKENS = (
    "literature_corpus",
    "human_read_log",
    "model: sonnet",
)

REQUIRED_BLOCK = "Implementation:\n```bash\npython3 scripts/ars_mark_read.py $ARGUMENTS"


def main(argv: list[str] | None = None) -> int:
    repo_root = Path.cwd()
    cmds_dir = repo_root / "commands"
    errors: list[str] = []

    for cmd_name in REQUIRED_COMMANDS:
        path = cmds_dir / cmd_name
        if not path.exists():
            errors.append(
                f"commands/{cmd_name}: missing (spec §3.6 Step 7 acceptance: "
                f"2 commands MUST exist)"
            )
            continue
            
        body = path.read_text(encoding="utf-8")
        
        for token in REQUIRED_TOKENS:
            if token not in body:
                errors.append(
                    f"commands/{cmd_name}: missing required token "
                    f"{token!r} (spec §3.6 Step 7 contract)"
                )
        
        if REQUIRED_BLOCK not in body:
            errors.append(
                f"commands/{cmd_name}: missing compliant 'Implementation: ```bash' block "
                f"(PR #197 local convention: must use canonical bash block with $ARGUMENTS for deterministic argument parsing)"
            )

    if errors:
        for e in errors:
            print(e, file=sys.stderr)
        return 1

    print(
        f"[v3.6.8 mark-read commands lint] PASSED "
        f"({len(REQUIRED_COMMANDS)} command(s) scanned)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
