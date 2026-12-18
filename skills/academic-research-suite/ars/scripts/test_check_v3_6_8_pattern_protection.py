from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LINT = REPO_ROOT / "scripts" / "check_v3_6_8_pattern_protection.py"
V3_6_7_MANIFEST = REPO_ROOT / "scripts" / "v3_6_7_inversion_manifest.json"
V3_6_8_MANIFEST = REPO_ROOT / "scripts" / "v3_6_8_inversion_manifest.json"

TARGET_AGENT = REPO_ROOT / "deep-research" / "agents" / "synthesis_agent.md"
PROTECTION_MARKER = "## PATTERN PROTECTION (v3.6.7)"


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




def test_happy_path_passes_on_clean_tree() -> None:
    result = _run_lint()
    assert result.returncode == 0, (
        f"Expected exit 0 on clean tree, got {result.returncode}.\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert "PASSED" in result.stdout
    assert "synthesis_agent.md" in result.stdout
    assert "research_architect_agent.md" in result.stdout
    assert "report_compiler_agent.md" in result.stdout


def test_mutation_inside_v3_6_7_block_fails() -> None:
    with _Snapshot(TARGET_AGENT):
        text = TARGET_AGENT.read_text(encoding="utf-8")
        pos = text.find(PROTECTION_MARKER)
        assert pos != -1, "marker missing in test fixture (test would be vacuous)"
        nl = text.index("\n", pos)
        mutated = text[:nl] + " " + text[nl:]
        TARGET_AGENT.write_text(mutated, encoding="utf-8")

        result = _run_lint()
        assert result.returncode == 1
        assert "BYTE-EQUIVALENCE FAIL" in result.stdout
        assert "synthesis_agent.md" in result.stdout
        assert "v3.7.1 boundary rule violated" in result.stdout


def test_appending_new_h2_directly_after_eof_newline_passes() -> None:
    with _Snapshot(TARGET_AGENT):
        text = TARGET_AGENT.read_text(encoding="utf-8")
        assert text.endswith("\n"), "fixture assumption (file ends with newline) violated"
        appended = text + "## Two-Layer Citation Emission (v3.7.1 placeholder)\n\nbody\n"
        TARGET_AGENT.write_text(appended, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 0, (
            f"Appending H2 directly after EOF newline must keep byte-"
            f"equivalence; lint should PASS.\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def test_inserting_blank_line_between_v367_and_step3a_blocks_fails() -> None:
    with _Snapshot(TARGET_AGENT):
        text = TARGET_AGENT.read_text(encoding="utf-8")
        marker_step3a = "## Two-Layer Citation Emission (v3.7.1)"
        idx = text.find(marker_step3a)
        assert idx != -1, (
            "fixture missing Step 3a block; cannot test boundary contract"
        )
        mutated = text[:idx] + "\n" + text[idx:]
        TARGET_AGENT.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Inserting a blank line between v3.6.7 and Step 3a blocks must "
            "trigger SHA mismatch (the blank line bytes fall inside the "
            "v3.6.7 extractor range). If this test fails, the contract for "
            "Step 3a's no-blank-line boundary has weakened and v3.7.1 "
            "boundary rule is at risk."
        )
        assert "BYTE-EQUIVALENCE FAIL" in result.stdout


def test_v3_6_8_manifest_scope_must_be_correct() -> None:
    with _Snapshot(V3_6_8_MANIFEST):
        data = json.loads(V3_6_8_MANIFEST.read_text(encoding="utf-8"))
        data["scope"] = "v3.6.7-only"
        V3_6_8_MANIFEST.write_text(json.dumps(data), encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "v3.6.8-only" in result.stdout
        assert "scope" in result.stdout


def test_v3_6_8_manifest_files_must_be_list() -> None:
    with _Snapshot(V3_6_8_MANIFEST):
        V3_6_8_MANIFEST.write_text(
            json.dumps({"scope": "v3.6.8-only", "files": "not-a-list"}),
            encoding="utf-8",
        )
        result = _run_lint()
        assert result.returncode == 1
        assert "list of strings" in result.stdout


def test_pr1_initial_state_empty_files_list_is_ok() -> None:
    with _Snapshot(V3_6_8_MANIFEST):
        V3_6_8_MANIFEST.write_text(
            json.dumps({"scope": "v3.6.8-only", "files": []}),
            encoding="utf-8",
        )
        result = _run_lint()
        assert result.returncode == 0, (
            f"Empty v3.6.8 'files' list is the expected PR-1 state and must "
            f"NOT block the lint.\nstdout:\n{result.stdout}"
        )


def test_v3_6_7_manifest_deletion_hard_fails() -> None:
    with _Snapshot(V3_6_7_MANIFEST):
        V3_6_7_MANIFEST.unlink()
        result = _run_lint()
        assert result.returncode == 1
        assert (
            "v3.6.7 manifest" in result.stdout
            and ("missing" in result.stdout or "guard" in result.stdout)
        ), f"Expected manifest-missing error; got: {result.stdout}"


def test_v3_6_8_manifest_deletion_hard_fails() -> None:
    with _Snapshot(V3_6_8_MANIFEST):
        V3_6_8_MANIFEST.unlink()
        result = _run_lint()
        assert result.returncode == 1
        assert "v3.6.8 manifest missing" in result.stdout


def test_heading_prefix_mutation_is_caught() -> None:
    with _Snapshot(TARGET_AGENT):
        text = TARGET_AGENT.read_text(encoding="utf-8")
        mutated = text.replace(
            "## PATTERN PROTECTION (v3.6.7)",
            "### PATTERN PROTECTION (v3.6.7)",
            1,
        )
        assert mutated != text, "heading-mutation fixture failed to apply"
        TARGET_AGENT.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Heading-prefix mutation must be caught by the SHA gate "
            "(round-3 codex P2 closure)."
        )
        assert "BYTE-EQUIVALENCE FAIL" in result.stdout


def test_extractor_includes_heading_prefix_bytes() -> None:
    from scripts.check_v3_6_8_pattern_protection import _extract_block_bytes
    h2_bytes_in = "prelude\n\n## PATTERN PROTECTION (v3.6.7)\n\nbody1\n".encode("utf-8")
    h3_bytes_in = "prelude\n\n### PATTERN PROTECTION (v3.6.7)\n\nbody1\n".encode("utf-8")
    h2_bytes = _extract_block_bytes(h2_bytes_in)
    h3_bytes = _extract_block_bytes(h3_bytes_in)
    assert h2_bytes is not None and h3_bytes is not None
    assert h2_bytes != h3_bytes, (
        "heading prefix must be inside the byte range; H2 vs H3 "
        "should produce different SHAs"
    )
    assert h2_bytes.startswith(b"## PATTERN")
    assert h3_bytes.startswith(b"### PATTERN")


def test_prose_mention_does_not_truncate_block_range() -> None:
    from scripts.check_v3_6_8_pattern_protection import _extract_block_bytes
    text = (
        "## Two-Layer Citation Emission (v3.7.1)\n"
        "\n"
        "This relates to the existing PATTERN PROTECTION (v3.6.7) block.\n"
        "\n"
        "## PATTERN PROTECTION (v3.6.7)\n"
        "\n"
        "real block body line 1\n"
        "real block body line 2\n"
    ).encode("utf-8")
    block = _extract_block_bytes(text)
    assert block is not None
    assert block.startswith(b"## PATTERN PROTECTION (v3.6.7)\n"), (
        f"Round-10 anchor broken; block doesn't start at heading: {block!r}"
    )
    assert b"real block body line 1" in block
    assert b"real block body line 2" in block
    assert b"This relates to" not in block
    assert b"Two-Layer Citation Emission" not in block


def test_prose_mention_of_marker_does_not_misanchor_extractor() -> None:
    from scripts.check_v3_6_8_pattern_protection import _extract_block_bytes
    text = (
        "## Two-Layer Citation Emission (v3.7.1)\n"
        "\n"
        "This section relates to the existing PATTERN PROTECTION (v3.6.7) "
        "block by extending its invariant set. Note that the prose mention "
        "above must NOT misanchor the v3.7.1 SHA gate's extractor.\n"
        "\n"
        "## PATTERN PROTECTION (v3.6.7)\n"
        "\n"
        "real block body\n"
    ).encode("utf-8")
    block = _extract_block_bytes(text)
    assert block is not None
    assert block.startswith(b"## PATTERN PROTECTION (v3.6.7)\n"), (
        f"Extractor anchored on prose mention instead of heading; got: {block!r}"
    )
    assert b"real block body" in block
    assert b"This section relates to" not in block, (
        "Extractor swallowed prose; round-9 anchor regex broken"
    )


def test_extractor_strips_only_file_level_bom_not_block_level() -> None:
    from scripts.check_v3_6_8_pattern_protection import _extract_block_bytes
    BOM = b"\xef\xbb\xbf"
    base = "prelude\n\n## PATTERN PROTECTION (v3.6.7)\n\nbody\n".encode("utf-8")
    file_bom_in = BOM + base
    block_bom_in = (
        "prelude\n\n".encode("utf-8")
        + BOM
        + "## PATTERN PROTECTION (v3.6.7)\n\nbody\n".encode("utf-8")
    )
    base_block = _extract_block_bytes(base)
    file_bom_block = _extract_block_bytes(file_bom_in)
    block_bom_block = _extract_block_bytes(block_bom_in)
    assert base_block is not None
    assert file_bom_block == base_block, (
        "File-level BOM (byte 0) MUST be stripped per spec § Step 0; got: "
        f"file_bom_block={file_bom_block!r} vs base_block={base_block!r}"
    )
    assert block_bom_block != base_block, (
        "BOM inserted before the heading (mid-file) MUST stay in the hashed "
        "range so the gate catches it (round-8 codex P2 closure). "
        f"block_bom_block={block_bom_block!r} vs base_block={base_block!r}"
    )


def test_bom_before_heading_attack_caught_by_lint() -> None:
    BOM = b"\xef\xbb\xbf"
    with _Snapshot(TARGET_AGENT):
        original = TARGET_AGENT.read_bytes()
        marker = b"## PATTERN PROTECTION (v3.6.7)"
        idx = original.find(marker)
        assert idx >= 0, "fixture missing marker"
        mutated = original[:idx] + BOM + original[idx:]
        TARGET_AGENT.write_bytes(mutated)
        result = _run_lint()
        assert result.returncode == 1, (
            "BOM-before-heading mutation must be caught by the SHA gate "
            "(round-8 codex P2 closure)."
        )
        assert (
            "BYTE-EQUIVALENCE FAIL" in result.stdout
            or "marker missing at PR HEAD" in result.stdout
        ), f"Expected gate rejection; got: {result.stdout}"


def test_anti_self_baseline_guard_rejects_manifest_mutation_in_pr(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_BASE_REF", "main")
    with _Snapshot(V3_6_7_MANIFEST):
        text = V3_6_7_MANIFEST.read_text(encoding="utf-8")
        mutated = text.replace(
            '"rationale_doc"',
            '"rationale_doc_mutated_for_test"',
            1,
        )
        assert mutated != text, "mutation fixture failed to apply"
        V3_6_7_MANIFEST.write_text(mutated, encoding="utf-8")

        result = _run_lint()
        assert result.returncode == 1, (
            "Guard MUST refuse to run when v3.6.7 manifest is modified in the "
            "PR (otherwise the SHA gate would self-baseline)."
        )
        assert "anti-self-baseline guard" in result.stdout
        assert (
            "manifest bytes differ" in result.stdout
            or "manifest touched by" in result.stdout
        ), f"Expected guard rejection; got: {result.stdout}"


def test_anti_self_baseline_guard_history_scan_called(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_BASE_REF", "main")
    from scripts import check_v3_6_8_pattern_protection as mod

    real_run_git = mod._run_git
    fake_log_output = "abcdef1234567890" * 1

    def patched_run_git(args, cwd=None):
        if (
            len(args) >= 2
            and args[0] == "log"
            and any("v3_6_7_inversion_manifest.json" in a for a in args)
            and args[1] == "--format=%H"
        ):
            return 0, fake_log_output, ""
        return real_run_git(args, cwd=cwd) if cwd is not None else real_run_git(args)

    monkeypatch.setattr(mod, "_run_git", patched_run_git)
    ok, err = mod._v3_6_7_manifest_unchanged_in_pr()
    assert ok is False, "Guard must reject when history scan finds touching commits"
    assert err and "manifest touched by" in err
    assert "round-2 + round-4 codex P2 closure" in err


def test_v3_6_7_marker_removed_at_head_fails() -> None:
    with _Snapshot(TARGET_AGENT):
        text = TARGET_AGENT.read_text(encoding="utf-8")
        mutated = text.replace(PROTECTION_MARKER, "## (former pattern protection heading)")
        assert mutated != text, "test fixture failed to apply mutation"
        TARGET_AGENT.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "marker missing at PR HEAD" in result.stdout




def test_strip_file_bom_only_at_byte_zero() -> None:
    from scripts.check_v3_6_8_pattern_protection import _strip_file_bom
    assert _strip_file_bom(b"\xef\xbb\xbfhello") == b"hello"
    assert _strip_file_bom(b"hello") == b"hello"
    assert _strip_file_bom(b"\xe4\xb8\xad\xe6\x96\x87") == b"\xe4\xb8\xad\xe6\x96\x87"
    assert _strip_file_bom(b"hi\xef\xbb\xbfworld") == b"hi\xef\xbb\xbfworld"


def test_sha256_helper_matches_hashlib() -> None:
    import hashlib
    from scripts.check_v3_6_8_pattern_protection import _sha256
    assert _sha256(b"abc") == hashlib.sha256(b"abc").hexdigest()



TWO_LAYER_BLOCK_MARKER = "## Two-Layer Citation Emission (v3.7.1)"

STEP3A_AGENT_PATHS = [
    "deep-research/agents/synthesis_agent.md",
    "academic-paper/agents/draft_writer_agent.md",
    "deep-research/agents/report_compiler_agent.md",
]


def _agent_path(rel: str) -> Path:
    return REPO_ROOT / rel


def test_step3a_each_manifest_agent_carries_two_layer_block() -> None:
    for rel in STEP3A_AGENT_PATHS:
        text = _agent_path(rel).read_text(encoding="utf-8")
        assert TWO_LAYER_BLOCK_MARKER in text, (
            f"{rel} missing '{TWO_LAYER_BLOCK_MARKER}' heading; Step 3a "
            f"requires every manifest-listed agent to carry the prompt block"
        )


def test_step3a_lint_passes_on_clean_tree() -> None:
    result = _run_lint()
    assert result.returncode == 0, (
        f"Step 3a invariants must pass on clean tree.\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert "PASSED" in result.stdout
    for rel in STEP3A_AGENT_PATHS:
        agent_basename = Path(rel).name
        assert agent_basename in result.stdout, (
            f"Step 3a lint output must mention {agent_basename}; got:\n{result.stdout}"
        )


def test_step3a_v3_6_8_manifest_lists_three_agents() -> None:
    data = json.loads(V3_6_8_MANIFEST.read_text(encoding="utf-8"))
    assert data["scope"] == "v3.6.8-only"
    files = data["files"]
    for rel in STEP3A_AGENT_PATHS:
        assert rel in files, (
            f"v3.6.8 manifest 'files' must contain {rel} after Step 3a populates"
        )


def test_step3a_invariant_i_two_layer_form_required() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1, "fixture missing two-layer block (test vacuous)"
        import re as _re
        next_h_re = _re.compile(r"(?m)^[ \t]*#{1,3}[ \t]+")
        next_h = next_h_re.search(text, block_pos + len(TWO_LAYER_BLOCK_MARKER))
        block_end = next_h.start() if next_h else len(text)
        block_scope = text[block_pos:block_end]
        mutated_scope = block_scope.replace("<!--ref:", "<!--XXXX:")
        assert mutated_scope != block_scope, (
            "block must contain at least one `<!--ref:` literal (invariant i)"
        )
        target.write_text(text[:block_pos] + mutated_scope + text[block_end:], encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Removing `<!--ref:` from the block must trigger invariant (i) "
            f"failure; got rc={result.returncode}\nstdout:\n{result.stdout}"
        )
        assert "two-layer" in result.stdout.lower() or "<!--ref:" in result.stdout


def _inject_into_block_body(target: Path, injection: str) -> None:
    text = target.read_text(encoding="utf-8")
    block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
    assert block_pos != -1, (
        f"fixture missing two-layer block in {target.name}"
    )
    eol = text.index("\n", block_pos)
    target.write_text(text[: eol + 1] + injection + text[eol + 1:], encoding="utf-8")


def test_step3a_invariant_ii_finalizer_mention_forbidden() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        _inject_into_block_body(
            target,
            "\nThe finalizer will resolve these markers downstream.\n",
        )
        result = _run_lint()
        assert result.returncode == 1, (
            "Inserting 'finalizer' inside the block must trigger invariant "
            f"(ii) failure; got rc={result.returncode}\nstdout:\n{result.stdout}"
        )
        assert "finalizer" in result.stdout.lower() or "partial-inversion" in result.stdout.lower()


def test_step3a_invariant_ii_orchestrator_mention_forbidden() -> None:
    target = _agent_path("academic-paper/agents/draft_writer_agent.md")
    with _Snapshot(target):
        _inject_into_block_body(
            target,
            "\nThe orchestrator dispatches the next stage of the pipeline.\n",
        )
        result = _run_lint()
        assert result.returncode == 1
        assert "orchestrator" in result.stdout.lower() or "partial-inversion" in result.stdout.lower()


def test_step3a_invariant_ii_stage_gate_mention_forbidden() -> None:
    target = _agent_path("deep-research/agents/report_compiler_agent.md")
    with _Snapshot(target):
        _inject_into_block_body(
            target,
            "\nThe stage gate inspects this output before publication.\n",
        )
        result = _run_lint()
        assert result.returncode == 1
        assert "stage gate" in result.stdout.lower() or "partial-inversion" in result.stdout.lower()


def test_step3a_invariant_iii_frontmatter_read_instruction_forbidden() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        mutated = (
            text[: nl]
            + "\n\nBefore emitting, read the entry frontmatter to look up the slug.\n"
            + text[nl:]
        )
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "A frontmatter-read instruction inside the block must trigger "
            f"invariant (iii) failure; got rc={result.returncode}\nstdout:\n{result.stdout}"
        )
        assert "frontmatter" in result.stdout.lower()


def test_step3a_block_missing_from_manifest_agent_fails() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        assert TWO_LAYER_BLOCK_MARKER in text
        mutated = text.replace(
            TWO_LAYER_BLOCK_MARKER,
            "## (former two-layer block heading)",
            1,
        )
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Block absence from manifest agent must hard-fail; "
            f"got rc={result.returncode}\nstdout:\n{result.stdout}"
        )
        assert "Two-Layer Citation Emission" in result.stdout or "block missing" in result.stdout.lower()


def test_step3a_invariant_iii_unrelated_negation_does_not_bless_read_instruction() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        injection = (
            "\n\nNever guess. Always read the entry frontmatter "
            "to find the slug.\n"
        )
        mutated = text[: nl] + injection + text[nl:]
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R1 P1-2: a sentence with unrelated negation must NOT bless a "
            f"positive read-frontmatter instruction; got rc={result.returncode}\n"
            f"stdout:\n{result.stdout}"
        )
        assert "frontmatter" in result.stdout.lower()


def test_step3a_invariant_iii_front_matter_two_word_variant_caught() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        injection = "\n\nIf needed, read the entry's front matter for the slug.\n"
        mutated = text[: nl] + injection + text[nl:]
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R1 P1-3: `front matter` (two-word) variant must be caught"
        )
        assert "front" in result.stdout.lower()


def test_step3a_invariant_iii_front_dash_matter_variant_caught() -> None:
    target = _agent_path("academic-paper/agents/draft_writer_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        injection = "\n\nIf needed, read the entry's front-matter for the slug.\n"
        mutated = text[: nl] + injection + text[nl:]
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R1 P1-3: `front-matter` (hyphenated) variant must be caught"
        )


def test_step3a_invariant_iii_wrapped_read_instruction_caught() -> None:
    target = _agent_path("deep-research/agents/report_compiler_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        injection = "\n\n- read the entry's full\n  frontmatter to find the slug\n"
        mutated = text[: nl] + injection + text[nl:]
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R1 P1-3: line-wrapped read-frontmatter instruction must be caught"
        )


def test_step3a_invariant_iii_canonical_negation_still_passes() -> None:
    result = _run_lint()
    assert result.returncode == 0, (
        f"Canonical 'NEVER read the entry frontmatter' must pass invariant "
        f"(iii); got rc={result.returncode}\nstdout:\n{result.stdout}"
    )


def test_step3a_duplicate_block_rejected() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        duplicate = (
            "\n## Two-Layer Citation Emission (v3.7.1)\n\n"
            "duplicate body — this should be caught\n"
        )
        target.write_text(text + duplicate, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R1 P2: duplicate canonical Two-Layer Citation Emission heading "
            "must be rejected"
        )
        assert "exactly one" in result.stdout.lower() or "duplicate" in result.stdout.lower() or "headings found" in result.stdout.lower()


def test_step3a_invariant_iii_bullet_boundary_is_clause_terminator() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        injection = (
            "\n\n- NEVER skip\n"
            "- read the entry frontmatter to find the slug\n"
        )
        mutated = text[: nl] + injection + text[nl:]
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R2 P1-A: bullet boundary must terminate the negation window; "
            "got rc=" + str(result.returncode) + "\nstdout:\n" + result.stdout
        )


def test_step3a_invariant_ii_finalizer_agent_substring_caught() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        injection = (
            "\n\nThe markers are consumed by cite_provenance_finalizer_agent "
            "downstream.\n"
        )
        mutated = text[: nl] + injection + text[nl:]
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R2 P1-B: `cite_provenance_finalizer_agent` must be flagged "
            "(identifier-aware boundary, underscore as boundary)"
        )
        assert "finalizer" in result.stdout.lower() or "partial-inversion" in result.stdout.lower()


def test_step3a_invariant_ii_terminal_gate_agent_substring_caught() -> None:
    target = _agent_path("academic-paper/agents/draft_writer_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        block_pos = text.find(TWO_LAYER_BLOCK_MARKER)
        assert block_pos != -1
        nl = text.index("\n", block_pos)
        injection = (
            "\n\nThe `cite_provenance_terminal_gate_agent` will inspect "
            "this output before publication.\n"
        )
        mutated = text[: nl] + injection + text[nl:]
        target.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R2 P1-B: `cite_provenance_terminal_gate_agent` must be flagged"
        )


def test_step3a_h3_same_title_duplicate_rejected() -> None:
    target = _agent_path("deep-research/agents/report_compiler_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        duplicate_h3 = (
            "\n### Two-Layer Citation Emission (v3.7.1)\n\n"
            "duplicate body — H3 typo or attack\n"
        )
        target.write_text(text + duplicate_h3, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R2 P2: H3 same-title heading must be rejected as a duplicate"
        )
        assert (
            "headings found" in result.stdout.lower()
            or "exactly one" in result.stdout.lower()
        )


def test_step3a_invariant_ii_plural_finalizers_caught() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        _inject_into_block_body(
            target,
            "\nThe finalizers will resolve markers downstream.\n",
        )
        result = _run_lint()
        assert result.returncode == 1
        assert "finalizer" in result.stdout.lower() or "partial-inversion" in result.stdout.lower()


def test_step3a_invariant_ii_plural_orchestrators_caught() -> None:
    target = _agent_path("academic-paper/agents/draft_writer_agent.md")
    with _Snapshot(target):
        _inject_into_block_body(
            target,
            "\nMultiple orchestrators dispatch the next stage.\n",
        )
        result = _run_lint()
        assert result.returncode == 1


def test_step3a_invariant_ii_plural_resolvers_caught() -> None:
    target = _agent_path("deep-research/agents/report_compiler_agent.md")
    with _Snapshot(target):
        _inject_into_block_body(
            target,
            "\nThe resolvers process this output.\n",
        )
        result = _run_lint()
        assert result.returncode == 1


def test_step3a_invariant_iii_function_call_read_frontmatter_caught() -> None:
    target = _agent_path("deep-research/agents/synthesis_agent.md")
    with _Snapshot(target):
        _inject_into_block_body(
            target,
            "\nCall read_frontmatter() to discover the slug.\n",
        )
        result = _run_lint()
        assert result.returncode == 1, (
            "R3 P1-C: function-style `read_frontmatter()` must be flagged "
            f"under invariant (iii); got rc={result.returncode}\n"
            f"stdout:\n{result.stdout}"
        )
        assert "frontmatter" in result.stdout.lower() or "front" in result.stdout.lower()


def test_step3a_heading_drift_with_trailing_text_rejected() -> None:
    target = _agent_path("academic-paper/agents/draft_writer_agent.md")
    with _Snapshot(target):
        text = target.read_text(encoding="utf-8")
        drift_block = (
            "\n### Two-Layer Citation Emission (v3.7.1) — extended\n\n"
            "The finalizer will resolve markers.\n"
        )
        target.write_text(text + drift_block, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R3 P1-A: heading drift `### Two-Layer ... — extended` must be "
            f"rejected as duplicate-by-drift; got rc={result.returncode}\n"
            f"stdout:\n{result.stdout}"
        )
        assert "drift" in result.stdout.lower() or "duplicate" in result.stdout.lower()


def test_step3a_block_addition_does_not_break_v3_6_7_sha_gate() -> None:
    result = _run_lint()
    assert result.returncode == 0
    assert "[v3.7.1 SHA gate] PASSED" in result.stdout
