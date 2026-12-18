from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR_PROMPT = (
    REPO_ROOT / "academic-pipeline" / "agents" / "pipeline_orchestrator_agent.md"
)

BASELINE_LINE_COUNT = 579

LINE_BUDGET_OVER_BASELINE = 60

LINE_BUDGET_V3_7_1_STEP_3B = 40

LINE_BUDGET_V3_7_3_EXTENSION = 60

LINE_BUDGET_V3_8_AUDIT_GATE = 60

LINE_BUDGET_V3_9_0_EXTENSION = 50

LINE_BUDGET_V3_10_EXTENSION = 90

LINE_BUDGET_394_GATE = 25

LINE_BUDGET_390_SEQUENCING = 55

LINE_BUDGET_670_AUTHORITY_EXTENSION = 48

LINE_BUDGET_576_STAGE3P_DISPATCH = 30

LINE_BUDGET_656_EVIDENCE_RENDERING = 60

LINE_BUDGET_660_ADVISORY_DISPATCH = 60

LINE_BUDGET_672_ADVISORY_DISPATCH = 66

LINE_BUDGET_673_ADJUDICATION_ACTIVITY = 57

LINE_BUDGET_684_REVIEW_CRITERIA_BINDING = 44

LINE_BUDGET_743_INQUIRY_LEDGER = 60

REQUIRED_PHASE_IDS = (
    "P-PA-precond",
    "P-PA-schema",
    "P-PA-gate",
    "P-PA-verdict-schema",
    "P-PA-verdict-mirror",
    "P-PA-stale-late",
    "P-PA-supersede-preempt",
    "P-PB-empty",
    "P-PB-supersede-missing",
    "P-PB-ambig",
    "P-PB-proposal-schema",
    "P-PB-audit-failed",
    "P-PB-gate",
    "P-PB-verdict-schema",
    "P-PB-verdict-mirror",
    "P-PB-stale-late",
    "P-PB-dup-early",
    "P-PB-dup-other",
    "P-PB-dup-late",
    "P-PB-snapshot",
    "P-PB-persisted-schema",
    "P-PB-passport-write",
    "P-PB-consume-fail",
    "P-PB-crash",
)


_PROMPT_CACHE: str | None = None


def _read_prompt() -> str:
    global _PROMPT_CACHE
    if _PROMPT_CACHE is None:
        _PROMPT_CACHE = ORCHESTRATOR_PROMPT.read_text(encoding="utf-8")
    return _PROMPT_CACHE


class Phase66SubsectionPresenceTest(unittest.TestCase):

    def test_subsection_heading_present(self) -> None:
        text = _read_prompt()
        self.assertIn(
            "### 3.5 Audit Artifact Gate",
            text,
            "Phase 6.6 deliverable missing: §3.5 Audit Artifact Gate "
            "subsection heading not found in orchestrator prompt. Per spec "
            "§10 Phase 6.6, the subsection must exist between current §3 "
            "Checkpoint Management and §4 Transition Management.",
        )


class Phase66PhaseIdReferencesTest(unittest.TestCase):

    def test_all_24_phase_ids_present(self) -> None:
        text = _read_prompt()
        missing = [pid for pid in REQUIRED_PHASE_IDS if pid not in text]
        self.assertFalse(
            missing,
            f"Phase 6.6 deliverable missing {len(missing)} of "
            f"{len(REQUIRED_PHASE_IDS)} required phase IDs in orchestrator "
            f"prompt: {missing}. Per spec §10 Phase 6.6 verification gate, "
            f"the §5.6 inventory's phase IDs (P-PA-* / P-PB-*) appear at "
            f"least once each in the prompt as referenceable handles.",
        )


class Phase66HardRulesTest(unittest.TestCase):

    def test_hard_rule_no_skip(self) -> None:
        text = _read_prompt()
        self.assertTrue(
            "cannot be skipped" in text or "no skip-audit" in text or
            "no \"skip audit\"" in text or 'no "skip audit"' in text,
            "Phase 6.6 hard rule missing: audit gate cannot be skipped. "
            "Spec §5.6 declares this as the first hard rule.",
        )

    def test_hard_rule_runs_before_observers(self) -> None:
        text = _read_prompt()
        self.assertIn(
            "BEFORE collaboration_depth_agent",
            text,
            "Phase 6.6 hard rule missing: audit gate runs BEFORE "
            "collaboration_depth_agent. Spec §5.6 declares this as the "
            "second hard rule (audit is first transition-time check).",
        )
        self.assertIn(
            "BEFORE integrity_verification_agent",
            text,
            "Phase 6.6 hard rule missing: audit gate runs BEFORE "
            "integrity_verification_agent. Spec §5.6 declares this as the "
            "second hard rule (audit is first transition-time check).",
        )

    def test_hard_rule_pass_does_not_skip_integrity(self) -> None:
        text = _read_prompt()
        self.assertTrue(
            "PASS does not imply integrity check is skipped" in text
            or "PASS does NOT imply integrity check is skipped" in text
            or "Stage 2.5 / 4.5 integrity gates remain mandatory" in text,
            "Phase 6.6 hard rule missing: PASS does not skip integrity "
            "check. Spec §5.6 declares this as the third hard rule "
            "(Stage 2.5 / 4.5 integrity gates remain mandatory).",
        )


def _measure_finalizer_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Cite-Time Provenance Finalizer \(v3\.7\.1\)[ \t]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,3}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_v3_8_audit_gate_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*###[ \t]+3\.6[ \t]+Claim-Faithfulness Audit Gate[ \t]+\(v3\.8\)[^\n]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,3}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_v3_7_3_extension_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Cite-Time Provenance Finalizer "
        r"[—-]+[ \t]*v3\.7\.3 extension[^\n]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_v3_9_0_extension_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Cite-Time Provenance Finalizer "
        r"[—-]+[ \t]*v3\.9\.0 extension[^\n]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_v3_10_extension_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Cite-Time Provenance Finalizer "
        r"[—-]+[ \t]*v3\.10 extension[^\n]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_390_sequencing_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Revision-Round Patch Sequencing[^\n]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_670_authority_extension_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Revision Authority and Evidence-Bundle "
        r"Extension \(#670\)[ \t]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_394_gate_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Submission-Package Terminal Gate[^\n]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_576_stage3p_dispatch_block_lines(text: str) -> int:
    import re as _re
    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Stage 3' Re-Review Contract Dispatch[^\n]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_656_evidence_rendering_block_lines(text: str) -> int:
    import re as _re

    anchor = _re.compile(
        r"(?m)^[ \t]*#####[ \t]+Phase E Evidence-Row Rendering \(#656\)[ \t]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,5}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    policy_lines = len(text[m.start():end].splitlines())

    template_lines = text.splitlines()
    insertion_start = next(
        (
            index
            for index, line in enumerate(template_lines)
            if line.startswith("[Phase E evidence:")
        ),
        None,
    )
    if insertion_start is None:
        return 0
    insertion_end = next(
        (
            index
            for index in range(insertion_start, len(template_lines))
            if template_lines[index].endswith("evidence.]")
        ),
        None,
    )
    if insertion_end is None:
        return 0
    return policy_lines + insertion_end - insertion_start + 1


def _measure_660_advisory_dispatch_block_lines(text: str) -> int:
    import re as _re

    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Tortured-Phrase Advisory Dispatch "
        r"\(#660\)[ \t]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    return len(text[m.start():end].splitlines())


def _measure_672_advisory_dispatch_block_lines(text: str) -> int:
    import re as _re

    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Cross-Document Consistency Advisory Dispatch "
        r"\(#672\)[ \t]*$"
    )
    m = anchor.search(text)
    if m is None:
        return 0
    next_h = _re.compile(r"(?m)^[ \t]*#{1,2}[ \t]+")
    head_eol = text.find("\n", m.end())
    search_start = (head_eol + 1) if head_eol >= 0 else len(text)
    nm = next_h.search(text, search_start)
    end = nm.start() if nm else len(text)
    dispatch_lines = len(text[m.start():end].splitlines())
    sidecar_marker = "**#672 sidecar continuity:**"
    sidecar_start = text.find(sidecar_marker)
    if sidecar_start < 0:
        return 0
    sidecar_end = text.find("\n\n", sidecar_start)
    if sidecar_end < 0:
        sidecar_end = len(text)
    sidecar_lines = len(text[sidecar_start:sidecar_end].splitlines())
    return dispatch_lines + sidecar_lines


def _measure_673_adjudication_activity_lines(text: str) -> int:
    import re as _re

    run_marker = "**Run identity (#673):**"
    run_start = text.find(run_marker)
    if run_start < 0:
        return 0
    run_end = text.find("\n\n", run_start)
    if run_end < 0:
        return 0
    total = len(text[run_start:run_end].splitlines())

    for heading, maximum_level in (
        ("#### Adjudication-activity action-time hook (#673)", 4),
        ("### Post-terminal adjudication-activity sequence (#673)", 3),
    ):
        start = text.find(heading)
        if start < 0:
            return 0
        heading_end = text.find("\n", start)
        if heading_end < 0:
            return 0
        next_heading = _re.search(
            rf"(?m)^#{{1,{maximum_level}}}[ \t]+", text[heading_end + 1 :]
        )
        end = (
            heading_end + 1 + next_heading.start()
            if next_heading is not None
            else len(text)
        )
        total += len(text[start:end].splitlines())
    return total


def _measure_684_review_criteria_binding_lines(text: str) -> int:
    import re as _re

    anchor = _re.compile(
        r"(?m)^[ \t]*##[ \t]+Review-target criteria binding lifecycle "
        r"\(#684\)[ \t]*$"
    )
    match = anchor.search(text)
    if match is None:
        return 0
    heading_end = text.find("\n", match.end())
    search_start = heading_end + 1 if heading_end >= 0 else len(text)
    next_heading = _re.search(r"(?m)^[ \t]*#{1,2}[ \t]+", text[search_start:])
    end = search_start + next_heading.start() if next_heading else len(text)
    return len(text[match.start():end].splitlines())


def _measure_743_inquiry_ledger_lines(text: str) -> int:
    import re as _re

    anchor = _re.compile(
        r"(?m)^[ \t]*####[ \t]+Inquiry Branch Ledger "
        r"\(#743, opt-in alpha\)[ \t]*$"
    )
    match = anchor.search(text)
    if match is None:
        return 0
    heading_end = text.find("\n", match.end())
    search_start = heading_end + 1 if heading_end >= 0 else len(text)
    next_heading = _re.search(r"(?m)^[ \t]*#{1,4}[ \t]+", text[search_start:])
    end = search_start + next_heading.start() if next_heading else len(text)
    inquiry_lines = len(text[match.start():end].splitlines())

    rule_marker = "9. Resume consumption MUST hold an exclusive advisory lock"
    rule_start = text.find(rule_marker)
    if rule_start < 0:
        return 0
    rule_end = text.find("\n\n", rule_start)
    if rule_end < 0:
        return 0
    current_rule_lines = len(text[rule_start:rule_end].splitlines())
    return inquiry_lines + max(0, current_rule_lines - 1)


class Advisory660LineBudgetTest(unittest.TestCase):

    def test_660_advisory_dispatch_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_660_advisory_dispatch_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#660 tortured-phrase advisory dispatch block is missing from "
            "pipeline_orchestrator_agent.md",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_660_ADVISORY_DISPATCH,
            f"#660 tortured-phrase advisory dispatch block is {block_lines} "
            f"lines, over its {LINE_BUDGET_660_ADVISORY_DISPATCH}-line budget",
        )


class Advisory672LineBudgetTest(unittest.TestCase):

    def test_672_advisory_dispatch_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_672_advisory_dispatch_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#672 cross-document advisory dispatch block is missing from "
            "pipeline_orchestrator_agent.md",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_672_ADVISORY_DISPATCH,
            f"#672 cross-document advisory dispatch block is {block_lines} "
            f"lines, over its {LINE_BUDGET_672_ADVISORY_DISPATCH}-line budget",
        )


class Advisory673LineBudgetTest(unittest.TestCase):

    def test_673_adjudication_activity_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_673_adjudication_activity_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#673 adjudication-activity wiring is missing from "
            "pipeline_orchestrator_agent.md",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_673_ADJUDICATION_ACTIVITY,
            f"#673 adjudication-activity wiring is {block_lines} lines, "
            f"over its {LINE_BUDGET_673_ADJUDICATION_ACTIVITY}-line budget",
        )


class ReviewCriteria684LineBudgetTest(unittest.TestCase):

    def test_684_review_criteria_binding_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_684_review_criteria_binding_lines(text)
        self.assertGreater(block_lines, 0, "#684 criteria-binding block is missing")
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_684_REVIEW_CRITERIA_BINDING,
            f"#684 criteria-binding block is {block_lines} lines, over its "
            f"{LINE_BUDGET_684_REVIEW_CRITERIA_BINDING}-line budget",
        )


class InquiryLedger743LineBudgetTest(unittest.TestCase):

    def test_743_inquiry_ledger_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_743_inquiry_ledger_lines(text)
        self.assertGreater(block_lines, 0, "#743 inquiry-ledger block is missing")
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_743_INQUIRY_LEDGER,
            f"#743 inquiry-ledger wiring is {block_lines} lines, over its "
            f"{LINE_BUDGET_743_INQUIRY_LEDGER}-line budget",
        )


class Dispatch576LineBudgetTest(unittest.TestCase):

    def test_576_dispatch_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_576_stage3p_dispatch_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#576 Stage 3' contract-dispatch subsection missing from "
            "pipeline_orchestrator_agent.md (expected H2 heading "
            "'## Stage 3' Re-Review Contract Dispatch (#576 Spec B)')",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_576_STAGE3P_DISPATCH,
            f"#576 Stage 3' contract-dispatch block is {block_lines} lines, "
            f"over its {LINE_BUDGET_576_STAGE3P_DISPATCH}-line budget",
        )


class Evidence656LineBudgetTest(unittest.TestCase):

    def test_656_evidence_rendering_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_656_evidence_rendering_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#656 Phase E evidence-row rendering block is missing from "
            "pipeline_orchestrator_agent.md",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_656_EVIDENCE_RENDERING,
            f"#656 Phase E evidence-row rendering block is {block_lines} lines, "
            f"over its {LINE_BUDGET_656_EVIDENCE_RENDERING}-line budget",
        )


class Phase66LineBudgetTest(unittest.TestCase):

    def test_prompt_size_within_budget(self) -> None:
        text = _read_prompt()
        total_lines = len(text.splitlines())
        step_3b_lines = _measure_finalizer_block_lines(text)
        v3_7_3_lines = _measure_v3_7_3_extension_block_lines(text)
        v3_8_lines = _measure_v3_8_audit_gate_block_lines(text)
        v3_9_0_lines = _measure_v3_9_0_extension_block_lines(text)
        v3_10_lines = _measure_v3_10_extension_block_lines(text)
        gate_394_lines = _measure_394_gate_block_lines(text)
        seq_390_lines = _measure_390_sequencing_block_lines(text)
        authority_670_lines = _measure_670_authority_extension_lines(text)
        dispatch_576_lines = _measure_576_stage3p_dispatch_block_lines(text)
        evidence_656_lines = _measure_656_evidence_rendering_block_lines(text)
        advisory_660_lines = _measure_660_advisory_dispatch_block_lines(text)
        advisory_672_lines = _measure_672_advisory_dispatch_block_lines(text)
        advisory_673_lines = _measure_673_adjudication_activity_lines(text)
        criteria_684_lines = _measure_684_review_criteria_binding_lines(text)
        inquiry_743_lines = _measure_743_inquiry_ledger_lines(text)
        v367_line_count = (
            total_lines - step_3b_lines - v3_7_3_lines - v3_8_lines
            - v3_9_0_lines - v3_10_lines - gate_394_lines - seq_390_lines
            - authority_670_lines - dispatch_576_lines - evidence_656_lines
            - advisory_660_lines - advisory_672_lines - advisory_673_lines
            - criteria_684_lines - inquiry_743_lines
        )
        ceiling = BASELINE_LINE_COUNT + LINE_BUDGET_OVER_BASELINE
        self.assertLessEqual(
            v367_line_count,
            ceiling,
            f"Phase 6.6 line budget exceeded (v3.6.7-only scope): "
            f"orchestrator prompt is {total_lines} lines, of which "
            f"{step_3b_lines} are in the v3.7.1 Step 3b finalizer "
            f"subsection, {v3_7_3_lines} are in the v3.7.3 finalizer "
            f"extension subsection, {v3_8_lines} are in the v3.8 "
            f"§3.6 audit-gate subsection, {v3_9_0_lines} are in "
            f"the v3.9.0 triangulation extension subsection, "
            f"{v3_10_lines} are in the v3.10 terminal-policy extension "
            f"subsection, {gate_394_lines} are in the #394 submission-"
            f"package gate, {seq_390_lines} are in the #390 revision-patch "
            f"sequencing subsection, {dispatch_576_lines} are in the #576 "
            f"dispatch subsection, {evidence_656_lines} are in the #656 "
            f"evidence-rendering subsection, and {advisory_660_lines} are in "
            f"the #660 advisory-dispatch subsection, and {advisory_672_lines} "
            f"are in the #672 advisory-dispatch subsection, and "
            f"{advisory_673_lines} are in the #673 adjudication-activity "
            f"wiring, and {criteria_684_lines} are in the #684 criteria-"
            f"binding lifecycle, and {inquiry_743_lines} are in the #743 "
            f"inquiry-ledger/sidecar extension; "
            f"v3.6.7-attributed lines = "
            f"{v367_line_count} exceeds {ceiling} (baseline "
            f"{BASELINE_LINE_COUNT} + Phase 6.6 budget "
            f"{LINE_BUDGET_OVER_BASELINE}). Tighten the §3.5 Audit "
            f"Artifact Gate subsection.",
        )


class V371Step3bLineBudgetTest(unittest.TestCase):

    def test_step_3b_finalizer_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_finalizer_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "v3.7.1 Step 3b finalizer subsection missing from "
            "pipeline_orchestrator_agent.md (expected H2 heading "
            "'## Cite-Time Provenance Finalizer (v3.7.1)').",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_V3_7_1_STEP_3B,
            f"v3.7.1 Step 3b finalizer block exceeds "
            f"{LINE_BUDGET_V3_7_1_STEP_3B} lines (measured: "
            f"{block_lines}). Tighten the subsection or raise the "
            f"`LINE_BUDGET_V3_7_1_STEP_3B` constant with rationale.",
        )


class V373ExtensionLineBudgetTest(unittest.TestCase):

    def test_v3_7_3_extension_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_v3_7_3_extension_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "v3.7.3 finalizer extension subsection missing from "
            "pipeline_orchestrator_agent.md (expected H2 heading "
            "'## Cite-Time Provenance Finalizer — v3.7.3 extension ...').",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_V3_7_3_EXTENSION,
            f"v3.7.3 finalizer extension block exceeds "
            f"{LINE_BUDGET_V3_7_3_EXTENSION} lines (measured: "
            f"{block_lines}). Tighten the subsection or raise the "
            f"`LINE_BUDGET_V3_7_3_EXTENSION` constant with rationale.",
        )


class V38AuditGateLineBudgetTest(unittest.TestCase):

    def test_v3_8_audit_gate_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_v3_8_audit_gate_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "v3.8 §3.6 audit-gate subsection missing from "
            "pipeline_orchestrator_agent.md (expected H3 heading "
            "'### 3.6 Claim-Faithfulness Audit Gate (v3.8)').",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_V3_8_AUDIT_GATE,
            f"v3.8 §3.6 audit-gate block exceeds "
            f"{LINE_BUDGET_V3_8_AUDIT_GATE} lines (measured: "
            f"{block_lines}). Tighten the subsection or raise the "
            f"`LINE_BUDGET_V3_8_AUDIT_GATE` constant with rationale.",
        )


class V390ExtensionLineBudgetTest(unittest.TestCase):

    def test_v3_9_0_extension_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_v3_9_0_extension_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "v3.9.0 triangulation extension subsection missing from "
            "pipeline_orchestrator_agent.md (expected H2 heading "
            "'## Cite-Time Provenance Finalizer — v3.9.0 extension "
            "(triangulation tiers)').",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_V3_9_0_EXTENSION,
            f"v3.9.0 triangulation extension block exceeds "
            f"{LINE_BUDGET_V3_9_0_EXTENSION}-line budget (currently "
            f"{block_lines} lines). Tighten the subsection or raise "
            f"`LINE_BUDGET_V3_9_0_EXTENSION` with rationale.",
        )


class V310ExtensionLineBudgetTest(unittest.TestCase):

    def test_v3_10_extension_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_v3_10_extension_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "v3.10 terminal-policy extension subsection missing from "
            "pipeline_orchestrator_agent.md (expected H2 heading "
            "'## Cite-Time Provenance Finalizer — v3.10 extension "
            "(terminal policy layer)').",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_V3_10_EXTENSION,
            f"v3.10 terminal-policy extension block exceeds "
            f"{LINE_BUDGET_V3_10_EXTENSION}-line budget (currently "
            f"{block_lines} lines). Tighten the subsection or raise "
            f"`LINE_BUDGET_V3_10_EXTENSION` with rationale.",
        )


class Gate394LineBudgetTest(unittest.TestCase):

    def test_394_gate_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_394_gate_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#394 submission-package gate subsection missing from "
            "pipeline_orchestrator_agent.md (expected H2 heading "
            "'## Submission-Package Terminal Gate ...').",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_394_GATE,
            f"#394 submission-package gate block exceeds "
            f"{LINE_BUDGET_394_GATE}-line budget (currently "
            f"{block_lines} lines). Tighten the subsection or raise "
            f"`LINE_BUDGET_394_GATE` with rationale.",
        )


class Sequencing390LineBudgetTest(unittest.TestCase):

    def test_390_sequencing_block_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_390_sequencing_block_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#390 revision-patch sequencing subsection missing from "
            "pipeline_orchestrator_agent.md (expected H2 heading "
            "'## Revision-Round Patch Sequencing (#390)').",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_390_SEQUENCING,
            f"#390 revision-patch sequencing block exceeds "
            f"{LINE_BUDGET_390_SEQUENCING}-line budget (currently "
            f"{block_lines} lines). Tighten the subsection or raise "
            f"`LINE_BUDGET_390_SEQUENCING` with rationale.",
        )


class Authority670LineBudgetTest(unittest.TestCase):

    def test_670_authority_extension_within_budget(self) -> None:
        text = _read_prompt()
        block_lines = _measure_670_authority_extension_lines(text)
        self.assertGreater(
            block_lines,
            0,
            "#670 authority/bundle extension missing from "
            "pipeline_orchestrator_agent.md.",
        )
        self.assertLessEqual(
            block_lines,
            LINE_BUDGET_670_AUTHORITY_EXTENSION,
            f"#670 authority/bundle extension exceeds "
            f"{LINE_BUDGET_670_AUTHORITY_EXTENSION}-line budget (currently "
            f"{block_lines} lines). Tighten it or raise "
            "`LINE_BUDGET_670_AUTHORITY_EXTENSION` with rationale.",
        )


if __name__ == "__main__":
    unittest.main()
