from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_TRAILING_PR_RE = re.compile(r"\(#(\d+)\)\s*$")
_ANY_REF_RE = re.compile(r"#(\d+)")


def pr_number(subject: str) -> int | None:
    m = _TRAILING_PR_RE.search(subject.rstrip())
    return int(m.group(1)) if m else None


def all_refs(subject: str) -> list[int]:
    return [int(n) for n in _ANY_REF_RE.findall(subject)]


_PREFIX_RE = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]*)\))?!?:")

_EXEMPT_TYPES = frozenset({"chore", "test", "ci", "build"})
_EXEMPT_DOCS_SCOPES = frozenset({"design", "superpowers", "release"})


def is_covered(ref: int, coverage_text: str) -> bool:
    pattern = re.compile(r"#" + str(ref) + r"(?!\d)")
    return pattern.search(coverage_text) is not None


def is_exempt(subject: str) -> bool:
    m = _PREFIX_RE.match(subject)
    if not m:
        return False
    ctype = m.group("type")
    scope = m.group("scope")
    if ctype in _EXEMPT_TYPES:
        return True
    if ctype == "docs" and scope in _EXEMPT_DOCS_SCOPES:
        return True
    return False


@dataclass(frozen=True)
class Uncovered:
    subject: str
    pr: int | None
    reason: str


def audit(subjects: list[str], coverage_text: str) -> list[Uncovered]:
    failures: list[Uncovered] = []
    for subject in subjects:
        if is_exempt(subject):
            continue
        refs = all_refs(subject)
        if not refs:
            failures.append(Uncovered(subject, None, "no #N reference"))
            continue
        if not any(is_covered(ref, coverage_text) for ref in refs):
            failures.append(Uncovered(subject, pr_number(subject), "not covered"))
    return failures


_UNRELEASED_RE = re.compile(
    r"^##\s*\[Unreleased\]\s*$(?P<body>.*?)(?=^##\s|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)


def extract_unreleased(changelog_text: str) -> str | None:
    m = _UNRELEASED_RE.search(changelog_text)
    return m.group("body") if m else None


def extract_coverage_text(changelog_text: str, previous_tag: str) -> str | None:
    version = previous_tag.lstrip("v")
    m = re.search(
        r"^##\s*\[" + re.escape(version) + r"\]",
        changelog_text,
        re.MULTILINE,
    )
    if m is None:
        return None
    return changelog_text[: m.start()]


_TAG_GRAMMAR_RE = re.compile(r"^v\d+(?:\.\d+){1,3}$")


def _git_out(repo: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return proc.stdout.strip()


def previous_release_tag(repo: Path) -> str | None:
    out = _git_out(repo, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    if out is None or not _TAG_GRAMMAR_RE.match(out):
        return None
    return out


def merged_commit_subjects(repo: Path, since_tag: str, ref: str = "HEAD") -> list[str] | None:
    out = _git_out(repo, "log", "--first-parent", "--format=%s", f"{since_tag}..{ref}")
    if out is None:
        return None
    if not out:
        return []
    return out.splitlines()


def check(repo: Path, *, first_release: bool = False, merges_ref: str = "HEAD") -> list[str]:
    errors: list[str] = []

    changelog = repo / "CHANGELOG.md"
    if not changelog.is_file():
        return [f"{changelog}: not found"]
    changelog_text = changelog.read_text(encoding="utf-8")
    if extract_unreleased(changelog_text) is None:
        return ["CHANGELOG.md: no '## [Unreleased]' section to verify against"]

    tag = previous_release_tag(repo)
    if tag is None:
        if first_release:
            return []
        return [
            "no previous release tag found (expected a vX.Y.Z tag reachable "
            "from HEAD). If this is genuinely the first release, pass "
            "--first-release; otherwise this is usually a shallow checkout "
            "(fetch-depth: 0 + fetch-tags: true)."
        ]

    coverage = extract_coverage_text(changelog_text, tag)
    if coverage is None:
        return [
            f"CHANGELOG.md: no '## [{tag.lstrip('v')}]' section for the "
            f"previous release {tag} — cannot bound the pre-tag coverage "
            "window (fix the heading, or the tag grammar)."
        ]

    subjects = merged_commit_subjects(repo, tag, merges_ref)
    if subjects is None:
        return [
            f"git log {tag}..{merges_ref} failed — cannot enumerate the merges "
            "to audit (bad --merges-ref, or refs/tags missing in a shallow "
            "checkout). Failing closed."
        ]
    failures = audit(subjects, coverage)
    for f in failures:
        ident = f"#{f.pr}" if f.pr is not None else "NO-PR"
        errors.append(f"  {ident}  {f.subject}  [{f.reason}]")
    if errors:
        required = sum(1 for s in subjects if not is_exempt(s))
        errors.insert(
            0,
            f"{len(failures)} of {required} release-worthy commit(s) since "
            f"{tag} are not referenced in CHANGELOG above the [{tag.lstrip('v')}] "
            "section ([Unreleased] or a newer version section):",
        )
        errors.append(
            "  Fix: add a CHANGELOG entry (under [Unreleased], or the "
            "release-prep-promoted section) citing the commit's issue or PR "
            "number (#N), or mark the commit exempt via an accepted "
            "conventional prefix."
        )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pre-tag lint: CHANGELOG (above the previous release's "
        "section) must cover every release-worthy commit since the previous "
        "release tag."
    )
    parser.add_argument("--repo", default=".", help="Repo root (default: cwd).")
    parser.add_argument(
        "--first-release", action="store_true",
        help="No previous release tag is expected (first release).",
    )
    parser.add_argument(
        "--merges-ref", default="HEAD",
        help="Audit merges in <prev_tag>..<this ref> (default HEAD). The "
        "release-prep-PR CI job passes origin/main.",
    )
    args = parser.parse_args(argv)
    errors = check(
        Path(args.repo),
        first_release=args.first_release,
        merges_ref=args.merges_ref,
    )
    if errors:
        print("\n".join(errors))
        return 1
    print("CHANGELOG covers all release-worthy commits since the previous tag.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
