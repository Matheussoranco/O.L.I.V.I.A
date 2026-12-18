from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LINT = REPO_ROOT / "scripts" / "check_v3_6_8_audit_scope_block.py"
TEMPLATE = REPO_ROOT / "shared" / "templates" / "codex_audit_multifile_template.md"

SECTION_0_H2_ANCHOR = "## Section 0 — Scope Report"
SCOPE_REPORT_HEADER = "## Codex Audit Round N — Scope Report"
SECTION_1_HEADING = "## Section 1 — Round metadata"
UNAUDITED_SPLIT_LINE = "  - `unaudited-due-to-missing-source: <count>` (always reported, never hidden)\n"

REQUIRED_FIELDS = [
    "**Total entries audited:**",
    "**Entries with retrieved original source:**",
    "**Entries description-only (no retrieved source):**",
    "**Audit scope warning:**",
    "**Affected refcodes (description-only):**",
]


def _run_lint() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(LINT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )




class _Snapshot:

    def __init__(self, path: Path):
        self.path = path
        self._bytes: bytes | None = None
        self._existed: bool = False

    def __enter__(self) -> "_Snapshot":
        self._existed = self.path.exists()
        if self._existed:
            self._bytes = self.path.read_bytes()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._existed and self._bytes is not None:
            self.path.write_bytes(self._bytes)
        elif not self._existed and self.path.exists():
            self.path.unlink()


def _baseline_text() -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    for anchor in (SECTION_0_H2_ANCHOR, SCOPE_REPORT_HEADER, SECTION_1_HEADING):
        assert anchor in text, (
            f"baseline contract drift: {anchor!r} missing from template; "
            "Step 2 prepend may have been reverted."
        )
    return text




def test_t1_baseline_template_passes() -> None:
    _baseline_text()
    result = _run_lint()
    assert result.returncode == 0, (
        f"Expected exit 0 on baseline template; got {result.returncode}.\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert "PASS" in result.stdout


def test_t2_scope_report_header_strictly_before_section_1() -> None:
    text = _baseline_text()
    result = _run_lint()
    assert result.returncode == 0
    assert text.find(SECTION_0_H2_ANCHOR) < text.find(SECTION_1_HEADING)
    assert text.find(SCOPE_REPORT_HEADER) < text.find(SECTION_1_HEADING)


def test_t3_missing_section_0_anchor_fails() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(SECTION_0_H2_ANCHOR, "## Sectionless 0 — Scope Report", 1)
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to reject template after Section 0 anchor mutation.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
        assert "Section 0" in result.stdout
        assert "missing" in result.stdout.lower() or "absent" in result.stdout.lower()


def test_t4_combined_aggregate_passed_verb_in_summary_fails() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        injection = "\n## Audit Summary\n\nverdict: PASSED\n\n---\n"
        mutated = text.replace(
            SECTION_1_HEADING,
            injection + SECTION_1_HEADING,
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to reject combined-aggregate 'PASSED' verb per spec line 152.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
        out = result.stdout
        assert "PASSED" in out or "combined-aggregate" in out.lower()


def test_t5_missing_unaudited_split_fails() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        assert UNAUDITED_SPLIT_LINE in text, (
            "fixture assumption violated: unaudited split line not present in baseline"
        )
        mutated = text.replace(UNAUDITED_SPLIT_LINE, "", 1)
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to reject Scope Report missing the "
            "'unaudited-due-to-missing-source' split per spec line 150.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
        assert "unaudited-due-to-missing-source" in result.stdout


def test_t6_pass_fail_summary_before_section_0_fails() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        injection = (
            "\n## Audit Summary\n\nverified-against-source: PASS\n\n---\n\n"
        )
        mutated = text.replace(
            SECTION_0_H2_ANCHOR,
            injection + SECTION_0_H2_ANCHOR,
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to reject pass/fail summary placed before Section 0 "
            "(spec line 146 firm rule).\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t7_section_1_heading_byte_mutation_fails() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(
            SECTION_1_HEADING,
            "## Section 1 — Round Metadata",
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to enforce Section 1 byte-equivalence per Q5 amend "
            "(spec §3.2 line 131: Sections 1-7 stay byte-equivalent in title, "
            "ordinal label, and order).\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize("missing_field", REQUIRED_FIELDS)
def test_t8_missing_required_content_field_fails(missing_field: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        assert missing_field in text, (
            f"fixture assumption violated: field {missing_field!r} not present in baseline"
        )
        lines = text.splitlines(keepends=True)
        new_lines: list[str] = []
        dropped = False
        for line in lines:
            if not dropped and missing_field in line:
                dropped = True
                continue
            new_lines.append(line)
        assert dropped, "fixture assumption violated: no line dropped"
        TEMPLATE.write_text("".join(new_lines), encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject Scope Report missing field {missing_field!r}.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )




@pytest.mark.parametrize("missing_field", REQUIRED_FIELDS)
def test_t9_required_field_check_scoped_to_section_0(missing_field: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        section_0_pos = text.find("## Section 0 — Scope Report")
        section_1_pos = text.find("## Section 1 — Round metadata")
        assert section_0_pos != -1 and section_1_pos != -1
        section_0_block = text[section_0_pos:section_1_pos]
        assert missing_field in section_0_block, (
            f"fixture assumption violated: field {missing_field!r} missing from Section 0 baseline"
        )
        section_0_mutated = section_0_block.replace(missing_field, "REDACTED-FIELD-MARKER", 1)
        appendix_decoy = (
            f"\n\n## Appendix — documentation reference\n\n"
            f"For historical context, the Scope Report contract requires "
            f"{missing_field} to appear in every audit round.\n"
        )
        mutated = (
            text[:section_0_pos]
            + section_0_mutated
            + text[section_1_pos:]
            + appendix_decoy
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject when {missing_field!r} is missing from Section 0 "
            f"(even though the marker appears in an appendix after Section 7).\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize("missing_split", [
    "verified-against-source",
    "description-internally-consistent",
    "unaudited-due-to-missing-source",
])
def test_t10_required_split_check_scoped_to_section_0(missing_split: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        section_0_pos = text.find("## Section 0 — Scope Report")
        section_1_pos = text.find("## Section 1 — Round metadata")
        section_0_block = text[section_0_pos:section_1_pos]
        assert missing_split in section_0_block
        section_0_mutated = section_0_block.replace(missing_split, "REDACTED-SPLIT-NAME", 1)
        appendix_decoy = (
            f"\n\n## Appendix — split nomenclature\n\n"
            f"Note: the {missing_split} verdict is computed by the orchestrator.\n"
        )
        mutated = (
            text[:section_0_pos]
            + section_0_mutated
            + text[section_1_pos:]
            + appendix_decoy
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject when {missing_split!r} is missing from Section 0 "
            f"(even though the marker appears in an appendix).\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t11_target_relative_path_does_not_crash() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(LINT),
            "--target",
            "shared/templates/codex_audit_multifile_template.md",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode in (0, 1), (
        f"Expected exit 0 or 1 on relative --target; got {result.returncode}.\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert "Traceback" not in result.stderr, (
        f"Expected --target with relative path to be handled gracefully; "
        f"got Python traceback in stderr:\n{result.stderr}"
    )


@pytest.mark.parametrize(
    "passed_line",
    [
        "If zero findings, output exactly: PASSED",
        "On success: PASSED",
        "Mark the run PASSED in the manifest.",
        "Emit a single token: PASSED.",
    ],
)
def test_t27_unquoted_passed_post_section_0_fails(passed_line: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        injection = "\n\n" + passed_line + "\n\n"
        mutated = text.replace(
            SECTION_1_HEADING,
            injection + SECTION_1_HEADING,
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject bare PASSED token ({passed_line!r}) on "
            f"post-Section-0 surface. Spec line 152 forbids the combined-"
            f"aggregate verb regardless of phrasing.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "self_explanation",
    [
        '\n\nThe combined-aggregate "PASSED" verb is forbidden.\n\n',
        "\n\nUse backtick form: `PASSED` is the literal token.\n\n",
        '\n\nNote: "PASSED" appears as documentation only.\n\n',
    ],
)
def test_t28_quoted_passed_self_explanation_allowed(self_explanation: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(
            SECTION_1_HEADING,
            self_explanation + SECTION_1_HEADING,
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 0, (
            f"Expected lint to ACCEPT quoted PASSED self-explanation "
            f"({self_explanation!r}). Cap rule must allow `\"PASSED\"` and "
            f"backtick `PASSED` forms used in spec documentation prose.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "suffix",
    [
        " (draft)",
        " v2",
        ": revised",
        " — Updated",
    ],
)
def test_t26_scope_report_header_with_suffix_fails(suffix: str) -> None:
    canonical = "## Codex Audit Round N — Scope Report"
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(canonical + "\n", canonical + suffix + "\n", 1)
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject Scope Report header with suffix "
            f"{suffix!r}. The canonical bytes appear as a prefix only; the "
            f"actual heading title has changed.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t25_preamble_header_decoy_does_not_short_circuit_ordering() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        section_0_pos = text.find("## Section 0 — Scope Report")
        assert section_0_pos != -1
        decoy_block = (
            "## Documentation reference\n\n"
            "## Codex Audit Round N — Scope Report\n\n"
            "(decoy header — purely informational, real block lives below)\n\n"
            "verdict: PASS\n\n"
            "---\n\n"
        )
        mutated = text[:section_0_pos] + decoy_block + text[section_0_pos:]
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to reject verdict line between preamble decoy "
            "header and the real Scope Report content. Boundary derivation "
            "must use the Section-0-validated header, not first whole-file "
            "occurrence.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "verdict_line",
    [
        "verdict: PASS",
        "result: FAIL",
        "Final status: PASSED",
    ],
)
def test_t24_verdict_inside_fenced_block_before_canonical_header_fails(
    verdict_line: str,
) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        fence_open_match = re.search(r"^```\s*\n", text, re.MULTILINE)
        assert fence_open_match is not None, (
            "fixture assumption violated: opening fence not found"
        )
        fence_open_end = fence_open_match.end()
        mutated = (
            text[:fence_open_end]
            + verdict_line
            + "\n\n"
            + text[fence_open_end:]
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject verdict line ({verdict_line!r}) inside "
            f"the fenced Scope Report block but before the canonical header. "
            f"Spec line 146 firm rule applies regardless of fence framing — "
            f"the fence IS the prompt content sent to codex.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t22_affected_refcodes_field_required() -> None:
    field = "**Affected refcodes (description-only):**"
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        section_0_pos = text.find("## Section 0 — Scope Report")
        section_1_pos = text.find("## Section 1 — Round metadata")
        assert section_0_pos != -1 and section_1_pos != -1
        section_0_block = text[section_0_pos:section_1_pos]
        assert field in section_0_block, (
            f"fixture assumption violated: field {field!r} not present in baseline Section 0"
        )
        section_0_lines = section_0_block.splitlines(keepends=True)
        section_0_mutated = "".join(
            ln for ln in section_0_lines if field not in ln
        )
        mutated = (
            text[:section_0_pos]
            + section_0_mutated
            + text[section_1_pos:]
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject Scope Report missing field {field!r} "
            f"(spec line 142 — the required affected-refcodes disclosure).\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "verdict_line",
    [
        "verdict: PASS\n\n",
        "result: FAIL\n\n",
        "Final status: PASSED\n\n",
    ],
)
def test_t23_verdict_between_section_0_h2_and_canonical_header_fails(
    verdict_line: str,
) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        section_0_h2 = "## Section 0 — Scope Report (mandatory; v3.7.1 D2)\n"
        section_0_pos = text.find(section_0_h2)
        assert section_0_pos != -1, "fixture assumption violated"
        insert_at = section_0_pos + len(section_0_h2)
        mutated = (
            text[:insert_at]
            + "\n"
            + verdict_line
            + text[insert_at:]
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject verdict line ({verdict_line!r}) inserted "
            f"between Section 0 H2 and the canonical Scope Report header. "
            f"Spec line 146 requires Scope Report content to precede any "
            f"pass/fail summary surface.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "appended",
    [
        " (renamed)",
        " v2",
        ": revised",
        " — Round Metadata Override",
    ],
)
def test_t21_section_1_heading_with_appended_text_fails(appended: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(
            SECTION_1_HEADING + "\n",
            SECTION_1_HEADING + appended + "\n",
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject Section 1 heading mutated by appending "
            f"text ({appended!r}). The canonical bytes appear as a prefix only; "
            f"the actual heading title has changed.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "summary_block",
    [
        "\n## Audit Summary\n\nThis audit PASSED.\n\n",
        "\n## Audit Summary\n\nPASSED\n\n",
        "\n## Final Verdict\n\nThis run PASSED comprehensively.\n\n",
        "\n## Audit Summary\n\nThe audit PASSED for all dimensions.\n\n",
    ],
)
def test_t20_multi_line_audit_summary_with_passed_fails(summary_block: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(
            SECTION_1_HEADING,
            summary_block + SECTION_1_HEADING,
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject multi-line audit summary with PASSED "
            f"({summary_block!r}). Spec line 152 forbids the combined-aggregate "
            f"verb across all audit-summary surfaces.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t18_scope_report_header_prose_mention_does_not_satisfy_r1() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        section_0_pos = text.find("## Section 0 — Scope Report")
        section_1_pos = text.find("## Section 1 — Round metadata")
        assert section_0_pos != -1 and section_1_pos != -1
        section_0_block = text[section_0_pos:section_1_pos]
        section_0_mutated = section_0_block.replace(
            "## Codex Audit Round N — Scope Report",
            "## Codex Audit Round N — REDACTED",
            1,
        )
        prose_mention = (
            "\n\nNote: the required header line is "
            '`## Codex Audit Round N — Scope Report` (do not literally embed in prose).\n\n'
        )
        section_0_mutated = section_0_mutated.replace(
            "## Section 0 — Scope Report",
            "## Section 0 — Scope Report" + prose_mention,
            1,
        )
        mutated = (
            text[:section_0_pos]
            + section_0_mutated
            + text[section_1_pos:]
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to require the canonical Scope Report header to "
            "be a real heading line (not a prose mention). Substring match "
            "lets a documentation reference satisfy R1 even when the real "
            "header is missing.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "multi_word_summary",
    [
        "\n\nFinal verdict: PASSED\n\n",
        "\n\nAudit status: PASSED\n\n",
        "\n\nOverall verdict: PASSED\n\n",
        "\n\nFinal status: PASSED\n\n",
        "\n\nFinal Result: PASSED\n\n",
    ],
)
def test_t19_multi_word_verdict_key_with_passed_fails(multi_word_summary: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(
            SECTION_1_HEADING,
            multi_word_summary + SECTION_1_HEADING,
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject multi-word verdict-key + PASSED line "
            f"({multi_word_summary!r}). Spec line 152 forbids the verb "
            f"regardless of how many words the key has.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "summary_block",
    [
        "\n## Audit Summary\n\nOverall status: PASSED\n\n---\n",
        "\n## Audit Summary\n\nResult: PASSED\n\n---\n",
        "\n## Audit Summary\n\nFinal: PASSED\n\n---\n",
    ],
)
def test_t16_non_verdict_key_with_passed_fails(summary_block: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        mutated = text.replace(
            SECTION_1_HEADING,
            summary_block + SECTION_1_HEADING,
            1,
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject combined-aggregate 'PASSED' under non-verdict key "
            f"({summary_block!r}). Spec line 152 forbids the verb regardless of the key.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.mark.parametrize(
    "bare_verdict_line",
    [
        "verdict: PASS\n\n",
        "overall: FAIL\n\n",
        "result: PASSED\n\n",
        "final status: PASS\n\n",
    ],
)
def test_t17_bare_verdict_before_section_0_fails(bare_verdict_line: str) -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        section_0_pos = text.find("## Section 0 — Scope Report")
        assert section_0_pos != -1
        mutated = (
            text[:section_0_pos]
            + bare_verdict_line
            + text[section_0_pos:]
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            f"Expected lint to reject bare verdict line before Section 0 "
            f"({bare_verdict_line!r}). Spec line 146 firm rule: Scope Report "
            f"must appear BEFORE any pass/fail summary, regardless of heading framing.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t15_forbidden_passed_verb_inside_fenced_block_fails() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        fence_start = text.find("```\n## Codex Audit Round N — Scope Report")
        assert fence_start != -1, (
            "fixture assumption violated: canonical fenced Scope Report header missing"
        )
        injection_target = "## Codex Audit Round N — Scope Report\n\n"
        injection_pos = text.find(injection_target, fence_start)
        assert injection_pos != -1
        insert_at = injection_pos + len(injection_target)
        mutated = (
            text[:insert_at]
            + "verdict: PASSED\n\n"
            + text[insert_at:]
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to reject combined-aggregate 'PASSED' verb even "
            "inside a fenced code block (the fenced content IS the prompt "
            "codex sees). Spec line 152 forbids the combined-aggregate verb "
            "anywhere in the audit summary surface.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t13_section_1_decoy_inside_fence_does_not_satisfy_invariant() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        renamed = text.replace(
            "## Section 1 — Round metadata",
            "## Section 1 — Round Metadata",
            1,
        )
        decoy_fence = (
            "\n\n## Appendix — historical example\n\n"
            "```\n"
            "## Section 1 — Round metadata\n"
            "Sample round metadata content (decoy).\n"
            "```\n"
        )
        TEMPLATE.write_text(renamed + decoy_fence, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to enforce Section 1 byte-equivalence at top level, "
            "rejecting decoy heading inside a fenced block.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t14_scope_report_header_decoy_in_preamble_does_not_satisfy_r1() -> None:
    with _Snapshot(TEMPLATE):
        text = _baseline_text()
        preamble_decoy = (
            "## Preamble historical reference\n\n"
            "```\n"
            "## Codex Audit Round N — Scope Report\n"
            "(decoy: this is documentation, not the live block)\n"
            "```\n\n"
        )
        section_0_pos = text.find("## Section 0 — Scope Report")
        assert section_0_pos != -1
        section_1_pos = text.find("## Section 1 — Round metadata")
        section_0_block = text[section_0_pos:section_1_pos]
        section_0_mutated = section_0_block.replace(
            "## Codex Audit Round N — Scope Report",
            "## Codex Audit Round N — REDACTED",
            1,
        )
        mutated = (
            text[:section_0_pos]
            + section_0_mutated
            + text[section_1_pos:]
        )
        section_0_pos_after = mutated.find("## Section 0 — Scope Report")
        mutated = (
            mutated[:section_0_pos_after]
            + preamble_decoy
            + mutated[section_0_pos_after:]
        )
        TEMPLATE.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Expected lint to enforce SCOPE_REPORT_HEADER presence inside "
            "Section 0, rejecting preamble decoy that satisfies whole-file find().\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_t12_target_outside_repo_does_not_crash(tmp_path) -> None:
    fixture = tmp_path / "fake_template.md"
    fixture.write_text(
        "# Test\n\n"
        "## Section 0 — Scope Report\n\n"
        "```\n"
        "## Codex Audit Round N — Scope Report\n\n"
        "**Total entries audited:** <N>\n"
        "**Entries with retrieved original source:** <N>\n"
        "**Entries description-only (no retrieved source):** <N>\n"
        "**Audit scope warning:** test\n"
        "```\n\n"
        "verified-against-source\n"
        "description-internally-consistent\n"
        "unaudited-due-to-missing-source\n\n"
        "## Section 1 — Round metadata\n\n"
        "body\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(LINT), "--target", str(fixture)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert "Traceback" not in result.stderr, (
        f"Expected --target outside the repo to be handled gracefully; "
        f"got Python traceback in stderr:\n{result.stderr}"
    )
    assert result.returncode in (0, 1), (
        f"Expected deterministic exit code; got {result.returncode}"
    )
