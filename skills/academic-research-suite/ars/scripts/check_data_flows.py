#!/usr/bin/env python3
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

from _markdown_lint_util import links_to

DOC_RELPATH = Path("docs/DATA_FLOWS.md")
INBOUND_LINK_SURFACES = (
    Path("README.md"),
    Path("SECURITY.md"),
    Path("THIRD_PARTY.md"),
    Path("docs/SETUP.md"),
)

NETWORK_TOP_LEVEL = {
    "aiohttp",
    "anthropic",
    "boto3",
    "ftplib",
    "grpc",
    "httpx",
    "openai",
    "paramiko",
    "requests",
    "smtplib",
    "socket",
    "telnetlib",
    "urllib3",
    "websocket",
    "websockets",
}
NETWORK_DOTTED = {
    "urllib.request",
    "http.client",
}

_SHELL_QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*=")
_SHELL_CONTROL_TOKENS = {
    "if",
    "elif",
    "while",
    "until",
    "then",
    "else",
    "do",
    "!",
    "time",
    "exec",
}


def _invokes_curl(code: str) -> bool:
    for segment in re.split(r"[|;&(`]|\$\(", code):
        head = None
        for token in segment.split():
            if _ENV_ASSIGN_RE.match(token):
                continue
            if token in _SHELL_CONTROL_TOKENS:
                continue
            if token.startswith("-"):
                continue
            head = token
            break
        if head is not None and head.rsplit("/", 1)[-1] == "curl":
            return True
    return False


def _imported_modules(py_source: str) -> set[str]:
    try:
        tree = ast.parse(py_source)
    except SyntaxError:
        return set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module is None or node.level:
                continue
            modules.add(node.module)
            for alias in node.names:
                modules.add(f"{node.module}.{alias.name}")
    return modules


def _is_network_module(module: str) -> bool:
    if module.split(".", 1)[0] in NETWORK_TOP_LEVEL:
        return True
    return any(
        module == net or module.startswith(net + ".")
        for net in NETWORK_DOTTED
    )


def _python_network_scripts(root: Path) -> list[Path]:
    hits: list[Path] = []
    for py in sorted((root / "scripts").rglob("*.py")):
        if py.name.startswith("test_") or "tests" in py.parts:
            continue
        modules = _imported_modules(py.read_text(encoding="utf-8"))
        if any(_is_network_module(m) for m in modules):
            hits.append(py)
    return hits


def _curl_shell_scripts(root: Path) -> list[Path]:
    hits: list[Path] = []
    for base in ("scripts", "hooks"):
        for sh in sorted((root / base).rglob("*.sh")):
            for line in sh.read_text(encoding="utf-8").split("\n"):
                if line.lstrip().startswith("#"):
                    continue
                subs = re.findall(r"\$\(([^)]*)\)", line)
                if any(_invokes_curl(sub) for sub in subs):
                    hits.append(sh)
                    break
                code = _SHELL_QUOTED_RE.sub("", line).split("#", 1)[0]
                if _invokes_curl(code):
                    hits.append(sh)
                    break
    return hits


def check_network_coverage(root: Path) -> list[str]:
    errors: list[str] = []
    doc_text = (root / DOC_RELPATH).read_text(encoding="utf-8")
    for path in _python_network_scripts(root):
        if path.relative_to(root).as_posix() not in doc_text:
            errors.append(
                f"DF-1: {path.relative_to(root)} imports a network module "
                f"but is not named in {DOC_RELPATH} — new or renamed "
                f"network touchpoint missing from the map"
            )
    for path in _curl_shell_scripts(root):
        if path.relative_to(root).as_posix() not in doc_text:
            errors.append(
                f"DF-2: {path.relative_to(root)} invokes curl but is not "
                f"named in {DOC_RELPATH}"
            )
    return errors


def check_inbound_links(root: Path) -> list[str]:
    errors: list[str] = []
    doc_abs = (root / DOC_RELPATH).resolve()
    for rel in INBOUND_LINK_SURFACES:
        surface = root / rel
        text = surface.read_text(encoding="utf-8")
        if not links_to(text, surface.parent, doc_abs):
            errors.append(
                f"DF-3: {rel} no longer links to {DOC_RELPATH.name} "
                f"(#758 acceptance criterion)"
            )
    return errors


def run_all_checks(root: Path) -> list[str]:
    if not (root / DOC_RELPATH).exists():
        return [f"DF-1: {DOC_RELPATH} is missing"]
    errors: list[str] = []
    errors.extend(check_network_coverage(root))
    errors.extend(check_inbound_links(root))
    return errors


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    errors = run_all_checks(root)
    if errors:
        for line in errors:
            print(f"ERROR: {line}", file=sys.stderr)
        print(f"check_data_flows: {len(errors)} violation(s)", file=sys.stderr)
        return 1
    print("check_data_flows: OK (DF-1..DF-3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
