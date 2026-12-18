from __future__ import annotations

import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

from scripts.check_v3_8_annotation_literal_sync import (
    _annotation_prefix,
    _extract_refuse_block,
)


REPO_ROOT = Path(__file__).resolve().parent.parent
LINT_SCRIPT = REPO_ROOT / "scripts" / "check_v3_8_annotation_literal_sync.py"


class AnnotationPrefixHelperTest(unittest.TestCase):
    def test_plain_closed_literal_keeps_closing_bracket(self) -> None:
        self.assertEqual(
            _annotation_prefix("[HIGH-WARN-CLAIM-NOT-SUPPORTED]"),
            "[HIGH-WARN-CLAIM-NOT-SUPPORTED]",
        )

    def test_interpolated_parenthesized_variable_cuts_at_space_paren(self) -> None:
        self.assertEqual(
            _annotation_prefix(
                "[HIGH-WARN-NEGATIVE-CONSTRAINT-VIOLATION ({violated_constraint_id})]"
            ),
            "[HIGH-WARN-NEGATIVE-CONSTRAINT-VIOLATION",
        )

    def test_em_dash_contextual_suffix_cuts_at_space_emdash(self) -> None:
        self.assertEqual(
            _annotation_prefix(
                "[HIGH-WARN-CLAIM-AUDIT-ANCHORLESS — v3.7.3 R-L3-1-A VIOLATION REACHED AUDIT]"
            ),
            "[HIGH-WARN-CLAIM-AUDIT-ANCHORLESS",
        )

    def test_interpolated_uncited_constraint_violation_prefix(self) -> None:
        self.assertEqual(
            _annotation_prefix(
                "[HIGH-WARN-CONSTRAINT-VIOLATION-UNCITED ({violated_constraint_id})]"
            ),
            "[HIGH-WARN-CONSTRAINT-VIOLATION-UNCITED",
        )

    def test_fabricated_reference_plain_literal(self) -> None:
        self.assertEqual(
            _annotation_prefix("[HIGH-WARN-FABRICATED-REFERENCE]"),
            "[HIGH-WARN-FABRICATED-REFERENCE]",
        )


class RefuseBlockExtractorTest(unittest.TestCase):

    def test_extracts_block_starting_at_refuse_marker(self) -> None:
        sample = textwrap.dedent(
            """\
            ## Cite-Time Provenance Hard Gate

            Some intro prose mentioning HIGH-WARN-CLAIM-NOT-SUPPORTED here.

            **REFUSE to emit final output** when the draft contains any of:

            1. Rule one.
            6. A literal `[HIGH-WARN-CLAIM-NOT-SUPPORTED]` annotation.

            ## Output Format

            Mentions HIGH-WARN-CLAIM-NOT-SUPPORTED outside the REFUSE block.
            """
        )
        block = _extract_refuse_block(sample)
        self.assertIsNotNone(block)
        self.assertIn("[HIGH-WARN-CLAIM-NOT-SUPPORTED]", block)
        self.assertNotIn(
            "Some intro prose mentioning HIGH-WARN-CLAIM-NOT-SUPPORTED here.", block
        )
        self.assertNotIn(
            "Mentions HIGH-WARN-CLAIM-NOT-SUPPORTED outside the REFUSE block.", block
        )

    def test_returns_none_when_refuse_marker_absent(self) -> None:
        sample = "## Some heading\n\nNo REFUSE-list marker anywhere.\n"
        self.assertIsNone(_extract_refuse_block(sample))


class LintScriptTest(unittest.TestCase):
    def test_lint_passes_on_current_repo_state(self) -> None:
        result = subprocess.run(
            [sys.executable, str(LINT_SCRIPT)],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(
            result.returncode,
            0,
            f"lint exited with code {result.returncode}; stdout={result.stdout!r}; "
            f"stderr={result.stderr!r}",
        )
        self.assertIn("PASS", result.stdout)

    def test_lint_detects_dynamic_literal_substring_match_attack(self) -> None:
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as td:
            tmp_root = Path(td) / "repo"
            shutil.copytree(REPO_ROOT, tmp_root, ignore=shutil.ignore_patterns(
                ".git", "node_modules", "__pycache__", "*.pyc", "venv*", ".venv"
            ))
            tmp_formatter = tmp_root / "academic-paper" / "agents" / "formatter_agent.md"
            text = tmp_formatter.read_text()
            mutated = text.replace(
                "`[HIGH-WARN-NEGATIVE-CONSTRAINT-VIOLATION`",
                "`[HIGH-WARN-NEGATIVE-CONSTRAINT-VIOLATION-RENAMED`",
            )
            self.assertNotEqual(text, mutated, "mutation should replace the literal")
            tmp_formatter.write_text(mutated)

            result = subprocess.run(
                [sys.executable, str(tmp_root / "scripts" / "check_v3_8_annotation_literal_sync.py")],
                capture_output=True,
                text=True,
                cwd=str(tmp_root),
            )
            self.assertEqual(
                result.returncode,
                1,
                f"expected lint to fail on dynamic-literal rename; "
                f"stdout={result.stdout!r}",
            )
            self.assertIn(
                "HIGH-WARN-NEGATIVE-CONSTRAINT-VIOLATION",
                result.stdout,
            )

    def test_lint_detects_closed_literal_substring_match_attack(self) -> None:
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as td:
            tmp_root = Path(td) / "repo"
            shutil.copytree(REPO_ROOT, tmp_root, ignore=shutil.ignore_patterns(
                ".git", "node_modules", "__pycache__", "*.pyc", "venv*", ".venv"
            ))
            tmp_formatter = tmp_root / "academic-paper" / "agents" / "formatter_agent.md"
            text = tmp_formatter.read_text()
            mutated = text.replace(
                "[HIGH-WARN-FABRICATED-REFERENCE]",
                "[HIGH-WARN-FABRICATED-REFERENCE-RENAMED]",
            )
            self.assertNotEqual(text, mutated, "mutation should replace the literal")
            tmp_formatter.write_text(mutated)

            result = subprocess.run(
                [sys.executable, str(tmp_root / "scripts" / "check_v3_8_annotation_literal_sync.py")],
                capture_output=True,
                text=True,
                cwd=str(tmp_root),
            )
            self.assertEqual(
                result.returncode,
                1,
                f"expected lint to fail on superstring formatter literal; "
                f"stdout={result.stdout!r}",
            )
            self.assertIn("HIGH-WARN-FABRICATED-REFERENCE", result.stdout)

    def test_lint_detects_renamed_constant_missing_from_formatter(self) -> None:
        import tempfile
        import shutil

        with tempfile.TemporaryDirectory() as td:
            tmp_root = Path(td) / "repo"
            shutil.copytree(REPO_ROOT, tmp_root, ignore=shutil.ignore_patterns(
                ".git", "node_modules", "__pycache__", "*.pyc", "venv*", ".venv"
            ))
            tmp_finalizer = tmp_root / "scripts" / "claim_audit_finalizer.py"
            text = tmp_finalizer.read_text()
            mutated = text.replace(
                'ANNOTATION_HIGH_WARN_CLAIM_NOT_SUPPORTED = "[HIGH-WARN-CLAIM-NOT-SUPPORTED]"',
                'ANNOTATION_HIGH_WARN_CLAIM_NOT_SUPPORTED = "[HIGH-WARN-CLAIM-UNSUPPORTED-RENAMED]"',
            )
            self.assertNotEqual(text, mutated, "mutation should have replaced the literal")
            tmp_finalizer.write_text(mutated)

            result = subprocess.run(
                [sys.executable, str(tmp_root / "scripts" / "check_v3_8_annotation_literal_sync.py")],
                capture_output=True,
                text=True,
                cwd=str(tmp_root),
            )
            self.assertEqual(
                result.returncode,
                1,
                f"expected lint to fail on mutated finalizer; stdout={result.stdout!r}",
            )
            self.assertIn("HIGH-WARN-CLAIM-UNSUPPORTED-RENAMED", result.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
