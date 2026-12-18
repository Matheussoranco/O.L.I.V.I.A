#!/usr/bin/env python3
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import policy_anchor_disclosure_referee as referee  # noqa: E402
import slr_lineage  # noqa: E402


class ResolveFromStagesTest(unittest.TestCase):

    def test_systematic_review_stage_present_returns_true(self) -> None:
        stages = {
            "1": {"skill": "deep-research", "mode": "systematic-review"},
            "2": {"skill": "academic-paper", "mode": "full"},
        }
        self.assertTrue(slr_lineage.resolve_from_stages(stages))

    def test_no_systematic_review_returns_false(self) -> None:
        stages = {
            "1": {"skill": "deep-research", "mode": "full"},
            "2": {"skill": "academic-paper", "mode": "full"},
        }
        self.assertFalse(slr_lineage.resolve_from_stages(stages))

    def test_mid_entry_no_stage_1_returns_false(self) -> None:
        stages = {
            "2": {"skill": "academic-paper", "mode": "full"},
            "2.5": {"agent": "integrity_verification_agent", "mode": "pre-review"},
        }
        self.assertFalse(slr_lineage.resolve_from_stages(stages))

    def test_empty_stages_returns_false(self) -> None:
        self.assertFalse(slr_lineage.resolve_from_stages({}))

    def test_slr_mode_alias_accepted(self) -> None:
        stages = {"1": {"skill": "deep-research", "mode": "slr"}}
        self.assertTrue(slr_lineage.resolve_from_stages(stages))

    def test_non_deep_research_systematic_review_ignored(self) -> None:
        stages = {
            "1": {"skill": "academic-paper", "mode": "systematic-review"},
        }
        self.assertFalse(slr_lineage.resolve_from_stages(stages))

    def test_stage_without_mode_skipped(self) -> None:
        stages = {
            "1": {"skill": "deep-research"},
            "4p": {"skill": "academic-paper", "mode": None, "status": "skipped"},
        }
        self.assertFalse(slr_lineage.resolve_from_stages(stages))


class RendererIntegrationTest(unittest.TestCase):

    def _inp(self, *, slr_lineage=False, mode_param=None):
        return referee.RendererInput(
            ai_used=True,
            categories={"drafting": "USED"},
            policy_anchor="prisma-trAIce",
            venue=None,
            slr_lineage=slr_lineage,
            mode_param=mode_param,
        )

    def test_pipeline_emitted_slr_lineage_dispatches_without_mode_param(self) -> None:
        result = referee.decide_disclosure_output(
            self._inp(slr_lineage=True, mode_param=None)
        )
        self.assertEqual(result.row, 4)
        self.assertEqual(result.kind, "anchor_render")
        self.assertEqual(result.track, "prisma-trAIce")

    def test_non_slr_pipeline_passport_still_blocks_prisma_track(self) -> None:
        with self.assertRaises(referee.TrackGateError):
            referee.decide_disclosure_output(
                self._inp(slr_lineage=False, mode_param=None)
            )

    def test_pre_111_passport_with_mode_param_dispatches_cold_start(self) -> None:
        result = referee.decide_disclosure_output(
            self._inp(slr_lineage=False, mode_param="systematic-review")
        )
        self.assertEqual(result.row, 4)
        self.assertEqual(result.kind, "anchor_render")


class EndToEndPipelineHandoffTest(unittest.TestCase):

    def test_slr_pipeline_full_handoff_dispatches(self) -> None:
        stages = {
            "1": {"skill": "deep-research", "mode": "systematic-review"},
            "2": {"skill": "academic-paper", "mode": "full"},
        }
        outgoing_passport_slr = slr_lineage.resolve_from_stages(stages)
        self.assertTrue(outgoing_passport_slr)

        ri = referee.RendererInput(
            ai_used=True,
            categories={"drafting": "USED"},
            policy_anchor="prisma-trAIce",
            slr_lineage=outgoing_passport_slr,
        )
        result = referee.decide_disclosure_output(ri)
        self.assertEqual(result.kind, "anchor_render")
        self.assertEqual(result.track, "prisma-trAIce")

    def test_non_slr_pipeline_handoff_blocks(self) -> None:
        stages = {
            "1": {"skill": "deep-research", "mode": "full"},
            "2": {"skill": "academic-paper", "mode": "full"},
        }
        outgoing_passport_slr = slr_lineage.resolve_from_stages(stages)
        self.assertFalse(outgoing_passport_slr)

        ri = referee.RendererInput(
            ai_used=True,
            categories={"drafting": "USED"},
            policy_anchor="prisma-trAIce",
            slr_lineage=outgoing_passport_slr,
        )
        with self.assertRaises(referee.TrackGateError):
            referee.decide_disclosure_output(ri)


class EmitMonotonicOrTest(unittest.TestCase):

    def test_resume_preserves_true_when_stages_empty(self) -> None:
        self.assertTrue(slr_lineage.emit({}, incoming_slr_lineage=True))

    def test_in_session_new_slr_flips_false_to_true(self) -> None:
        stages = {"1": {"skill": "deep-research", "mode": "systematic-review"}}
        self.assertTrue(slr_lineage.emit(stages, incoming_slr_lineage=False))

    def test_no_evidence_anywhere_returns_false(self) -> None:
        self.assertFalse(slr_lineage.emit({}, incoming_slr_lineage=False))

    def test_none_incoming_treated_as_false(self) -> None:
        stages = {"1": {"skill": "deep-research", "mode": "full"}}
        self.assertFalse(slr_lineage.emit(stages, incoming_slr_lineage=None))

    def test_default_incoming_is_none_safe(self) -> None:
        stages = {"1": {"skill": "deep-research", "mode": "systematic-review"}}
        self.assertTrue(slr_lineage.emit(stages))


if __name__ == "__main__":
    unittest.main()
