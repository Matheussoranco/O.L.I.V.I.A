from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LINT = REPO_ROOT / "scripts" / "check_v3_6_8_cite_provenance_pipeline.py"
TARGET = REPO_ROOT / "academic-pipeline" / "agents" / "pipeline_orchestrator_agent.md"

FINALIZER_HEADING = "## Cite-Time Provenance Finalizer (v3.7.1)"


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
    assert "pipeline_orchestrator_agent.md" in result.stdout




def test_finalizer_subsection_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        assert FINALIZER_HEADING in text, "fixture missing finalizer heading"
        mutated = text.replace(
            FINALIZER_HEADING,
            "## (former finalizer heading)",
            1,
        )
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "Removing the finalizer subsection must hard-fail; "
            f"got rc={result.returncode}\nstdout:\n{result.stdout}"
        )
        assert "Cite-Time Provenance Finalizer" in result.stdout or "finalizer" in result.stdout.lower()




def test_high_warn_row_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "UNVERIFIED CITATION — NO ORIGINAL"
        assert marker in text, f"fixture missing row-1 marker {marker!r}"
        mutated = text.replace(marker, "REDACTED-ROW-1", 1)
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "HIGH" in result.stdout or "row 1" in result.stdout.lower() or "NO ORIGINAL" in result.stdout


def test_med_warn_row_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "UNVERIFIED CITATION — AI HAS NOT CROSS-CHECKED"
        assert marker in text, f"fixture missing row-2 marker {marker!r}"
        mutated = text.replace(marker, "REDACTED-ROW-2", 1)
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "MED" in result.stdout or "CROSS-CHECKED" in result.stdout or "row 2" in result.stdout.lower()


def test_low_warn_row_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "LOW-WARN"
        assert marker in text, f"fixture missing row-3 marker {marker!r}"
        mutated = text.replace(marker, "REDACTED-ROW-3")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "LOW" in result.stdout or "row 3" in result.stdout.lower() or "LOW-WARN" in result.stdout


def test_ok_row_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "<!--ref:slug ok-->"
        assert marker in text, f"fixture missing row-4 marker {marker!r}"
        mutated = text.replace(marker, "<!--ref:slug-redacted-->")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "ok" in result.stdout.lower() or "row 4" in result.stdout.lower() or "<!--ref:slug ok-->" in result.stdout




def test_idempotency_clause_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "idempotent"
        assert marker in text, "fixture missing idempotency marker"
        mutated = text.replace(marker, "non-deterministic")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "idempot" in result.stdout.lower()




def test_revision_loop_preservation_clause_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "do not invalidate"
        assert marker in text, "fixture missing revision-loop preservation phrase"
        mutated = text.replace(marker, "are reset and re-resolved", 1)
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "revision" in result.stdout.lower() or "invalidate" in result.stdout.lower()




def test_low_warn_matrix_drift_with_promotion_paragraph_intact_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        matrix_marker = "<!--ref:slug LOW-WARN-->"
        assert matrix_marker in text, "fixture missing matrix-row LOW-WARN marker"
        mutated = text.replace(matrix_marker, "<!--ref:slug LOW-WARNING-->")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R1 P2-1: matrix-row drift on LOW-WARN marker must fail "
            "the lint even when promotion-paragraph LOW-WARN is intact"
        )


def test_low_warn_per_section_checklist_clause_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "per-section pre-finalization checklist"
        assert marker in text, "fixture missing matrix-row checklist phrase"
        mutated = text.replace(marker, "global checklist")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R2 P2: matrix-row-only `per-section pre-finalization "
            "checklist` mutation must fail the lint"
        )


def test_ok_matrix_row_canonical_clause_drift_caught() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "**OK**: replace with"
        assert marker in text, "fixture missing OK matrix-row clause"
        mutated = text.replace(marker, "OK: clear with")
        assert "<!--ref:slug ok-->" in mutated, (
            "fixture invariant violated: promotion paragraph lost"
        )
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R3 P2-1: matrix-row OK canonical clause drift must fail "
            f"the lint; got rc={result.returncode}"
        )


def test_rescind_affordance_clause_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "/ars-unmark-read"
        assert marker in text, "fixture missing /ars-unmark-read mention"
        mutated = text.replace(marker, "/ars-rescind")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R3 P2-2: removing /ars-unmark-read must fail the lint"
        )


def test_demote_language_clause_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "demot"
        assert marker in text, "fixture missing demot* language"
        mutated = text.replace(marker, "REDACT")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1, (
            "R3 P2-2: removing demote/demotion language must fail the lint"
        )


def test_med_warn_row_wildcard_human_read_caught() -> None:
    text = TARGET.read_text(encoding="utf-8")
    import re as _re
    pos = text.find("UNVERIFIED CITATION — AI HAS NOT CROSS-CHECKED")
    assert pos != -1, "fixture missing MED WARN phrase"
    line_start = text.rfind("\n", 0, pos) + 1
    line_end = text.index("\n", pos)
    row = text[line_start:line_end]
    parts = [p.strip() for p in row.split("|")]
    assert len(parts) >= 5, f"expected ≥5 |-delimited parts in MED row, got {parts}"
    col3 = parts[3]
    assert col3 == "—", (
        f"R3 P1: MED WARN row's `human_read_source` column must be `—` "
        f"(wildcard) so the matrix is total over the 8 input combinations; "
        f"got {col3!r}. Spec line 177 wrote `false` but that leaves "
        f"`(true, false, true)` undefined — the wildcard fix is intentional."
    )


def test_low_warn_promotion_paragraph_alone_does_not_satisfy_matrix_row() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        assert "per-section pre-finalization checklist" in text
        mutated = text.replace(
            "per-section pre-finalization checklist",
            "global checklist",
        )
        assert "per-section checklist" in mutated, (
            "fixture invariant violated: promotion paragraph lost"
        )
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1


def test_peer_file_join_clause_missing_fails() -> None:
    with _Snapshot(TARGET):
        text = TARGET.read_text(encoding="utf-8")
        marker = "human_read_log.yaml"
        assert marker in text, f"fixture missing peer-file marker {marker!r}"
        mutated = text.replace(marker, "human_read_data.json")
        TARGET.write_text(mutated, encoding="utf-8")
        result = _run_lint()
        assert result.returncode == 1
        assert "human_read" in result.stdout.lower() or "peer" in result.stdout.lower() or "human_read_log" in result.stdout
