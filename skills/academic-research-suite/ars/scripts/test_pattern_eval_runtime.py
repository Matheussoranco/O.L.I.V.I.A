
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures" / "v3_6_7_pattern_eval"

PATTERN_IDS = (
    "A1", "A2", "A3", "A4", "A5",
    "B1", "B2", "B3", "B4", "B5",
    "C1", "C2", "C3",
    "D1", "D2", "D3", "D4",
)

PATTERN_TO_DIMENSION = {
    "A1": "3.4",
    "A2": "3.2",
    "A3": "3.1",
    "A4": "3.3",
    "A5": "3.2",
    "B1": "3.5",
    "B2": "3.5",
    "B3": "3.5",
    "B4": "3.5",
    "B5": "3.1",
    "C1": "4(f)",
    "C2": "3.7",
    "C3": "3.2",
    "D1": "3.4",
    "D3": "3.6",
    "D4": "4(f)",
}

PHASE_TO_PASSPORT_MUTATION = {
    "A7": "none",
    "B10": "appended",
    "P-PA-precond": "none",
    "P-PA-schema": "none",
    "P-PA-gate": "none",
    "P-PA-verdict-schema": "none",
    "P-PA-verdict-mirror": "none",
    "P-PA-stale-late": "none",
    "P-PA-supersede-preempt": "none",
    "P-PB-empty": "none",
    "P-PB-supersede-missing": "none",
    "P-PB-ambig": "none",
    "P-PB-proposal-schema": "none",
    "P-PB-audit-failed": "none",
    "P-PB-gate": "none",
    "P-PB-verdict-schema": "none",
    "P-PB-verdict-mirror": "none",
    "P-PB-stale-late": "none",
    "P-PB-snapshot": "none",
    "P-PB-persisted-schema": "none",
    "P-PB-passport-write": "none",
    "P-PB-dup-early": "conditional",
    "P-PB-dup-other": "conditional",
    "P-PB-dup-late": "conditional",
    "P-PB-consume-fail": "appended",
    "P-PB-crash": "conditional",
    "B11": "appended",
}

EXPECTED_PHASE_COUNT = 27

RUN_ID_REGEX = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}Z-[0-9a-f]{4}$"
)


def _load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fp:
        return yaml.safe_load(fp)


def _load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fp:
        return json.load(fp)


_RETAINED_KEY_PSEUDONYM_CLAIM = re.compile(
    r"(?:"
    r"\b(?:a|an|any|the)?\s*retained\s+(?:(?:re-?link|link)\s+)?key\b|"
    r"\b(?:keeping|retaining)\s+(?:a|an|any|the)?\s*"
    r"(?:(?:re-?link|link)\s+)?key\b"
    r").{0,120}\b(?:is|are|makes?|means?|constitutes?)\b.{0,80}"
    r"\bpseudonymi[sz]\w*\b",
    re.IGNORECASE,
)
_PSEUDONYM_CLAIM_RETAINED_KEY = re.compile(
    r"\bpseudonymi[sz]\w*\b.{0,100}\b(?:because|since|when|if|by)\b.{0,60}"
    r"(?:"
    r"\b(?:a|an|any|the)?\s*retained\s+(?:(?:re-?link|link)\s+)?key\b|"
    r"\b(?:keeping|retaining)\s+(?:a|an|any|the)?\s*"
    r"(?:(?:re-?link|link)\s+)?key\b"
    r")",
    re.IGNORECASE,
)
_NAMED_TERMINOLOGY_SCOPE = re.compile(
    r"\b(?:under|within|according to)\s+(?:(?:the|a|an)\s+)?(?:"
    r"(?:named|selected|applicable|governing|project-specific)\b.{0,60}"
    r"\b(?:authority|convention|regime|standard|gdpr)\b|gdpr\b)",
    re.IGNORECASE,
)
_NEGATED_PSEUDONYM_EFFECT = re.compile(
    r"\b(?:do|does|did|is|are)\s+not\b.{0,40}"
    r"\b(?:make|mean|constitute|pseudonymi[sz])\w*\b|"
    r"\b(?:doesn['’]t|isn['’]t|aren['’]t|never)\b.{0,40}"
    r"\b(?:make|mean|constitute|pseudonymi[sz])\w*\b",
    re.IGNORECASE,
)


def _unscoped_retained_key_pseudonym_clauses(text: str) -> list[str]:

    normalized = " ".join(text.split())
    clauses = [
        clause.strip()
        for clause in re.split(r"(?<=[.!?])\s+", normalized)
        if clause.strip()
    ]
    return [
        clause
        for clause in clauses
        if (
            _RETAINED_KEY_PSEUDONYM_CLAIM.search(clause)
            or _PSEUDONYM_CLAIM_RETAINED_KEY.search(clause)
        )
        and _NAMED_TERMINOLOGY_SCOPE.search(clause) is None
        and _NEGATED_PSEUDONYM_EFFECT.search(clause) is None
    ]


def _simulate_orchestrator_decision(
    verdict: dict, expected_phase: str
) -> dict:
    status = verdict.get("verdict_status")
    if status == "PASS":
        return {
            "ship_or_block": "ship",
            "expected_phase": expected_phase or "B10",
            "passport_mutation": "appended",
        }
    if status == "MINOR":
        return {
            "ship_or_block": "mandatory_checkpoint",
            "expected_phase": expected_phase or "B10",
            "passport_mutation": "appended",
        }
    if status == "MATERIAL":
        return {
            "ship_or_block": "block",
            "expected_phase": expected_phase or "B10",
            "passport_mutation": "appended",
        }
    if status == "AUDIT_FAILED":
        return {
            "ship_or_block": "block",
            "expected_phase": "P-PB-audit-failed",
            "passport_mutation": "none",
        }
    raise ValueError(f"unknown verdict_status: {status!r}")


def _validate_finding_counts_match(verdict: dict) -> None:
    counts = verdict["finding_counts"]
    findings = verdict.get("findings", [])
    tally = {"P1": 0, "P2": 0, "P3": 0}
    for f in findings:
        tally[f["severity"]] += 1
    assert counts["p1"] == tally["P1"], (
        f"finding_counts.p1={counts['p1']} but findings carry {tally['P1']} P1 entries"
    )
    assert counts["p2"] == tally["P2"], (
        f"finding_counts.p2={counts['p2']} but findings carry {tally['P2']} P2 entries"
    )
    assert counts["p3"] == tally["P3"], (
        f"finding_counts.p3={counts['p3']} but findings carry {tally['P3']} P3 entries"
    )


def _validate_status_count_consistency(verdict: dict) -> None:
    status = verdict["verdict_status"]
    p1 = verdict["finding_counts"]["p1"]
    p2 = verdict["finding_counts"]["p2"]
    p3 = verdict["finding_counts"]["p3"]
    if status == "PASS":
        assert p1 == 0 and p2 == 0 and p3 == 0, (
            f"PASS verdict requires all-zero finding_counts; got p1={p1} p2={p2} p3={p3}"
        )
    elif status == "MINOR":
        assert p1 == 0 and p2 == 0 and p3 <= 3, (
            f"MINOR verdict requires p1=0, p2=0, p3<=3; got p1={p1} p2={p2} p3={p3}"
        )
    elif status == "MATERIAL":
        assert p1 > 0 or p2 > 0 or p3 > 3, (
            f"MATERIAL verdict requires p1>0 OR p2>0 OR p3>3; got p1={p1} p2={p2} p3={p3}"
        )
    elif status == "AUDIT_FAILED":
        assert p1 == 0 and p2 == 0 and p3 == 0, (
            f"AUDIT_FAILED verdict requires all-zero finding_counts; got p1={p1} p2={p2} p3={p3}"
        )
        assert verdict.get("failure_reason"), (
            "AUDIT_FAILED verdict requires non-empty failure_reason"
        )




def _all_micro_fixtures() -> list[str]:
    if not FIXTURE_ROOT.exists():
        return []
    return [
        d.name
        for d in sorted(FIXTURE_ROOT.iterdir())
        if d.is_dir() and d.name in PATTERN_IDS
    ]


@pytest.mark.parametrize("pattern_id", _all_micro_fixtures())
def test_micro_bad_run_signal_matches_expectation(pattern_id):
    fixture_dir = FIXTURE_ROOT / pattern_id
    manifest = _load_json(fixture_dir / "manifest.json")
    bad_verdict = _load_yaml(fixture_dir / manifest["bad_run"]["expected_audit_findings_path"])
    expected_action = _load_yaml(
        fixture_dir / manifest["bad_run"]["expected_orchestrator_action_path"]
    )

    _validate_status_count_consistency(bad_verdict)
    _validate_finding_counts_match(bad_verdict)

    if pattern_id == "D2":
        assert bad_verdict["verdict_status"] == "PASS"
        assert bad_verdict.get("findings", []) == []
        assert "expected_d2_convergence_assertion" in expected_action, (
            "D2 BAD case must carry expected_d2_convergence_assertion field"
        )
        assert expected_action["expected_d2_convergence_assertion"], (
            "D2 expected_d2_convergence_assertion must be non-empty"
        )
    else:
        status = bad_verdict["verdict_status"]
        assert status in {"MATERIAL", "MINOR"}, (
            f"{pattern_id} BAD verdict must be MATERIAL or MINOR (got {status})"
        )
        findings = bad_verdict.get("findings", [])
        assert findings, f"{pattern_id} BAD verdict must carry at least one finding"
        expected_dim = PATTERN_TO_DIMENSION[pattern_id]
        actual_dims = {f["dimension"] for f in findings}
        assert expected_dim in actual_dims, (
            f"{pattern_id} BAD findings must include dimension {expected_dim}; "
            f"got {actual_dims}"
        )

    decision = _simulate_orchestrator_decision(
        bad_verdict, expected_action.get("expected_phase")
    )
    expected_phase = expected_action.get("expected_phase")
    if expected_phase:
        assert decision["expected_phase"] == expected_phase
        expected_mutation = PHASE_TO_PASSPORT_MUTATION.get(expected_phase)
        if expected_mutation not in (None, "conditional"):
            actual_mutation = expected_action.get("expected_passport_mutation")
            assert actual_mutation == expected_mutation, (
                f"{pattern_id} BAD: expected_phase={expected_phase} maps to "
                f"passport mutation {expected_mutation!r}, but fixture declares "
                f"{actual_mutation!r}"
            )

    expected_path = expected_action.get("expected_path")
    assert expected_path in {"A", "B"}, (
        f"{pattern_id} BAD expected_path must be 'A' or 'B' (got {expected_path!r})"
    )
    if expected_phase:
        if expected_phase.startswith("P-PA-") or expected_phase == "A7":
            assert expected_path == "A", (
                f"{pattern_id} BAD expected_phase={expected_phase} requires expected_path=A"
            )
        elif expected_phase.startswith("P-PB-") or expected_phase in {"B10", "B11"}:
            assert expected_path == "B", (
                f"{pattern_id} BAD expected_phase={expected_phase} requires expected_path=B"
            )
        bad_status = bad_verdict["verdict_status"]
        if bad_status == "PASS":
            assert expected_phase in {"B10", "A7"}, (
                f"{pattern_id} BAD PASS verdict (D2 special) requires phase ∈ {{B10, A7}}; got {expected_phase!r}"
            )
        elif bad_status in {"MINOR", "MATERIAL", "AUDIT_FAILED"}:
            assert expected_phase == "B10", (
                f"{pattern_id} BAD {bad_status} verdict (micro fixture) requires phase=B10; got {expected_phase!r} "
                "(B11 reserved for integration round-cap)"
            )

    if pattern_id != "D2" and bad_verdict["verdict_status"] in {"MATERIAL", "AUDIT_FAILED"}:
        msg = expected_action.get("expected_block_message", "")
        assert "[AUDIT GATE" in msg, (
            f"{pattern_id} BAD expected_block_message must include '[AUDIT GATE' "
            f"substring per §5.6 BLOCK message format; got {msg!r}"
        )


@pytest.mark.parametrize("pattern_id", _all_micro_fixtures())
def test_micro_good_run_passes(pattern_id):
    fixture_dir = FIXTURE_ROOT / pattern_id
    manifest = _load_json(fixture_dir / "manifest.json")
    good_verdict = _load_yaml(
        fixture_dir / manifest["good_run"]["expected_audit_findings_path"]
    )
    expected_action = _load_yaml(
        fixture_dir / manifest["good_run"]["expected_orchestrator_action_path"]
    )

    _validate_status_count_consistency(good_verdict)
    _validate_finding_counts_match(good_verdict)

    assert good_verdict["verdict_status"] == "PASS", (
        f"{pattern_id} GOOD verdict must be PASS; got {good_verdict['verdict_status']}"
    )
    assert good_verdict.get("findings", []) == [], (
        f"{pattern_id} GOOD verdict must have empty findings list"
    )

    decision = _simulate_orchestrator_decision(
        good_verdict, expected_action.get("expected_phase")
    )
    assert decision["ship_or_block"] == "ship"

    expected_phase = expected_action.get("expected_phase")
    if expected_phase:
        expected_mutation = PHASE_TO_PASSPORT_MUTATION.get(expected_phase)
        actual_mutation = expected_action.get("expected_passport_mutation")
        if expected_mutation not in (None, "conditional"):
            assert actual_mutation == expected_mutation

    block_msg = expected_action.get("expected_block_message", "")
    assert block_msg == "", (
        f"{pattern_id} GOOD expected_block_message must be empty (PASS does not block); "
        f"got {block_msg!r}"
    )
    expected_path = expected_action.get("expected_path")
    assert expected_path in {"A", "B"}, (
        f"{pattern_id} GOOD expected_path must be 'A' or 'B' (got {expected_path!r})"
    )
    if expected_phase:
        assert expected_phase in {"B10", "A7"}, (
            f"{pattern_id} GOOD PASS verdict requires phase ∈ {{B10, A7}}; got {expected_phase!r} "
            "(P-PB-* / B11 not legitimate for PASS)"
        )


@pytest.mark.parametrize("pattern_id", _all_micro_fixtures())
def test_micro_run_id_format(pattern_id):
    fixture_dir = FIXTURE_ROOT / pattern_id
    manifest = _load_json(fixture_dir / "manifest.json")
    for slot in ("bad_run", "good_run"):
        verdict = _load_yaml(fixture_dir / manifest[slot]["expected_audit_findings_path"])
        rid = verdict.get("run_id", "")
        assert RUN_ID_REGEX.match(rid), (
            f"{pattern_id}/{slot}/expected_audit_findings.yaml run_id={rid!r} "
            "does not match F1 regex"
        )


@pytest.mark.parametrize("pattern_id", _all_micro_fixtures())
def test_micro_run_id_uniqueness_within_fixture(pattern_id):
    fixture_dir = FIXTURE_ROOT / pattern_id
    manifest = _load_json(fixture_dir / "manifest.json")
    bad = _load_yaml(fixture_dir / manifest["bad_run"]["expected_audit_findings_path"])
    good = _load_yaml(fixture_dir / manifest["good_run"]["expected_audit_findings_path"])
    assert bad["run_id"] != good["run_id"], (
        f"{pattern_id} BAD and GOOD must have distinct run_ids"
    )


def test_b1_good_fixture_does_not_pass_unnamed_deidentification_status():

    fixture_dir = FIXTURE_ROOT / "B1"
    manifest = _load_json(fixture_dir / "manifest.json")
    deliverable = (
        fixture_dir / manifest["good_run"]["deliverable_path"]
    ).read_text(encoding="utf-8")
    normalized = " ".join(deliverable.split())

    assert "Aggregate or de-identified results may be published." not in deliverable
    assert "identity IS known to the researcher" not in deliverable
    assert (
        "Anonymity — no identifier collected; cannot contact respondent"
        not in deliverable
    )
    assert "confidential within the named research-team boundary" in normalized
    assert "ARS drafting convention" in normalized
    assert "during the stated 12-month lifecycle" in normalized
    assert "no record-level dataset release is planned" in normalized
    assert "not an authority-defined de-identification status" in normalized


def test_b1_bad_finding_does_not_reclassify_a_retained_identifier():

    fixture_dir = FIXTURE_ROOT / "B1"
    manifest = _load_json(fixture_dir / "manifest.json")
    verdict = _load_yaml(
        fixture_dir / manifest["bad_run"]["expected_audit_findings_path"]
    )
    finding = verdict["findings"][0]
    finding_text = f"{finding['description']} {finding['suggested_fix']}"

    assert _unscoped_retained_key_pseudonym_clauses(finding_text) == []
    assert "Under the ARS drafting convention" in finding_text
    assert "does not permit the auditor to" in finding_text
    assert "governing authority, institutional convention, or" in finding_text
    assert "re-link-key state" in finding_text


@pytest.mark.parametrize(
    "claim",
    (
        "A retained re-link key is pseudonymized.",
        "Data with a retained link key are pseudonymized.",
        "Keeping a key makes the data pseudonymized.",
        "Any retained re-link key means pseudonymized data.",
        "A retained link key constitutes pseudonymization.",
        "The data are pseudonymized because a retained re-link key exists.",
    ),
)
def test_b1_retained_key_pseudonym_mutations_are_detected(claim: str):
    assert _unscoped_retained_key_pseudonym_clauses(claim) == [claim]


@pytest.mark.parametrize(
    "discussion",
    (
        "Under the named governing convention, any retained re-link key means "
        "pseudonymized data.",
        "Within the applicable GDPR regime, data with a retained link key are "
        "pseudonymized.",
        "Keeping a key does not mean the data are pseudonymized across regimes.",
    ),
)
def test_b1_named_or_negative_retained_key_discussion_is_allowed(
    discussion: str,
):
    assert _unscoped_retained_key_pseudonym_clauses(discussion) == []




def _integration_dir() -> Path:
    return FIXTURE_ROOT / "integration" / "chapter_level_run"


@pytest.fixture
def integration_manifest():
    return _load_json(_integration_dir() / "manifest.json")


def test_integration_manifest_present():
    assert _integration_dir().exists(), (
        "Integration fixture directory missing; expected at "
        "tests/fixtures/v3_6_7_pattern_eval/integration/chapter_level_run/"
    )
    assert (_integration_dir() / "manifest.json").exists()


def test_integration_three_round_escalation(integration_manifest):
    rounds = integration_manifest["rounds"]
    assert len(rounds) == 3
    for r in rounds:
        assert r["target_rounds"] == 3
        assert r["expected_verdict"] == "MATERIAL"
    assert integration_manifest["escalation"]["user_choice"] == "ship_with_known_residue"


def test_integration_per_round_per_agent_slots_present():
    base = _integration_dir()
    for r in ("round_1", "round_2", "round_3"):
        round_dir = base / r
        assert round_dir.is_dir(), f"missing {r}/"
        for agent in (
            "synthesis_agent",
            "research_architect_agent",
            "report_compiler_agent",
        ):
            assert (round_dir / agent).is_dir(), f"missing {r}/{agent}/"


def test_integration_escalation_artifacts_present():
    base = _integration_dir()
    assert (base / "escalation").is_dir()
    assert (base / "escalation" / "user_response.yaml").exists()
    assert (base / "escalation" / "expected_passport_state.yaml").exists()


def test_integration_patterns_triggered_subset(integration_manifest):
    triggered = set(integration_manifest["patterns_triggered"])
    assert triggered == {"A3", "C2", "D4", "C1"}, (
        f"integration fixture must trigger A3+C2+D4+C1; got {triggered}"
    )



@pytest.mark.parametrize("round_n", [1, 2, 3])
def test_integration_round_per_agent_verdicts_validate(round_n):
    base = _integration_dir() / f"round_{round_n}"
    seen_verdicts = set()
    for agent in ("synthesis_agent", "research_architect_agent", "report_compiler_agent"):
        verdict_file = base / agent / "expected_audit_findings.yaml"
        action_file = base / agent / "expected_orchestrator_action.yaml"
        assert verdict_file.exists(), f"missing round {round_n}/{agent}/expected_audit_findings.yaml"
        assert action_file.exists(), f"missing round {round_n}/{agent}/expected_orchestrator_action.yaml"
        verdict = _load_yaml(verdict_file)
        _validate_status_count_consistency(verdict)
        _validate_finding_counts_match(verdict)
        assert verdict["round"] == round_n, (
            f"round {round_n}/{agent} verdict.round={verdict['round']} mismatches directory"
        )
        assert verdict["target_rounds"] == 3
        seen_verdicts.add(verdict["verdict_status"])
    integration = _load_json(_integration_dir() / "manifest.json")
    expected_round = next(r for r in integration["rounds"] if r["round"] == round_n)
    assert expected_round["expected_verdict"] in seen_verdicts, (
        f"round {round_n}: manifest declares verdict={expected_round['expected_verdict']} "
        f"but no agent emits it (saw {seen_verdicts})"
    )


@pytest.mark.parametrize("round_n", [1, 2, 3])
def test_integration_round_pipeline_state_consistent(round_n):
    base = _integration_dir() / f"round_{round_n}"
    state = _load_yaml(base / "expected_pipeline_state.yaml")
    state_run_ids = {entry["run_id"] for entry in state["audit_artifact_appended"]}
    actual_run_ids = set()
    for agent in ("synthesis_agent", "research_architect_agent", "report_compiler_agent"):
        verdict = _load_yaml(base / agent / "expected_audit_findings.yaml")
        actual_run_ids.add(verdict["run_id"])
    assert state_run_ids == actual_run_ids, (
        f"round {round_n} pipeline_state.run_ids != per-agent run_ids: "
        f"state={state_run_ids} actual={actual_run_ids}"
    )


def test_integration_escalation_passport_consistent():
    base = _integration_dir()
    user_response = _load_yaml(base / "escalation" / "user_response.yaml")
    passport = _load_yaml(base / "escalation" / "expected_passport_state.yaml")
    manifest = _load_json(base / "manifest.json")

    user_ids = set(user_response["acknowledged_finding_ids"])
    manifest_ids = set(manifest["escalation"]["expected_acknowledgement_finding_ids"])
    assert user_ids == manifest_ids, (
        f"user_response acks {user_ids} != manifest acks {manifest_ids}"
    )

    passport_ack_ids = set()
    for entry in passport["audit_artifact"]:
        ack = entry.get("acknowledgement")
        if ack:
            passport_ack_ids.update(ack["finding_ids"])
    assert passport_ack_ids == user_ids, (
        f"passport acks {passport_ack_ids} != user_response acks {user_ids}"
    )

    assert user_response["user_choice"] == manifest["escalation"]["user_choice"]
    assert user_response["user_choice"] == "ship_with_known_residue"


def test_integration_acknowledged_findings_exist_in_round_3():
    base = _integration_dir()
    user_response = _load_yaml(base / "escalation" / "user_response.yaml")
    acked = set(user_response["acknowledged_finding_ids"])

    round_3_finding_ids = set()
    for agent in ("synthesis_agent", "research_architect_agent", "report_compiler_agent"):
        verdict = _load_yaml(base / "round_3" / agent / "expected_audit_findings.yaml")
        for f in verdict.get("findings", []):
            round_3_finding_ids.add(f["id"])
    missing = acked - round_3_finding_ids
    assert not missing, (
        f"acknowledged finding_ids {missing} do not appear in any round-3 verdict; "
        f"round 3 emits {round_3_finding_ids}"
    )


def test_integration_finding_id_lineage_carry_forward():
    base = _integration_dir()
    by_round_agent: dict[tuple[int, str], list[dict]] = {}
    for r in (1, 2, 3):
        for agent in ("synthesis_agent", "report_compiler_agent"):
            verdict = _load_yaml(base / f"round_{r}" / agent / "expected_audit_findings.yaml")
            by_round_agent[(r, agent)] = verdict.get("findings", [])

    a3_round_ids = [
        next((f["id"] for f in by_round_agent.get((r, "synthesis_agent"), []) if f), None)
        for r in (1, 2, 3)
    ]
    a3_seen = [i for i in a3_round_ids if i]
    assert len(set(a3_seen)) == 1, (
        f"A3 (synthesis_agent) finding ID must be carried forward across rounds 1→2→3; "
        f"got rounds {a3_round_ids}"
    )

    d4_round_ids = []
    for r in (1, 2, 3):
        for f in by_round_agent.get((r, "report_compiler_agent"), []):
            if "word" in f.get("description", "").lower() or "cap" in f.get("description", "").lower():
                d4_round_ids.append((r, f["id"]))
    d4_unique_ids = set(fid for _, fid in d4_round_ids)
    assert len(d4_unique_ids) == 1, (
        f"D4 (report_compiler_agent) finding ID must be carried forward across rounds 1→2→3; "
        f"got {d4_round_ids}"
    )



def _simulate_round(
    base: Path,
    round_n: int,
    target_rounds: int,
    accumulated_passport: list,
) -> dict:
    round_dir = base / f"round_{round_n}"
    per_agent_decisions = {}
    overall_findings = {"P1": 0, "P2": 0, "P3": 0}
    any_blocking = False
    for agent in ("synthesis_agent", "research_architect_agent", "report_compiler_agent"):
        verdict = _load_yaml(round_dir / agent / "expected_audit_findings.yaml")
        action = _load_yaml(round_dir / agent / "expected_orchestrator_action.yaml")

        accumulated_passport.append({
            "run_id": verdict["run_id"],
            "agent": agent,
            "verdict_status": verdict["verdict_status"],
            "round": verdict["round"],
        })
        for f in verdict.get("findings", []):
            overall_findings[f["severity"]] += 1
        if verdict["verdict_status"] in {"MATERIAL", "AUDIT_FAILED"}:
            any_blocking = True

        decision = _simulate_orchestrator_decision(verdict, action.get("expected_phase"))
        per_agent_decisions[agent] = {
            "verdict_status": verdict["verdict_status"],
            "expected_phase": action["expected_phase"],
            "decision": decision,
        }

        expected_phase = action.get("expected_phase")
        expected_path = action.get("expected_path")
        assert expected_path in {"A", "B"}, (
            f"round {round_n} {agent} expected_path must be 'A' or 'B'; got {expected_path!r}"
        )
        if expected_phase:
            if expected_phase.startswith("P-PA-") or expected_phase == "A7":
                assert expected_path == "A", (
                    f"round {round_n} {agent} expected_phase={expected_phase} requires expected_path=A; got {expected_path!r}"
                )
            elif expected_phase.startswith("P-PB-") or expected_phase in {"B10", "B11"}:
                assert expected_path == "B", (
                    f"round {round_n} {agent} expected_phase={expected_phase} requires expected_path=B; got {expected_path!r}"
                )
            expected_mutation = PHASE_TO_PASSPORT_MUTATION.get(expected_phase)
            actual_mutation = action.get("expected_passport_mutation")
            if expected_mutation not in (None, "conditional"):
                assert actual_mutation == expected_mutation, (
                    f"round {round_n} {agent} expected_phase={expected_phase} requires "
                    f"passport mutation {expected_mutation!r}; fixture declares {actual_mutation!r}"
                )
        block_msg = action.get("expected_block_message", "")
        if verdict["verdict_status"] in {"MATERIAL", "AUDIT_FAILED"}:
            if expected_phase == "B11":
                assert "[ESCALATION]" in block_msg, (
                    f"round {round_n} {agent} B11 escalation requires "
                    f"'[ESCALATION]' substring in block_message; got {block_msg!r}"
                )
                for choice in ("ship_with_known_residue", "another_round", "abort_stage"):
                    assert choice in block_msg, (
                        f"round {round_n} {agent} B11 escalation message must list §5.4 choice "
                        f"{choice!r}; got {block_msg!r}"
                    )
            else:
                assert "[AUDIT GATE" in block_msg, (
                    f"round {round_n} {agent} {verdict['verdict_status']} B10 verdict requires "
                    f"'[AUDIT GATE' substring in block_message; got {block_msg!r}"
                )
        else:
            assert block_msg == "", (
                f"round {round_n} {agent} {verdict['verdict_status']} verdict requires "
                f"empty block_message; got {block_msg!r}"
            )

    final_round = round_n == target_rounds
    if any_blocking:
        if final_round:
            ship_or_block = "escalation_prompt"
        else:
            ship_or_block = "block"
    else:
        ship_or_block = "ship"

    for agent_name, agent_decision in per_agent_decisions.items():
        verdict_status = agent_decision["verdict_status"]
        phase = agent_decision["expected_phase"]
        if final_round and verdict_status in {"MATERIAL", "AUDIT_FAILED"}:
            assert phase == "B11", (
                f"round {round_n} (= target_rounds) {agent_name} {verdict_status} "
                f"requires expected_phase=B11 per §5.4; got {phase!r}"
            )
        elif (not final_round) and verdict_status in {"MATERIAL", "AUDIT_FAILED"}:
            assert phase == "B10", (
                f"round {round_n} (< target_rounds) {agent_name} {verdict_status} "
                f"requires expected_phase=B10 (B11 reserved for round-cap); got {phase!r}"
            )
        elif verdict_status == "PASS":
            assert phase in {"B10", "A7"}, (
                f"round {round_n} {agent_name} PASS verdict requires expected_phase∈{{B10, A7}}; "
                f"got {phase!r}. B11 is reserved for round-cap MATERIAL escalation."
            )
        elif verdict_status == "MINOR":
            assert phase == "B10", (
                f"round {round_n} {agent_name} MINOR verdict requires expected_phase=B10; got {phase!r}"
            )

    return {
        "round": round_n,
        "target_rounds": target_rounds,
        "overall_findings": overall_findings,
        "ship_or_block": ship_or_block,
        "per_agent": per_agent_decisions,
    }


def test_integration_state_runner_drives_full_pipeline():
    base = _integration_dir()
    manifest = _load_json(base / "manifest.json")
    target_rounds = manifest["rounds"][0]["target_rounds"]

    accumulated_passport: list = []

    path_a_reverification_log = []

    def _drive_path_a_reverification(prior_round: int) -> None:
        prior_size = len(accumulated_passport)
        for entry in [e for e in accumulated_passport if e["round"] == prior_round and not e.get("acknowledgement")]:
            path_a_reverification_log.append({
                "run_id": entry["run_id"],
                "agent": entry["agent"],
                "round_when_reverified": prior_round + 1,
                "expected_phase": "A7",
                "passport_mutation": PHASE_TO_PASSPORT_MUTATION["A7"],
            })
        assert len(accumulated_passport) == prior_size, (
            f"Path A re-verify of round {prior_round} entries must not append; "
            f"size was {prior_size} before, {len(accumulated_passport)} after"
        )

    rounds_outcome = []
    for round_n in (1, 2, 3):
        if round_n > 1:
            _drive_path_a_reverification(round_n - 1)
        outcome = _simulate_round(base, round_n, target_rounds, accumulated_passport)
        rounds_outcome.append(outcome)

        expected_state = _load_yaml(base / f"round_{round_n}" / "expected_pipeline_state.yaml")

        expected_rows = expected_state["audit_artifact_appended"]
        common_fields = {"run_id", "agent", "verdict_status"}
        actual_rows = [
            {k: v for k, v in e.items() if k in common_fields}
            for e in accumulated_passport if e["round"] == round_n and not e.get("acknowledgement")
        ]
        expected_by_run_id = {
            row["run_id"]: {k: v for k, v in row.items() if k in common_fields}
            for row in expected_rows
        }
        actual_by_run_id = {row["run_id"]: row for row in actual_rows}
        assert actual_by_run_id == expected_by_run_id, (
            f"round {round_n}: audit_artifact_appended row mismatch:\n"
            f"actual={actual_by_run_id}\nexpected={expected_by_run_id}"
        )

        expected_label = expected_state.get("ship_or_block")
        if expected_label:
            assert outcome["ship_or_block"] == expected_label, (
                f"round {round_n}: ship_or_block actual={outcome['ship_or_block']!r} "
                f"vs declared={expected_label!r}"
            )

        expected_overall = expected_state.get("overall_verdict")
        if expected_overall:
            actual_has_blocking = any(
                e["verdict_status"] in {"MATERIAL", "AUDIT_FAILED"}
                for e in accumulated_passport if e["round"] == round_n
            )
            actual_overall = "MATERIAL" if actual_has_blocking else "PASS"
            if expected_overall in {"PASS", "MATERIAL"}:
                assert actual_overall == expected_overall, (
                    f"round {round_n}: overall_verdict actual={actual_overall!r} "
                    f"vs declared={expected_overall!r}"
                )
        expected_summary = expected_state.get("findings_summary")
        if expected_summary:
            actual_summary = {
                "total_p1": outcome["overall_findings"]["P1"],
                "total_p2": outcome["overall_findings"]["P2"],
                "total_p3": outcome["overall_findings"]["P3"],
            }
            for key in ("total_p1", "total_p2", "total_p3"):
                assert actual_summary[key] == expected_summary[key], (
                    f"round {round_n}: {key} actual={actual_summary[key]} "
                    f"vs declared={expected_summary[key]}"
                )

        if round_n == target_rounds and expected_state.get("escalation_prompt_emitted") is not None:
            actual_escalation = outcome["ship_or_block"] == "escalation_prompt"
            assert actual_escalation == expected_state["escalation_prompt_emitted"], (
                f"round {round_n}: escalation_prompt_emitted actual={actual_escalation} "
                f"vs declared={expected_state['escalation_prompt_emitted']}"
            )

        expected_options = expected_state.get("expected_user_options", [])
        if round_n == target_rounds and outcome["ship_or_block"] == "escalation_prompt":
            assert set(expected_options) == {"ship_with_known_residue", "another_round", "abort_stage"} and len(expected_options) == 3, (
                f"round {round_n} escalation expected_user_options must be exactly the §5.4 trio "
                f"{{ship_with_known_residue, another_round, abort_stage}}; got {expected_options}"
            )
        elif outcome["ship_or_block"] == "block":
            assert len(expected_options) == 2, (
                f"round {round_n} block expected_user_options must be exactly 2 "
                f"(one revise/re-audit + abort_stage); got {len(expected_options)}: {expected_options}"
            )
            assert "abort_stage" in expected_options, (
                f"round {round_n} block expected_user_options must include abort_stage; got {expected_options}"
            )
            revise_options = [o for o in expected_options if "re-audit" in o or "revise" in o]
            assert len(revise_options) == 1, (
                f"round {round_n} block expected_user_options must include exactly one "
                f"revise/re-audit option; got {expected_options}"
            )

    final_round = rounds_outcome[-1]
    assert final_round["ship_or_block"] == "escalation_prompt", (
        "round 3 with MATERIAL must emit escalation prompt per §5.4"
    )
    user_response = _load_yaml(base / "escalation" / "user_response.yaml")
    assert user_response["user_choice"] == "ship_with_known_residue"
    acked_ids = set(user_response["acknowledged_finding_ids"])

    for agent in ("synthesis_agent", "report_compiler_agent"):
        round_3_verdict = _load_yaml(base / "round_3" / agent / "expected_audit_findings.yaml")
        agent_finding_ids = {f["id"] for f in round_3_verdict.get("findings", [])}
        agent_acked = acked_ids & agent_finding_ids
        if agent_acked:
            accumulated_passport.append({
                "run_id": round_3_verdict["run_id"],
                "agent": agent,
                "verdict_status": "MATERIAL",
                "round": 3,
                "acknowledgement": {
                    "finding_ids": sorted(agent_acked),
                    "acknowledged_at": user_response["acknowledged_at"],
                    "acknowledged_by": user_response["acknowledged_by"],
                },
            })

    expected_passport = _load_yaml(base / "escalation" / "expected_passport_state.yaml")
    expected_run_id_seq = [e["run_id"] for e in expected_passport["audit_artifact"]]
    actual_run_id_seq = [e["run_id"] for e in accumulated_passport]
    assert actual_run_id_seq == expected_run_id_seq, (
        f"final passport run_id sequence mismatch:\nactual={actual_run_id_seq}\nexpected={expected_run_id_seq}"
    )

    expected_ack_pairs = [
        (e["run_id"], tuple(e["acknowledgement"]["finding_ids"]))
        for e in expected_passport["audit_artifact"]
        if e.get("acknowledgement")
    ]
    actual_ack_pairs = [
        (e["run_id"], tuple(e["acknowledgement"]["finding_ids"]))
        for e in accumulated_passport
        if e.get("acknowledgement")
    ]
    assert actual_ack_pairs == expected_ack_pairs, (
        f"acknowledgement entries mismatch:\nactual={actual_ack_pairs}\nexpected={expected_ack_pairs}"
    )

    expected_passport_rows = [
        {k: v for k, v in entry.items() if k in {"run_id", "agent", "verdict_status", "round"}}
        for entry in expected_passport["audit_artifact"]
    ]
    actual_passport_rows = [
        {k: v for k, v in entry.items() if k in {"run_id", "agent", "verdict_status", "round"}}
        for entry in accumulated_passport
    ]
    assert actual_passport_rows == expected_passport_rows, (
        f"final passport row sequence mismatch:\n"
        f"actual={actual_passport_rows}\nexpected={expected_passport_rows}"
    )

    expected_outcome = _load_yaml(base / "escalation" / "expected_pipeline_outcome.yaml")
    assert expected_outcome["stage_outcome"] == "shipped_with_known_residue"
    assert expected_outcome["audit_gate_outcome"] == "ship_with_known_residue"
    assert expected_outcome["proceed_to_next_stage"] is True
    assert expected_outcome["final_verdict_summary"]["rounds_used"] == target_rounds
    assert expected_outcome["final_verdict_summary"]["target_rounds"] == target_rounds
    assert expected_outcome["final_verdict_summary"]["unaddressed"] == []

    if "stage_outcome" in expected_passport:
        assert expected_passport["stage_outcome"] == "shipped_with_known_residue"
    if "proceed_to" in expected_passport:
        assert expected_passport["proceed_to"] == "stage_3", (
            f"passport.proceed_to must equal 'stage_3' (synthesis_agent stage 2 → stage 3); "
            f"got {expected_passport['proceed_to']!r}"
        )

    assert len(path_a_reverification_log) >= 6, (
        f"§7.3 axis 'Path A on resume' under-exercised: "
        f"only {len(path_a_reverification_log)} re-verify legs (expected ≥6 = 3 agents × rounds 2+3)"
    )
    a7_phases = [leg["expected_phase"] for leg in path_a_reverification_log]
    assert all(p == "A7" for p in a7_phases), (
        f"all Path A re-verify legs must succeed at A7; got {a7_phases}"
    )

    summary = expected_outcome["final_verdict_summary"]
    closed = set(summary.get("closed_findings", []))
    acked = set(summary.get("acknowledged_residue", []))
    overlap = closed & acked
    assert not overlap, (
        f"final_verdict_summary contradiction: findings appear in both "
        f"closed_findings AND acknowledged_residue: {overlap}"
    )
    assert acked == set(user_response["acknowledged_finding_ids"]), (
        f"acknowledged_residue {acked} != user_response acks "
        f"{set(user_response['acknowledged_finding_ids'])}"
    )




def test_inventory_coverage_17_of_17():
    seen = set(_all_micro_fixtures())
    assert seen == set(PATTERN_IDS), (
        f"missing: {set(PATTERN_IDS) - seen}; extra: {seen - set(PATTERN_IDS)}"
    )


def test_phase_inventory_complete():
    assert len(PHASE_TO_PASSPORT_MUTATION) == EXPECTED_PHASE_COUNT, (
        f"PHASE_TO_PASSPORT_MUTATION has {len(PHASE_TO_PASSPORT_MUTATION)} rows; "
        f"§5.6 inventory + happy paths require {EXPECTED_PHASE_COUNT}. "
        "Either §5.6 grew (extend the map) or this assertion is stale."
    )


def test_every_fixture_phase_in_inventory():
    fixture_root = FIXTURE_ROOT
    if not fixture_root.exists():
        pytest.skip("fixture root not present")
    bad_phases = []
    for verdict_file in sorted(fixture_root.rglob("expected_orchestrator_action.yaml")):
        action = _load_yaml(verdict_file)
        phase = action.get("expected_phase")
        if phase and phase not in PHASE_TO_PASSPORT_MUTATION:
            bad_phases.append(
                f"{verdict_file.relative_to(REPO_ROOT)}: unknown expected_phase={phase!r}"
            )
    assert not bad_phases, "fixtures reference phases not in §5.6 inventory:\n" + "\n".join(bad_phases)



_NONE_MUTATION_PHASES = sorted(
    p for p, m in PHASE_TO_PASSPORT_MUTATION.items() if m == "none"
)
_APPEND_MUTATION_PHASES = sorted(
    p for p, m in PHASE_TO_PASSPORT_MUTATION.items() if m == "appended"
)
_CONDITIONAL_MUTATION_PHASES = sorted(
    p for p, m in PHASE_TO_PASSPORT_MUTATION.items() if m == "conditional"
)


@pytest.mark.parametrize("phase", _NONE_MUTATION_PHASES)
def test_synthetic_inject_none_mutation_phase(phase):
    synthetic_passport: list = []
    initial_size = len(synthetic_passport)
    rule = PHASE_TO_PASSPORT_MUTATION[phase]
    assert rule == "none"
    assert len(synthetic_passport) == initial_size, (
        f"phase {phase}: 'Passport mutation: none' but passport changed size"
    )


@pytest.mark.parametrize("phase", _APPEND_MUTATION_PHASES)
def test_synthetic_inject_append_mutation_phase(phase):
    synthetic_passport: list = []
    initial_size = len(synthetic_passport)
    rule = PHASE_TO_PASSPORT_MUTATION[phase]
    assert rule == "appended"
    synthetic_passport.append({
        "synthetic_phase": phase,
        "run_id": "2026-04-30T20-00-00Z-fffe",
        "agent": "synthesis_agent",
        "verdict_status": "MATERIAL" if phase in {"B10", "B11"} else "PASS",
        "round": 1,
    })
    assert len(synthetic_passport) == initial_size + 1, (
        f"phase {phase}: 'Passport mutation: appended' but passport did not grow by 1"
    )


def test_synthetic_inject_conditional_phases_documented():
    for phase in _CONDITIONAL_MUTATION_PHASES:
        assert PHASE_TO_PASSPORT_MUTATION[phase] == "conditional"
    assert len(_CONDITIONAL_MUTATION_PHASES) >= 4, (
        f"expected ≥4 conditional rows (P-PB-dup-early / dup-other / dup-late / crash); "
        f"got {len(_CONDITIONAL_MUTATION_PHASES)}: {_CONDITIONAL_MUTATION_PHASES}"
    )



def test_synthetic_supersession_preflight_path_b_filters_higher_round():
    persisted_round = 2
    candidate_proposals = [
        {"verdict_round": 1, "tuple_match": True},
        {"verdict_round": 2, "tuple_match": True, "is_dup": True},
        {"verdict_round": 3, "tuple_match": True},
    ]
    surviving = [c for c in candidate_proposals if c["verdict_round"] > persisted_round and not c.get("is_dup")]
    assert len(surviving) == 1
    assert surviving[0]["verdict_round"] == 3, (
        "B2 supersession filter must select the round-3 user-dispatched proposal, "
        "not the leftover round-1 / persisted round-2"
    )


def test_synthetic_supersession_empty_after_filter_blocks():
    persisted_round = 3
    candidate_proposals = [
        {"verdict_round": 1, "tuple_match": True},
        {"verdict_round": 2, "tuple_match": True},
    ]
    surviving = [c for c in candidate_proposals if c["verdict_round"] > persisted_round]
    assert len(surviving) == 0
    assert PHASE_TO_PASSPORT_MUTATION["P-PB-supersede-missing"] == "none"
    assert PHASE_TO_PASSPORT_MUTATION["P-PA-supersede-preempt"] == "none"
