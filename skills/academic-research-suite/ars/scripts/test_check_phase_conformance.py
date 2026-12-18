from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

from scripts import check_panel_synthesis as panel
from scripts import check_phase_conformance as phase

REPO = Path(__file__).resolve().parents[1]
FULL_PATH = REPO / "shared/contracts/reviewer/full.json"
FULL = json.loads(FULL_PATH.read_text(encoding="utf-8"))


def phase1_text(role: str, overrides=None) -> str:
    overrides = overrides or {}
    lines = ["## Contract Paraphrase", ""]
    for dim in FULL["acceptance_dimensions"]:
        lines += [f"{dim['id']} concerns {dim['name']} as the contract "
                  "defines it.", ""]
    lines += ["## Scoring Plan", ""]
    for dim in FULL["acceptance_dimensions"]:
        if role not in dim["eligible_roles"]:
            continue
        did = dim["id"]
        fields = {
            "dimension_id": did,
            "what_to_look_for": f"observable evidence relevant to {did}",
            "what_triggers_block":
                f"block evidence pattern for {did} requiring major repair",
            "what_triggers_warn":
                f"warn evidence pattern for {did} requiring clarification",
        }
        if dim["priority"] == "mandatory":
            fields["what_triggers_fatal"] = (
                f"fatal evidence pattern for {did} invalidating the core"
            )
        fields.update(overrides.get(did, {}))
        lines += [f"### {did}: {dim['name']}"]
        lines += [f"{key}: {value}" for key, value in fields.items()
                  if value is not None]
        lines.append("")
    lines.append("[CONTRACT-ACKNOWLEDGED]")
    return "\n".join(lines)


def phase2_text(
    role: str, overrides=None, body="", dissent=(), receipts=None
) -> str:
    overrides = overrides or {}
    lines = [f"contract_role: {role}", ""]
    if dissent:
        lines += ["## Scoring Plan Dissent", ""]
        for did in dissent:
            lines += [f"dimension_id: {did}", "rationale: plan was inadequate"]
        lines.append("")
    lines += ["## Dimension Scores", ""]
    for dim in FULL["acceptance_dimensions"]:
        did = dim["id"]
        lines.append(f"### {did}: {dim['name']}")
        if role not in dim["eligible_roles"]:
            lines.append("score: not_assessed")
        else:
            value = overrides.get(did, "pass")
            if value == "warn":
                lines += [
                    "score: warn",
                    f'trigger: "warn evidence pattern for {did}"',
                ]
            elif value == "block":
                lines += [
                    "score: block", "block_class: repairable",
                    f'trigger: "block evidence pattern for {did}"',
                ]
            elif value == "fatal":
                lines += [
                    "score: block", "block_class: fatal",
                    f'trigger: "fatal evidence pattern for {did}"',
                ]
            elif value == "abstain":
                lines += [
                    "score: not_assessed",
                    "abstain_reason: materially inapplicable",
                ]
            else:
                lines.append("score: pass")
        lines.append("")
    lines += ["## Review Body", "", body]
    if role == "methodology":
        if receipts is None:
            receipts = [
                "no_recomputable_statistics: the fixture manuscript reports "
                "no statistic covered by a bounded procedure",
            ]
        lines += ["", "## Arithmetic Receipts", "", *receipts]
    return "\n".join(lines)


def parse_plan(role="methodology", overrides=None):
    return phase.parse_phase1(
        "p1.md", phase1_text(role, overrides), FULL, role
    )


def parse_report(role="methodology", overrides=None, body="", dissent=()):
    text = phase2_text(role, overrides, body, dissent)
    return panel.parse_report("p2.md", text, FULL), text


def test_required_cli_flags_cannot_be_omitted():
    with pytest.raises(SystemExit) as exc:
        phase._parse_args(["--contract", str(FULL_PATH)])
    assert exc.value.code == 2


@pytest.mark.parametrize("missing", ["--role", "--manuscript", "--metadata"])
def test_each_required_context_flag_fails_closed(tmp_path, missing):
    args = write_cli_files(tmp_path, "methodology") + [
        "--role", "methodology"
    ]
    index = args.index(missing)
    del args[index:index + 2]
    with pytest.raises(SystemExit) as exc:
        phase._parse_args(args)
    assert exc.value.code == 2


def test_invalid_dispatch_role_is_contract_error(tmp_path):
    paths = write_cli_files(tmp_path, "methodology")
    assert phase.main(paths + ["--role", "writer"]) == 2


def test_role_swap_is_conformance_failure(tmp_path):
    paths = write_cli_files(tmp_path, "methodology")
    assert phase.main(paths + ["--role", "eic"]) == 3


def test_missing_fatal_trigger_fails():
    with pytest.raises(
        phase.ConformanceError,
        match=r"what_triggers_fatal: line for dimension D1, found 0",
    ):
        parse_plan("methodology", {"D1": {"what_triggers_fatal": None}})


def test_duplicate_scoring_plan_diagnostic_names_dimension():
    text = phase1_text("methodology").replace(
        "\n[CONTRACT-ACKNOWLEDGED]",
        "\n### D3: argumentative_coherence\n[CONTRACT-ACKNOWLEDGED]",
    )
    with pytest.raises(
        phase.ConformanceError,
        match=r"duplicate scoring-plan subsection: D3: argumentative_coherence",
    ):
        phase.parse_phase1("p1.md", text, FULL, "methodology")


@pytest.mark.parametrize(
    "overrides",
    [
        {"what_triggers_warn": "same", "what_triggers_block": "same"},
        {"what_triggers_fatal": "same", "what_triggers_block": "same"},
        {"what_triggers_fatal": "same", "what_triggers_warn": "same"},
    ],
)
def test_all_three_trigger_collision_pairs_fail(overrides):
    with pytest.raises(phase.ConformanceError, match="TRIGGER-COLLISION"):
        parse_plan("methodology", {"D1": overrides})


def test_pairwise_distinct_triggers_pass():
    assert set(parse_plan().commitments) == {"D1", "D3"}


def test_short_trigger_is_advisory_not_failure():
    plan = parse_plan(
        "methodology",
        {"D1": {"what_triggers_warn": "short warning trigger"}},
    )
    assert any(
        "D1 what_triggers_warn has fewer than 8 words" in warning
        for warning in plan.warnings
    )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda text: text.replace(
            "what_triggers_fatal:", "- what_triggers_fatal:", 1
        ),
        lambda text: text.replace(
            "what_triggers_fatal:", "what_triggers_fatal —", 1
        ),
    ],
)
def test_phase1_noncanonical_line_forms_fail(mutation):
    text = mutation(phase1_text("methodology"))
    with pytest.raises(phase.ConformanceError, match="PHASE1-GRAMMAR"):
        phase.parse_phase1("p1.md", text, FULL, "methodology")


def test_canonical_phase1_line_form_passes():
    parse_plan()


def test_malformed_fence_closer_keeps_phase1_plan_hidden():
    text = "```text\n```not-a-close\n" + phase1_text("eic") + "\n```\n"
    with pytest.raises(phase.ConformanceError, match="Scoring Plan required"):
        phase.parse_phase1("p1.md", text, FULL, "eic")


@pytest.mark.parametrize("separator", ("\x85", "\u2028", "\u2029"))
def test_unicode_separator_keeps_phase1_plan_fenced(separator):
    text = "```text\n```" + separator + phase1_text("eic") + "\n```\n"
    with pytest.raises(phase.ConformanceError, match="Scoring Plan required"):
        phase.parse_phase1("hidden-p1.md", text, FULL, "eic")


def test_manuscript_12_word_shingle_leaks():
    manuscript = (
        "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu "
        "nu xi"
    )
    leaked = phase1_text("methodology") + (
        "\nalpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"
    )
    with pytest.raises(phase.ConformanceError, match="MANUSCRIPT-LEAK"):
        phase.check_manuscript_leakage(
            leaked,
            manuscript,
            {"title": "Synthetic", "field": "testing", "word_count": 14},
            FULL,
        )


def test_metadata_title_shingle_is_exempt():
    title = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"
    phase.check_manuscript_leakage(
        phase1_text("methodology") + "\n" + title,
        title + "\nBody words begin here.",
        {"title": title, "field": "testing", "word_count": 4},
        FULL,
    )


@pytest.mark.parametrize(
    "metadata",
    [
        {
            "title": "Synthetic",
            "field": "testing",
            "word_count": 12,
            "unexpected_body": (
                "alpha beta gamma delta epsilon zeta eta theta iota "
                "kappa lambda mu"
            ),
        },
        {"title": "Synthetic", "field": "testing"},
        {"title": "Synthetic", "field": "testing", "word_count": True},
    ],
)
def test_metadata_envelope_shape_fails_closed(metadata):
    with pytest.raises(phase.panel.ContractError, match="METADATA-INVALID"):
        phase.validate_metadata_envelope(metadata)


def test_trigger_text_absent_from_phase1_fails():
    report, _ = parse_report("methodology", {"D1": "warn"})
    report.scores["D1"] = panel.DimensionScore(
        "warn", trigger="a completely new threshold"
    )
    with pytest.raises(phase.ConformanceError, match="TRIGGER-DRIFT"):
        phase.check_trigger_binding(
            report, parse_plan(),
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]}, set()
        )


def test_trigger_binding_rechecks_required_trigger_defence_in_depth():
    report, _ = parse_report("methodology", {"D1": "warn"})
    report.scores["D1"] = panel.DimensionScore("warn")
    with pytest.raises(phase.ConformanceError, match="TRIGGER-GRAMMAR"):
        phase.check_trigger_binding(
            report,
            parse_plan(),
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]},
            set(),
        )


@pytest.mark.parametrize(
    "role,did,value",
    (
        ("methodology", "D1", panel.DimensionScore(
            "pass", trigger="surplus post hoc trigger"
        )),
        ("eic", "D1", panel.DimensionScore(
            "not_assessed", trigger="surplus structural trigger"
        )),
    ),
)
def test_trigger_binding_rechecks_surplus_trigger_defence_in_depth(
    role, did, value
):
    report, _ = parse_report(role)
    report.scores[did] = value
    with pytest.raises(phase.ConformanceError, match="TRIGGER-GRAMMAR"):
        phase.check_trigger_binding(
            report,
            parse_plan(role),
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]},
            set(),
        )


def test_fatal_block_cannot_bind_warn_trigger():
    report, _ = parse_report("methodology", {"D1": "fatal"})
    report.scores["D1"] = panel.DimensionScore(
        "block", "fatal", "warn evidence pattern for D1"
    )
    with pytest.raises(phase.ConformanceError, match="TRIGGER-DRIFT"):
        phase.check_trigger_binding(
            report, parse_plan(),
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]}, set()
        )


@pytest.mark.parametrize(
    "score,shared_fields",
    [
        ("fatal", ("what_triggers_block", "what_triggers_fatal")),
        ("block", ("what_triggers_block", "what_triggers_warn")),
        ("warn", ("what_triggers_warn", "what_triggers_fatal")),
    ],
)
def test_trigger_substring_must_bind_one_kind_only(score, shared_fields):
    shared = "shared evidence pattern appears"
    overrides = {
        "what_triggers_block":
            "repairable evidence pattern requires bounded revision",
        "what_triggers_warn":
            "warning evidence pattern requires clarification only",
        "what_triggers_fatal":
            "fatal evidence pattern proves the core cannot recover",
    }
    for field in shared_fields:
        overrides[field] = f"{shared} and then diverges for {field}"
    plan = parse_plan("methodology", {"D1": overrides})
    report, _ = parse_report("methodology", {"D1": score})
    report.scores["D1"] = panel.DimensionScore(
        "warn" if score == "warn" else "block",
        "fatal" if score == "fatal" else (
            "repairable" if score == "block" else None
        ),
        shared,
    )
    with pytest.raises(phase.ConformanceError, match="TRIGGER-AMBIGUOUS"):
        phase.check_trigger_binding(
            report, plan,
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]},
            set(),
        )


def test_dissent_cannot_mint_fatality():
    report, _ = parse_report(
        "methodology", {"D1": "fatal"}, dissent=("D1",)
    )
    with pytest.raises(phase.ConformanceError, match="DISSENT-FATALITY"):
        phase.check_trigger_binding(
            report, parse_plan(),
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]}, {"D1"}
        )


def test_dissent_requires_rationale():
    _, text = parse_report(
        "methodology", {"D1": "block"}, dissent=("D1",)
    )
    text = text.replace("rationale: plan was inadequate\n", "")
    with pytest.raises(phase.ConformanceError, match="requires one rationale"):
        phase.parse_dissent_dimensions(text)


def test_late_dissent_fails_closed_at_cli_boundary(tmp_path):
    args = write_cli_files(tmp_path, "methodology")
    phase2_path = Path(args[args.index("--phase2") + 1])
    text = phase2_text(
        "methodology", {"D1": "block"}, dissent=("D1",)
    )
    dissent_block = (
        "## Scoring Plan Dissent\n\n"
        "dimension_id: D1\n"
        "rationale: plan was inadequate\n\n"
    )
    text = text.replace(dissent_block, "", 1).replace(
        "## Review Body",
        f"{dissent_block}## Review Body",
        1,
    ).replace(
        'trigger: "block evidence pattern for D1"',
        'trigger: "novel post hoc trigger"',
        1,
    )
    phase2_path.write_text(text, encoding="utf-8")
    assert phase.main(args + ["--role", "methodology"]) == \
        phase.EXIT_CONFORMANCE


def test_dissent_must_name_a_dimension_committed_by_the_seat():
    report, _ = parse_report("methodology", dissent=("D2",))
    with pytest.raises(
        phase.ConformanceError, match="not committed by this seat"
    ):
        phase.check_trigger_binding(
            report, parse_plan(),
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]},
            {"D2"},
        )


def test_dissent_repairable_block_passes_binding_exemption():
    report, _ = parse_report(
        "methodology", {"D1": "block"}, dissent=("D1",)
    )
    phase.check_trigger_binding(
        report, parse_plan(),
        {dim["id"]: dim for dim in FULL["acceptance_dimensions"]}, {"D1"}
    )


def test_two_dissent_dimensions_fail():
    report, _ = parse_report(
        "methodology", dissent=("D1", "D3")
    )
    with pytest.raises(phase.ConformanceError, match="multi_dissent"):
        phase.check_trigger_binding(
            report, parse_plan(),
            {dim["id"]: dim for dim in FULL["acceptance_dimensions"]},
            {"D1", "D3"},
        )


def phase2_with_dissent_section(
    body_lines, *, late=False, role="methodology", overrides=None
) -> str:
    text = phase2_text(role, overrides)
    section = "\n".join(
        ["## Scoring Plan Dissent", "", *body_lines, ""]
    ) + "\n"
    anchor = "## Review Body" if late else "## Dimension Scores"
    return text.replace(anchor, f"{section}{anchor}", 1)


def test_empty_dissent_section_is_read_as_no_dissent():
    text = phase2_with_dissent_section([])
    assert phase.parse_dissent_dimensions(text).dimensions == set()


def test_empty_dissent_section_records_an_auditable_diagnostic():
    text = phase2_with_dissent_section([])
    diagnostics = phase.parse_dissent_dimensions(text).diagnostics
    assert len(diagnostics) == 1
    assert "[DISSENT-EMPTY-SECTION:" in diagnostics[0]


def test_observed_placeholder_retraction_prose_no_longer_aborts():
    text = phase2_with_dissent_section([
        "*(omitted — Phase 1 plan holds)*",
        "",
        "Wait — that placeholder is not permitted. Removing it.",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == set()


@pytest.mark.parametrize(
    "placeholder", ["none", "omitted", "not applicable", "N/A"]
)
def test_placeholder_words_are_not_a_dissent(placeholder):
    text = phase2_with_dissent_section([placeholder])
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_empty_dissent_section_after_dimension_scores_is_tolerated():
    text = phase2_with_dissent_section([], late=True)
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_canonical_dissent_still_parses_without_a_diagnostic():
    _, text = parse_report("methodology", {"D1": "block"}, dissent=("D1",))
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == {"D1"}
    assert parsed.diagnostics == []


def test_claimed_dissent_without_dimension_id_still_aborts():
    text = phase2_with_dissent_section(["rationale: plan was inadequate"])
    with pytest.raises(
        phase.ConformanceError, match="must name dimension_id"
    ):
        phase.parse_dissent_dimensions(text)


def test_duplicate_dissent_dimension_ids_still_abort():
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "dimension_id: D1",
        "rationale: plan was inadequate again",
    ])
    with pytest.raises(
        phase.ConformanceError, match="duplicate dimension_id"
    ):
        phase.parse_dissent_dimensions(text)


def test_claimed_dissent_after_dimension_scores_still_aborts():
    text = phase2_with_dissent_section(
        ["dimension_id: D1", "rationale: plan was inadequate"], late=True
    )
    with pytest.raises(
        phase.ConformanceError, match="must precede"
    ):
        phase.parse_dissent_dimensions(text)


def test_duplicate_empty_dissent_headings_still_abort():
    text = phase2_with_dissent_section([])
    text = text.replace(
        "## Scoring Plan Dissent",
        "## Scoring Plan Dissent\n\n## Scoring Plan Dissent",
        1,
    )
    with pytest.raises(
        phase.ConformanceError, match="duplicate ## Scoring Plan Dissent"
    ):
        phase.parse_dissent_dimensions(text)


def test_absent_dissent_section_emits_no_diagnostic():
    parsed = phase.parse_dissent_dimensions(phase2_text("methodology"))
    assert parsed.dimensions == set()
    assert parsed.diagnostics == []


def test_empty_section_diagnostic_reports_the_non_blank_line_count():
    text = phase2_with_dissent_section(["prose one", "", "prose two"])
    diagnostic = phase.parse_dissent_dimensions(text).diagnostics[0]
    assert "2 non-blank line(s)" in diagnostic


@pytest.mark.parametrize("field_line", [
    "- dimension_id: D1",
    "* dimension_id: D1",
    "+ dimension_id: D1",
    "> dimension_id: D1",
    "1. dimension_id: D1",
    "**dimension_id**: D1",
    "`dimension_id`: D1",
    "  dimension_id: D1",
    "dimension_id：D1",
    "- [ ] dimension_id: D1",
    "- [x] dimension_id: D1",
    "* [X] rationale: the phase 1 plan was inadequate",
    "| dimension_id: D1 |",
    "[dimension_id]: D1",
    "_dimension_id_: D1",
    "dimension id: D1",
    "- rationale: the phase 1 plan was inadequate",
    "**rationale**: the phase 1 plan was inadequate",
    "| rationale: the phase 1 plan was inadequate |",
    "[dimension_id](#dissent): D1",
    "[rationale][note]: the phase 1 plan was inadequate",
    "<b>dimension_id</b>: D1",
    "[dimension_id](https://example.com/a:b): D1",
    "[rationale](https://example.com): the phase 1 plan was inadequate",
    "> | dimension_id: D1 |",
    "\tdimension_id: D1",
])
def test_non_canonical_dissent_field_shape_aborts(field_line):
    text = phase2_with_dissent_section([field_line])
    with pytest.raises(
        phase.ConformanceError,
        match="DISSENT-HIDDEN|DISSENT-RAW-HTML|canonical unbulleted",
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("hidden", [
    ["```", "dimension_id: D1", "rationale: plan was inadequate", "```"],
    ["<!-- dimension_id: D1 -->", "<!-- rationale: plan was inadequate -->"],
    ["## dimension_id: D1", "## rationale: plan was inadequate"],
])
def test_a_dissent_hidden_from_the_sanitizers_still_aborts(hidden):
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(phase2_with_dissent_section(hidden))


@pytest.mark.parametrize("wrapper", [
    ("## dimension_id: D3", "## rationale: second plan was inadequate"),
    ("<!-- dimension_id: D3 -->", "<!-- rationale: second -->"),
    ("```", "dimension_id: D3", "rationale: second", "```"),
])
def test_a_canonical_dissent_cannot_hide_a_second_laundered_one(wrapper):
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: plan was inadequate",
        *wrapper,
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("body", [
    ["```", "(omitted — the Phase 1 plan holds)", "```"],
    ["<!-- no dissent; the Phase 1 plan holds -->"],
])
def test_a_wrapper_carrying_no_field_stays_tolerated(body):
    parsed = phase.parse_dissent_dimensions(phase2_with_dissent_section(body))
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_a_field_shaped_heading_outside_the_span_is_not_a_dissent():
    text = phase2_with_dissent_section(["*(omitted)*"]).replace(
        "## Review Body", "## Rationale: Additional notes\n\nprose\n\n"
        "## Review Body", 1
    )
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_a_fenced_heading_does_not_end_the_scanned_span():
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "```",
        "## Notes",
        "dimension_id: D3",
        "rationale: second plan was inadequate",
        "```",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("sample", [
    "a\n```\nb\n```\nc",
    "a\n~~~\nb\n~~~\nc",
    "a\n````\nb\n```\nc\n````\nd",
    "a\n```py`\nb\n",
    "a\n   ```\nb\n```\nc",
    "a\n```\nb",
    "x\r\ny\n```\nz\n```\n",
])
def test_local_fence_state_agrees_with_the_shared_stripper(sample):
    unfenced = [
        line for line, fenced in phase._lines_with_fence_state(sample)
        if not fenced
    ]
    assert unfenced == panel.strip_fences(sample)


@pytest.mark.parametrize("fence", ["```", "~~~", "````"])
def test_a_fenced_structural_heading_does_not_end_the_scanned_span(fence):
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: plan was inadequate",
        fence,
        "## Dimension Scores",
        "dimension_id: D3",
        "rationale: second plan was inadequate",
        fence,
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_a_backtick_fence_with_a_backtick_info_string_is_not_a_fence():
    text = phase2_with_dissent_section([
        "```py`",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_a_commented_heading_ends_the_span_and_credits_nothing():
    text = phase2_with_dissent_section([
        "<!--",
        "## Notes",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "-->",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == set()


def test_a_comment_marker_inside_a_fence_does_not_leak_the_span():
    text = phase2_with_dissent_section([
        "```", "<!-- an unmatched marker in an example", "```",
    ]).replace(
        "## Review Body\n\n",
        "## Review Body\n\nrationale: the seat explains itself here\n\n",
        1,
    )
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_an_inline_code_comment_marker_does_not_leak_the_span():
    text = phase2_with_dissent_section([
        "The literal `<!--` token is discussed here without a closer.",
    ]).replace(
        "## Review Body\n\n",
        "## Review Body\n\nrationale: the seat explains itself here\n\n",
        1,
    )
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_a_duplicate_field_hidden_in_a_fence_is_counted_not_matched():
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "```",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "```",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_a_commented_out_dissent_is_not_credited_as_one():
    text = phase2_with_dissent_section([
        "<!--", "dimension_id: D1", "rationale: plan was inadequate", "-->",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_a_commented_out_dissent_cannot_excuse_a_drifting_trigger(tmp_path):
    args = write_cli_files(tmp_path, "methodology")
    phase2_path = Path(args[args.index("--phase2") + 1])
    text = phase2_with_dissent_section(
        ["<!--", "dimension_id: D1", "rationale: plan was inadequate", "-->"],
        overrides={"D1": "block"},
    ).replace(
        'trigger: "block evidence pattern for D1"',
        'trigger: "novel post hoc trigger never committed in phase 1"',
        1,
    )
    phase2_path.write_text(text, encoding="utf-8")
    assert phase.main(args + ["--role", "methodology"]) == \
        phase.EXIT_CONFORMANCE


@pytest.mark.parametrize("opener_line", [
    "<!-- an aside --> <!--",
    "<!-- an aside --><!--",
])
def test_a_comment_reopened_on_its_opening_line_still_hides(opener_line):
    text = phase2_with_dissent_section([
        opener_line,
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "-->",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_a_comment_reopened_on_its_closing_line_still_hides():
    text = phase2_with_dissent_section([
        "<!--",
        "an aside",
        "--> visible again <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "-->",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("opener", [
    "- <!--", "* <!--", "+ <!--", "1. <!--", "1) <!--",
    "> <!--", "> - <!--", "  - <!--", "-   <!--",
    "-    <!--", ">   <!--", ">    <!--",
    "> \t<!--", " > \t<!--",
])
def test_a_container_prefixed_opener_still_hides(opener):
    text = phase2_with_dissent_section([
        opener,
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("indented", [
    "    - <!-- a draft this seat withdrew",
    "     > <!--",
    "    1. <!--",
    "\t- <!--",
    "-     <!--",
    ">     <!--",
    "> - \t<!--",
    "  - \t<!--",
    " 1. \t<!--",
])
def test_an_indented_container_marker_aborts(indented):
    text = phase2_with_dissent_section([
        indented,
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("marker", ["2.", "9)", "10.", "  2."])
def test_an_ordered_marker_mid_paragraph_aborts(marker):
    text = phase2_with_dissent_section([
        "Reviewed the plan and stand by it.",
        f"{marker} <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("marker", ["1.", "1)", "2.", "10.", "-", ">"])
def test_a_container_marker_at_a_block_start_still_opens(marker):
    text = phase2_with_dissent_section([
        f"{marker} <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("closer,marker", [
    ("---", "2."), ("***", "9)"), ("___", "10."),
    ("### an aside", "2."), ("#### deeper", "2."), ("#", "2."),
    ("-", "2."),
])
def test_a_paragraph_closing_line_restores_every_marker(closer, marker):
    text = phase2_with_dissent_section([
        "Reviewed the plan and stand by it.",
        closer,
        f"{marker} <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "<!-- -->",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_a_deeply_nested_quote_line_resolves_without_backtracking():
    line = "> " * 24 + "prose that never opens a comment"
    started = time.perf_counter()
    assert phase._opens_comment(line, paragraph_open=False) is False
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize("comment_block", [
    ["<!-- an aside -->"],
    ["<!--", "an aside", "-->"],
    ["<!-- an aside", "-->"],
])
def test_a_comment_block_is_not_a_paragraph(comment_block):
    text = phase2_with_dissent_section([
        *comment_block,
        "2. <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("nested", ["- 2. <!--", "> 2. <!--", "> - 2. <!--"])
def test_a_nested_marker_after_a_paragraph_aborts(nested):
    text = phase2_with_dissent_section([
        "Standing by the plan.",
        nested,
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("orphan", ["==", "--", "=", "===="])
def test_a_marker_after_an_orphan_setext_line_aborts(orphan):
    text = phase2_with_dissent_section([
        orphan,
        "2. <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("marker", ["-", "*", "+"])
def test_a_lone_bullet_at_a_block_start_is_an_empty_list_item(marker):
    text = phase2_with_dissent_section([
        marker,
        "2. <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "<!-- -->",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("marker", ["*", "+", "2.", "10)"])
def test_a_marker_after_a_lone_list_marker_aborts(marker):
    text = phase2_with_dissent_section([
        "Standing by the plan.",
        marker,
        "2. <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


def test_a_setext_underline_closes_the_paragraph_above_it():
    text = phase2_with_dissent_section([
        "An underlined heading",
        "===",
        "2. <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "<!-- -->",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("whitespace", ["　", " ", " ", "\x0c"])
def test_a_marker_after_exotic_whitespace_aborts(whitespace):
    text = phase2_with_dissent_section([
        "Reviewed the plan and stand by it.",
        whitespace,
        "2. <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("marker", ["1.", "1)", "-", "*", ">"])
def test_a_paragraph_interrupting_marker_still_opens(marker):
    text = phase2_with_dissent_section([
        "Reviewed the plan and stand by it.",
        f"{marker} <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_a_balanced_container_prefixed_comment_hides_nothing_after():
    text = phase2_with_dissent_section([
        "- <!-- drafted and withdrawn -->",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


@pytest.mark.parametrize("container,opener", [
    ("- an earlier note", "2. <!--"),
    ("- an earlier note", "    <!--"),
    ("- an earlier note", "\t<!--"),
    ("- an earlier note", "- 2. <!--"),
    ("> an earlier note", "> 2. <!--"),
    ("> an earlier note", ">     <!--"),
])
def test_an_opener_inside_an_open_container_aborts(
    container, opener
):
    text = phase2_with_dissent_section([
        container,
        opener,
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "-->",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


def test_an_angle_bracket_field_label_is_read_as_prose():
    text = phase2_with_dissent_section(["<dimension_id>: D1"])
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_an_indented_opener_continuing_a_paragraph_aborts():
    text = phase2_with_dissent_section([
        "Reviewed the plan and stand by it.",
        "    <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "-->",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("line,entering,expected", [
    ("<!--", False, True),
    ("- <!--", False, True),
    ("> <!--", False, True),
    ("1. <!--", False, True),
    ("- <!-- a -->", False, False),
    ("- text <!--", False, False),
    ("    <!--", False, False),
    ("    - <!--", False, False),
    ("     > <!--", False, False),
    ("-     <!--", False, False),
    (">     <!--", False, False),
    ("   - <!--", False, True),
    (">    <!--", False, True),
    ("- `<!--`", False, False),
    ("<!-->", False, False),
    ("<!--->", False, False),
    ("<!-- -->", False, False),
    ("<!--x-->", False, False),
    ("<!-- a --> <!--", False, True),
    ("<!-- a --><!--", False, True),
    ("<!-- a --> <!-- b -->", False, False),
    ("   <!--", False, True),
    ("    <!--", False, False),
    ("prose <!--", False, False),
    ("plain prose", False, False),
    ("still inside", True, True),
    ("--> out", True, False),
    ("--> out <!--", True, True),
    ("-->", True, False),
])
def test_comment_state_after_resolves_by_order(line, entering, expected):
    assert phase._comment_state_after(line, commented=entering) is expected


@pytest.mark.parametrize("empty_comment", ["<!-->", "<!--->", "<!-- -->"])
def test_a_commonmark_empty_comment_hides_nothing_after(empty_comment):
    text = phase2_with_dissent_section([
        empty_comment,
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_a_comment_closed_and_reopened_then_closed_hides_nothing_after():
    text = phase2_with_dissent_section([
        "<!-- drafted --> <!-- reviewed -->",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_a_comment_opened_after_prose_on_its_line_aborts():
    text = phase2_with_dissent_section([
        "an aside <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "-->",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


def test_an_unbackticked_marker_in_a_rationale_now_aborts_loudly():
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: the card left an unclosed <!-- marker in its own output",
        "dimension_id: D2",
        "rationale: the second plan was inadequate too",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


def test_a_canonical_rationale_may_mention_comment_syntax():
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: the seat wrote `<!--` and `-->` in its explanation",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_an_inline_comment_that_closes_restores_the_parse():
    text = phase2_with_dissent_section([
        "Reviewed the plan. <!-- aside --> Standing by the dissent:",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_a_comment_opened_before_the_heading_credits_no_dissent():
    text = phase2_text("methodology").replace(
        "## Dimension Scores",
        "<!--\n\n## Scoring Plan Dissent\n\ndimension_id: D1\n"
        "rationale: plan was inadequate\n\n-->\n\n## Dimension Scores",
        1,
    )
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_an_indented_comment_marker_aborts():
    text = phase2_with_dissent_section([
        "    <!-- an indented example with no closer",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


def test_a_nested_paren_link_destination_is_a_declared_limit():
    for line in (
        "[dimension_id](https://e/x_(y_(z))w): D1",
        "dimension_id&#58; D1",
    ):
        text = phase2_with_dissent_section([line])
        assert phase.parse_dissent_dimensions(text).dimensions == set()


def test_a_quoted_attribute_raw_html_field_now_aborts():
    text = phase2_with_dissent_section([
        '<span title="x>y">dimension_id</span>: D1',
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-RAW-HTML"):
        phase.parse_dissent_dimensions(text)


def test_one_nesting_level_in_a_link_destination_still_aborts():
    text = phase2_with_dissent_section([
        "[dimension_id](https://e/x_(y)z): D1",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


def test_the_diagnostic_counts_fenced_placeholder_prose():
    text = phase2_with_dissent_section([
        "```", "(omitted — the Phase 1 plan holds)", "```",
    ])
    diagnostic = phase.parse_dissent_dimensions(text).diagnostics[0]
    assert "0 non-blank line(s)" not in diagnostic


def test_a_fenced_block_elsewhere_leaves_the_dissent_section_alone():
    text = phase2_with_dissent_section(["*(omitted)*"]).replace(
        "## Review Body", "## Review Body\n\n```\ndimension_id: D1\n```", 1
    )
    parsed = phase.parse_dissent_dimensions(text)
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_bulleted_multi_dissent_cannot_bypass_the_cardinality_gate():
    text = phase2_with_dissent_section([
        "- dimension_id: D1",
        "- rationale: first plan was inadequate",
        "- dimension_id: D3",
        "- rationale: second plan was inadequate",
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("wrapper", [
    ("- dimension_id: D3", "- rationale: second plan was inadequate"),
    ("| dimension_id: D3 |", "| rationale: second plan was inadequate |"),
    ("- [ ] dimension_id: D3", "- [ ] rationale: second plan was inadequate"),
    ("[dimension_id](#d): D3", "[rationale](#d): second plan was inadequate"),
    ("[dimension_id](https://e.com): D3",
     "[rationale](https://e.com): second"),
])
def test_a_canonical_dissent_cannot_hide_a_second_decorated_one(wrapper):
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: plan was inadequate",
        *wrapper,
    ])
    with pytest.raises(
        phase.ConformanceError, match="DISSENT-HIDDEN|canonical unbulleted"
    ):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("prose", [
    "No dissent, so there is no dimension_id: line under this heading.",
    "I dissent from D1: the plan held after all, so nothing is claimed.",
    "Note: the Phase 1 plan holds.",
    "Dissent: none.",
    "無異議，dimension_id 已省略：Phase 1 計畫維持不變",
    "異議なし：dimension_id は省略しました。",
    "이견 없음: dimension_id 줄은 생략했습니다.",
])
def test_prose_carrying_a_colon_stays_tolerated(prose):
    parsed = phase.parse_dissent_dimensions(
        phase2_with_dissent_section([prose])
    )
    assert parsed.dimensions == set()
    assert len(parsed.diagnostics) == 1


def test_tolerated_empty_dissent_section_still_binds_every_trigger(tmp_path):
    args = write_cli_files(tmp_path, "methodology")
    phase2_path = Path(args[args.index("--phase2") + 1])
    text = phase2_with_dissent_section(
        ["*(omitted)*"], overrides={"D1": "block"}
    ).replace(
        'trigger: "block evidence pattern for D1"',
        'trigger: "novel post hoc trigger never committed in phase 1"',
        1,
    )
    phase2_path.write_text(text, encoding="utf-8")
    assert phase.main(args + ["--role", "methodology"]) == \
        phase.EXIT_CONFORMANCE


def test_cli_passes_and_prints_diagnostic_for_empty_dissent_section(
    tmp_path, capsys
):
    args = write_cli_files(tmp_path, "methodology")
    phase2_path = Path(args[args.index("--phase2") + 1])
    phase2_path.write_text(
        phase2_with_dissent_section([]), encoding="utf-8"
    )
    assert phase.main(args + ["--role", "methodology"]) == phase.EXIT_PASS
    assert "[DISSENT-EMPTY-SECTION:" in capsys.readouterr().out


def test_fatal_trigger_for_nonmandatory_dimension_fails():
    text = phase1_text("eic").replace(
        "what_triggers_warn: warn evidence pattern for D5 requiring clarification",
        "what_triggers_warn: warn evidence pattern for D5 requiring clarification\n"
        "what_triggers_fatal: forbidden fatal trigger",
    )
    with pytest.raises(phase.ConformanceError, match="forbidden"):
        phase.parse_phase1("p1.md", text, FULL, "eic")


def test_nonmandatory_block_class_fails_phase_checker(tmp_path):
    args = write_cli_files(tmp_path, "perspective")
    phase2_path = Path(args[args.index("--phase2") + 1])
    text = phase2_path.read_text(encoding="utf-8").replace(
        "### D4: cross_disciplinary_relevance\nscore: pass",
        "### D4: cross_disciplinary_relevance\n"
        "score: block\n"
        "block_class: repairable\n"
        'trigger: "block trigger"',
    )
    phase2_path.write_text(text, encoding="utf-8")
    assert phase.main(args + ["--role", "perspective"]) == 3


@pytest.mark.parametrize(
    "body",
    [
        "### W1: no anchor\n**Severity**: Critical\n**Problem**: no anchor",
        "### W1: long quote\n**Severity**: Major\n**Evidence Anchor**: text: "
        "\"one two three four five six seven eight nine ten eleven twelve "
        "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty "
        "twentyone twentytwo twentythree twentyfour twentyfive twentysix\"",
        "### W1: empty absence\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence:",
        "### W1: incomplete absence\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence: x",
        "### W1: missing expected item\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence: Methods — expected ; checked appendix",
        "### W1: missing checked surfaces\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence: Methods — expected ethics statement; checked",
        "### W1: missing literal separator space\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence: Methods — expected ethics statement;checked appendix",
        "### W1: doubled separator space\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence: Methods — expected ethics statement;  checked appendix",
        "### W1: repeated separators\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence: Methods — expected ; checked appendix "
        "— expected ethics statement; checked supplement",
        "### W1: reversed separators\n**Severity**: Critical\n"
        "**Evidence Anchor**: absence: Methods; checked appendix — expected ethics statement",
    ],
)
def test_critical_major_anchor_failures(body):
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError):
        phase.check_scoring_seat_anchors(report)


@pytest.mark.parametrize(
    "body",
    [
        '### W1: quoted defect\n**Severity**: Critical\n'
        '**Evidence Anchor**: text: "short exact quote" p. 2',
        "### W1: missing surfaces\n**Severity**: Major\n"
        "**Evidence Anchor**: absence: Methods — expected an ethics statement; "
        "checked Methods, appendix, and supplement",
    ],
)
def test_compliant_critical_major_anchors_pass(body):
    report, _ = parse_report("eic", body=body)
    phase.check_scoring_seat_anchors(report)


def test_two_findings_cannot_share_one_anchor():
    body = (
        "### W1: first\n"
        "**Severity**: Critical\n"
        '**Evidence Anchor**: text: "first quote" p. 1\n'
        "**Severity**: Major\n"
        "### W2: second\n"
        "**Severity**: Major"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError):
        phase.check_scoring_seat_anchors(report)


def test_two_independently_anchored_findings_pass():
    body = (
        "### W1: first\n"
        "**Severity**: Critical\n"
        '**Evidence Anchor**: text: "first quote" p. 1\n'
        "### W2: second\n"
        "**Severity**: Major\n"
        "**Evidence Anchor**: absence: Methods — expected an ethics statement; "
        "checked Methods and appendix"
    )
    report, _ = parse_report("eic", body=body)
    phase.check_scoring_seat_anchors(report)


def test_multiple_minor_severities_in_one_finding_fail():
    body = """### W1: bundled minor findings
**Severity**: Minor
first
**Severity**: Minor
second"""
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="FINDING-GRAMMAR"):
        phase.check_scoring_seat_anchors(report)


def test_same_line_duplicate_severity_declarations_fail():
    body = (
        "### W1: hidden critical\n"
        "**Severity**: Minor and **Severity**: Critical"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="FINDING-GRAMMAR"):
        phase.check_scoring_seat_anchors(report)


def test_same_line_pipe_separated_severity_pair_fails():
    for pair in ("Minor | **Severity**: Critical",
                 "Critical | **Severity**: Minor"):
        body = (
            "### W1: table smuggle\n"
            f"**Severity**: {pair}"
        )
        report, _ = parse_report("eic", body=body)
        with pytest.raises(
            phase.ConformanceError, match="exactly one parseable Severity"
        ):
            phase.check_scoring_seat_anchors(report)


def test_cross_line_severity_supersession_takes_last(capsys):
    body = (
        "### W1: construct mismatch\n"
        "**Severity**: Major\n"
        "Correction: recording this as Critical; the Severity line below "
        "supersedes the line above.\n"
        "**Severity**: Critical\n"
        '**Evidence Anchor**: text: "quote" p. 1'
    )
    report, _ = parse_report("eic", body=body)
    phase.check_scoring_seat_anchors(report)
    assert (
        "[SEVERITY-SUPERSEDED: p2.md: W1: construct mismatch: "
        "Major -> Critical]"
    ) in capsys.readouterr().out


def test_unparseable_severity_declaration_still_fails():
    body = (
        "### W1: bad value\n"
        "**Severity**: High"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(
        phase.ConformanceError, match="exactly one parseable Severity"
    ):
        phase.check_scoring_seat_anchors(report)


def test_revisited_severity_value_still_fails():
    body = (
        "### W1: bundled pair\n"
        "**Severity**: Minor\n"
        "first\n"
        "**Severity**: Major\n"
        "second\n"
        "**Severity**: Minor"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(
        phase.ConformanceError, match="strictly escalating"
    ):
        phase.check_scoring_seat_anchors(report)


def test_deescalating_severity_pair_still_fails():
    body = (
        "### W1: fabricated denominators\n"
        "**Severity**: Critical\n"
        "The paper invents denominators.\n"
        "**Severity**: Minor"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(
        phase.ConformanceError, match="strictly escalating"
    ):
        phase.check_scoring_seat_anchors(report)


def test_distinct_severity_bundle_still_fails():
    body = (
        "### W1: bundled triple\n"
        "**Severity**: Critical\n"
        "first\n"
        "**Severity**: Major\n"
        "second\n"
        "**Severity**: Minor"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(
        phase.ConformanceError, match="strictly escalating"
    ):
        phase.check_scoring_seat_anchors(report)


def test_escalating_supersession_operative_value_needs_anchor():
    body = (
        "### W1: upgraded finding\n"
        "**Severity**: Minor\n"
        "on reflection this forecloses the design claim\n"
        "**Severity**: Major"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="ANCHOR-MISSING"):
        phase.check_scoring_seat_anchors(report)


def test_noncanonical_heading_and_severity_label_fail_together():
    body = (
        "### Weakness 1: fabricated denominators\n"
        "**Severity:** Critical"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="FINDING-GRAMMAR"):
        phase.check_scoring_seat_anchors(report)


def test_same_line_duplicate_anchor_declarations_fail():
    body = (
        "### W1: duplicate anchors\n"
        "**Severity**: Critical\n"
        '**Evidence Anchor**: text: "first" and '
        '**Evidence Anchor**: text: "second"'
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="ANCHOR-MISSING"):
        phase.check_scoring_seat_anchors(report)


def test_same_line_duplicate_minor_anchor_declarations_fail():
    body = (
        "### W1: duplicate optional anchors\n"
        "**Severity**: Minor\n"
        '**Evidence Anchor**: text: "first" and '
        '**Evidence Anchor**: text: "second"'
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="FINDING-GRAMMAR"):
        phase.check_scoring_seat_anchors(report)


def test_malformed_minor_anchor_declaration_fails():
    body = (
        "### W1: malformed optional anchor\n"
        "**Severity**: Minor\n"
        '**Evidence Anchor:** text: "quote"'
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="FINDING-GRAMMAR"):
        phase.check_scoring_seat_anchors(report)


def test_indented_bullet_fields_still_enforce_anchor_gate():
    body = """### W1: indented finding
  - **Severity**: Critical
  - **Confidence**: 5 — core expertise"""
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="ANCHOR-MISSING"):
        phase.check_scoring_seat_anchors(report)


@pytest.mark.parametrize(
    "anchor",
    (
        '`text: §5 "short exact quote"`',
        '[`text: §5 "short exact quote"`]',
        '[text: §5 "short exact quote"]',
        "text: §5 “short exact quote”",
        "equation: Eq. [3]",
        "[equation: Eq. [3]]",
        'text: §5 "short exact quote" per `df`',
        '`text: §5 "short exact quote" per `df``',
        "text: §2 “the term “quality culture” is undefined”",
        'text: §2 "he said “quality culture” often"',
    ),
)
def test_whole_value_wrapped_template_anchor_is_normalised_and_accepted(anchor):
    body = (
        "### W1: template-shaped finding\n"
        "**Severity**: Critical\n"
        f"**Evidence Anchor**: {anchor}"
    )
    report, _ = parse_report("eic", body=body)
    phase.check_scoring_seat_anchors(report)


@pytest.mark.parametrize(
    "anchor",
    (
        '[`text`: §5 "short exact quote"]',
        '`text` — §5 "short exact quote"',
    ),
)
def test_type_only_wrapping_anchor_is_rejected(anchor):
    body = (
        "### W1: malformed type wrapping\n"
        "**Severity**: Critical\n"
        f"**Evidence Anchor**: {anchor}"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="ANCHOR-INVALID"):
        phase.check_scoring_seat_anchors(report)


@pytest.mark.parametrize(
    "anchor",
    (
        '`text: §5 "short exact quote"',
        'text: §5 "short exact quote"`',
        '[text: §5 "short exact quote"',
        'text: §5 "short exact quote"]',
        'text: §5 "short exact quote"`]',
        '[text: §5 "short exact quote"] trailing]',
        '[ text: §5 "short exact quote" ]',
        '[[text: §5 "short exact quote"]]',
        '``text: §5 "short exact quote"``',
        '` text: §5 "short exact quote" `',
        '[`text: §5 "short exact quote"]',
        '[text: §5 "short exact quote"`]',
        "equation: Eq. ]3[",
    ),
)
def test_unpaired_or_repeated_whole_value_wrappers_are_rejected(anchor):
    body = (
        "### W1: malformed whole-value wrapper\n"
        "**Severity**: Critical\n"
        f"**Evidence Anchor**: {anchor}"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="ANCHOR-INVALID"):
        phase.check_scoring_seat_anchors(report)


@pytest.mark.parametrize(
    "anchor",
    (
        'text: §5 "short exact quote”',
        'text: §5 “short exact quote"',
        'text: §5 "outer “inner”',
        'text: §5 “outer "inner”"',
    ),
)
def test_hybrid_double_quote_pairs_are_rejected(anchor):
    body = (
        "### W1: mismatched quote pair\n"
        "**Severity**: Critical\n"
        f"**Evidence Anchor**: {anchor}"
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="ANCHOR-INVALID"):
        phase.check_scoring_seat_anchors(report)


def test_combined_template_fields_are_parsed():
    body = (
        "### W1: combined fields\n"
        "  - **Severity**: Major | **Evidence Anchor**: "
        "`absence: Methods — expected an ethics statement; "
        "checked Methods and appendix` | "
        "**Confidence**: 4 — core expertise"
    )
    report, _ = parse_report("eic", body=body)
    phase.check_scoring_seat_anchors(report)


def test_h4_finding_under_generic_h3_fails():
    body = (
        "### Commentary\n"
        "#### W1: hidden finding\n"
        "**Severity**: Critical\n"
        '**Evidence Anchor**: text: "quote" p. 1'
    )
    report, _ = parse_report("eic", body=body)
    with pytest.raises(phase.ConformanceError, match="own ### W<n>"):
        phase.check_scoring_seat_anchors(report)


def test_severity_outside_review_body_fails():
    report, text = parse_report("eic")
    report.text = text + (
        "\n## Appendix\n### W1: misplaced\n"
        "**Severity**: Critical\n"
        '**Evidence Anchor**: text: "quote" p. 1'
    )
    with pytest.raises(phase.ConformanceError, match="outside"):
        phase.check_scoring_seat_anchors(report)


def test_flat_severity_without_finding_heading_fails():
    report, _ = parse_report(
        "eic",
        body=(
            "**Severity**: Critical\n"
            '**Evidence Anchor**: text: "quote" p. 1'
        ),
    )
    with pytest.raises(phase.ConformanceError, match="own ### finding"):
        phase.check_scoring_seat_anchors(report)


@pytest.mark.parametrize("label", ("severity", "sEvErItY"))
def test_case_variant_severity_without_finding_heading_fails(label):
    report, _ = parse_report(
        "eic",
        body=f"Commentary line with **{label}**: Critical",
    )
    with pytest.raises(phase.ConformanceError, match="own ### finding"):
        phase.check_scoring_seat_anchors(report)


@pytest.mark.parametrize("label", ("evidence anchor", "eViDeNcE aNcHoR"))
def test_case_variant_optional_anchor_declaration_fails(label):
    report, _ = parse_report(
        "eic",
        body=(
            "### W1: malformed optional anchor\n"
            "**Severity**: Minor\n"
            f'**{label}**: text: "quote"'
        ),
    )
    with pytest.raises(phase.ConformanceError, match="FINDING-GRAMMAR"):
        phase.check_scoring_seat_anchors(report)


def test_missing_review_body_fails_anchor_family():
    report, _ = parse_report("eic")
    report.text = report.text.replace("## Review Body", "## Commentary")
    with pytest.raises(phase.ConformanceError, match="REVIEW-BODY-MISSING"):
        phase.check_scoring_seat_anchors(report)


def da_text(ids=("C1",), anchors=None, major_rows=()):
    anchors = anchors or {finding_id: 'text: "quote" p. 1' for finding_id in ids}
    rows = "\n".join(
        f"| {finding_id} | Issue | {anchors.get(finding_id, '')} |"
        for finding_id in ids
    )
    return phase2_text(
        "da",
        body=(
            "#### CRITICAL\n"
            "| # | Issue | Evidence Anchor |\n"
            "|---|-------|-----------------|\n" + rows + "\n\n"
            "#### MAJOR\n"
            "| # | Issue | Evidence Anchor |\n"
            "|---|-------|-----------------|\n" + "\n".join(major_rows)
        ),
    )


def test_da_empty_critical_anchor_fails():
    report = panel.parse_report("da.md", da_text(anchors={"C1": ""}), FULL)
    with pytest.raises(phase.ConformanceError, match="ANCHOR-MISSING"):
        phase.check_da_anchors(report)


def test_da_ids_must_be_dense():
    report = panel.parse_report("da.md", da_text(ids=("C2",)), FULL)
    with pytest.raises(phase.ConformanceError, match="dense"):
        phase.check_da_anchors(report)


def test_da_conforming_table_passes():
    report = panel.parse_report("da.md", da_text(ids=("C1", "C2")), FULL)
    phase.check_da_anchors(report)


@pytest.mark.parametrize(
    "old,new,fragment",
    [
        (
            "| # | Issue | Evidence Anchor |",
            "| # | # | Evidence Anchor |",
            "exactly one #",
        ),
        (
            "| # | Issue | Evidence Anchor |",
            "| # | Evidence Anchor | Evidence Anchor |",
            "exactly one #",
        ),
        (
            "| # | Issue | Evidence Anchor |",
            "| ID | Issue | Anchor |",
            "missing table header",
        ),
        ("| C2 | Issue |", "| C1 | Issue |", "duplicate CRITICAL ID"),
        ("| C2 | Issue |", "| X2 | Issue |", "invalid CRITICAL ID"),
    ],
)
def test_da_header_and_critical_id_gates_fail_phase_checker(
    old, new, fragment
):
    report = panel.parse_report(
        "da.md", da_text(ids=("C1", "C2")).replace(old, new, 1), FULL
    )
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match=fragment,
    ):
        phase.check_da_anchors(report)


def test_da_shadow_table_fails_phase_checker():
    canonical = (
        '| # | Issue | Evidence Anchor |\n'
        '|---|-------|-----------------|\n'
        '| C1 | Issue | text: "quote" p. 1 |'
    )
    shadowed = (
        '| ID | Issue | Anchor |\n'
        '|---|-------|--------|\n'
        '| C1 | Issue | text: "quoted evidence" p. 1 |\n\n'
        '| # | Issue | Evidence Anchor |\n'
        '|---|-------|-----------------|'
    )
    report = panel.parse_report(
        "da.md", da_text(ids=("C1",)).replace(canonical, shadowed, 1), FULL
    )
    with pytest.raises(phase.ConformanceError, match="first nonblank line"):
        phase.check_da_anchors(report)


def test_da_standalone_critical_fails_phase_checker():
    text = da_text().replace(
        "#### CRITICAL",
        "### Further adversarial challenge\n"
        "- **Severity**: Critical | **Confidence**: 5 (statistics)\n\n"
        "#### CRITICAL",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="standalone Severity"):
        phase.check_da_anchors(report)


@pytest.mark.parametrize("label", ("severity", "sEvErItY"))
def test_da_case_variant_standalone_critical_fails_phase_checker(label):
    text = da_text().replace(
        "#### CRITICAL",
        "### Further adversarial challenge\n"
        f"This is **{label}**: Critical and no revision cures it.\n\n"
        "#### CRITICAL",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="standalone Severity"):
        phase.check_da_anchors(report)


def test_da_extra_issue_table_band_fails_phase_checker():
    text = da_text().replace(
        "#### MAJOR",
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        "| # | Issue | Evidence Anchor |\n"
        "|---|-------|-----------------|\n"
        '| C1 | impossible df | text: "n=41" p. 4 |\n\n'
        "#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(
        phase.ConformanceError, match="unexpected issue-table band"
    ):
        phase.check_da_anchors(report)


@pytest.mark.parametrize(
    ("lead_in", "header"),
    (
        ("The following issues invalidate the claim:\n\n",
         "| # | Issue | Evidence Anchor |"),
        ("", "| # | Issue | evidence anchor |"),
        ("", "# | Issue | Evidence Anchor"),
    ),
)
def test_da_disguised_extra_issue_table_band_fails_phase_checker(
    lead_in, header
):
    text = da_text().replace(
        "#### MAJOR",
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        f"{lead_in}{header}\n"
        "|---|-------|-----------------|\n"
        '| C9 | impossible df | text: "n=41" p. 4 |\n\n'
        "#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(
        phase.ConformanceError, match="unexpected issue-table band"
    ):
        phase.check_da_anchors(report)


@pytest.mark.parametrize("placement", ("preamble", "extra_h2"))
def test_da_issue_table_outside_canonical_bands_fails_phase(placement):
    table = (
        "| # | Issue | Evidence Anchor |\n"
        "|---|-------|-----------------|\n"
        '| C9 | impossible df | text: "n=41" p. 4 |\n'
    )
    text = da_text()
    if placement == "preamble":
        text = text.replace("#### CRITICAL", table + "\n#### CRITICAL", 1)
    else:
        text += "\n## Appendix\n" + table
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


def test_da_internal_header_whitespace_fails_phase_checker():
    text = da_text().replace(
        "#### MAJOR",
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        "# | Issue | Evidence   Anchor\n"
        "---|-------|-----------------\n"
        'C9 | impossible df | text: "n=41" p. 4\n\n'
        "#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


@pytest.mark.parametrize(
    "header",
    (
        "| ID | Issue | Evidence Anchor |",
        "| # | Issue | Evidence |",
        "| **#** | Issue | **Evidence Anchor** |",
        "| `#` | Issue | `Evidence Anchor` |",
    ),
)
def test_da_partial_or_formatted_issue_header_fails_phase(header):
    text = da_text().replace(
        "#### MAJOR",
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        f"{header}\n"
        "|---|-------|-----------------|\n"
        '| C9 | impossible df | text: "n=41" p. 4 |\n\n'
        "#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


@pytest.mark.parametrize(
    "header",
    (
        "| ID | Issue | [Evidence Anchor][anchor] |",
        r"| \# | Issue | Evidence |",
        '| ID | Issue | <span title="x>y">Evidence Anchor</span> |',
    ),
)
def test_da_commonmark_visible_issue_header_fails_phase(header):
    text = da_text().replace(
        "#### MAJOR",
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        f"{header}\n"
        "|---|-------|-----------------|\n"
        '| C9 | impossible df | text: "n=41" p. 4 |\n\n'
        "#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


def test_da_balanced_link_destination_header_fails_phase():
    header = (
        r"| [\#](<https://x.test/a(b)>) | Issue | "
        r"[Evidence Anchor](<https://x.test/a(b)>) |"
    )
    text = da_text().replace(
        "#### MAJOR",
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        f"{header}\n"
        "|---|-------|-----------------|\n"
        '| C9 | impossible df | text: "n=41" p. 4 |\n\n'
        "#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


def test_da_typed_anchor_payload_alone_fails_phase():
    header = (
        r"| [\#](<https://x.test/a(b)>) | Issue | "
        r"[Evidence Anchor](<https://x.test/a(b)>) |"
    )
    text = da_text().replace(
        "#### MAJOR",
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        f"{header}\n"
        "|---|-------|-----------------|\n"
        '| 1 | impossible df | `text: "n=41" p. 4` |\n\n'
        "#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


def test_da_escaped_pipe_cell_evasion_fails_phase():
    block = (
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        r"| [\#<!--\|-->](https://x.test) | Issue | "
        r"[Evidence<!--\|--> Anchor](https://x.test) |" "\n"
        "|---|---|---|\n"
        r"| [C<!--\|-->9](https://x.test) | impossible df | "
        r'[text<!--\|-->: "n=41" p. 4](https://x.test) |' "\n\n"
    )
    text = da_text().replace("#### MAJOR", block + "#### MAJOR", 1)
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="HTML comments are forbidden"):
        phase.check_da_anchors(report)


@pytest.mark.parametrize(
    "invisible", ("\u0600", "\u200b", "\u034f", "\ufe0e", "\u3164", "\ufff0")
)
def test_da_invisible_issue_payload_fails_phase(invisible):
    block = (
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        f"| #{invisible} | Issue | Evidence{invisible} Anchor |\n"
        "|---|---|---|\n"
        f'| C{invisible}9 | impossible df | text{invisible}: "n=41" p. 4 |\n\n'
    )
    text = da_text().replace("#### MAJOR", block + "#### MAJOR", 1)
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


def test_da_fullwidth_issue_payload_fails_phase():
    block = (
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        "| ＃ | Issue | Ｅｖｉｄｅｎｃｅ Ａｎｃｈｏｒ |\n"
        "|---|---|---|\n"
        '| Ｃ９ | impossible df | ｔｅｘｔ： "n=41" p. 4 |\n\n'
    )
    text = da_text().replace("#### MAJOR", block + "#### MAJOR", 1)
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="unexpected issue-table"):
        phase.check_da_anchors(report)


def test_da_raw_html_issue_table_fails_phase():
    block = (
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        "<table><tr><th>ID</th><th>Evidence</th></tr>"
        "<tr><td>C9</td><td>text: n=41</td></tr></table>\n\n"
    )
    text = da_text().replace("#### MAJOR", block + "#### MAJOR", 1)
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="raw HTML issue-table"):
        phase.check_da_anchors(report)


def test_da_nested_html_issue_table_in_canonical_row_fails_phase():
    nested = (
        "real issue <table><tr><th>#</th><th>Evidence Anchor</th></tr>"
        '<tr><td>C9</td><td>text: "impossible df" p. 4</td></tr></table>'
    )
    text = da_text().replace("Issue | text:", nested + " | text:", 1)
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="raw HTML issue-table"):
        phase.check_da_anchors(report)


def test_da_bare_html_row_fails_phase():
    block = (
        "#### ADDITIONAL CRITICAL FINDINGS\n"
        "<tr><td>C9</td><td>text: n=41</td></tr>\n\n"
    )
    text = da_text().replace("#### MAJOR", block + "#### MAJOR", 1)
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="raw HTML issue-table"):
        phase.check_da_anchors(report)


@pytest.mark.parametrize(
    "row,fragment",
    [
        ("| M1 | Issue |  |", "ANCHOR-MISSING"),
        ("| M1 | Issue | see page 3 |", "ANCHOR-INVALID"),
        ('|  | Issue | text: "quote" |', "empty MAJOR # cell"),
    ],
)
def test_da_major_row_gates_fail_phase_checker(row, fragment):
    report = panel.parse_report("da.md", da_text(major_rows=(row,)), FULL)
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match=fragment,
    ):
        phase.check_da_anchors(report)


def test_da_valid_major_row_passes_phase_checker():
    report = panel.parse_report(
        "da.md",
        da_text(major_rows=('| M1 | Issue | text: "short quote" |',)),
        FULL,
    )
    phase.check_da_anchors(report)


@pytest.mark.parametrize(
    "old,new",
    [
        ("|---|-------|-----------------|", ""),
        ("|---|-------|-----------------|", "|--|-------|-----------------|"),
    ],
)
def test_da_separator_drift_fails_phase_checker(old, new):
    report = panel.parse_report(
        "da.md", da_text().replace(old, new, 1), FULL
    )
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="separator",
    ):
        phase.check_da_anchors(report)


def test_da_row_without_outer_pipes_fails_phase_checker():
    report = panel.parse_report(
        "da.md",
        da_text().replace(
            '| C1 | Issue | text: "quote" p. 1 |',
            'C1 | Issue | text: "quote" p. 1',
            1,
        ),
        FULL,
    )
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="outer-pipe-delimited",
    ):
        phase.check_da_anchors(report)


def test_da_pre_table_prose_passes_phase_checker():
    report = panel.parse_report(
        "da.md",
        da_text(
            major_rows=('| M1 | Issue | text: "short quote" |',)
        ).replace(
            "#### CRITICAL",
            "Ordinary adversarial commentary precedes the terminal tables.\n\n"
            "#### CRITICAL",
            1,
        ),
        FULL,
    )
    phase.check_da_anchors(report)


def test_da_bare_comment_closer_passes_phase_checker():
    text = da_text(ids=("C1",)).replace(
        "#### CRITICAL",
        "The reported N moves 41 --> 38 without explanation.\n\n"
        "#### CRITICAL",
        1,
    ).replace(
        'text: "quote" p. 1',
        'text: "N moves 41 --> 38" p. 1',
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    phase.check_da_anchors(report)


def test_da_post_critical_table_prose_fails_phase_checker():
    text = da_text(ids=()).replace(
        "\n\n#### MAJOR",
        "\n\n*None. Ordinary adversarial commentary.*\n\n#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="issue tables are terminal",
    ):
        phase.check_da_anchors(report)


_DA_TERMINAL_LATE_SURFACES = (
    '| C2 | Late issue | text: "late quoted evidence" p. 2 |',
    "| X9 | Bogus issue |  |",
    (
        "| # | Issue | Evidence Anchor |\n"
        "|---|-------|-----------------|\n"
        "| C9 | Shadow issue |  |"
    ),
    'C2 | Late issue | text: "late quoted evidence" p. 2',
    '— | Late issue | text: "late quoted evidence"',
    "# | Issue | Evidence Anchor",
    "C2\nLate issue without pipes\nfigure: Figure 2",
    "- C2\n- Late critical issue\n- figure: Figure 2",
    "> Ordinary post-table commentary",
    "##### Additional commentary",
    "### Closing note\nOrdinary late prose",
)


@pytest.mark.parametrize(
    "late_surface",
    _DA_TERMINAL_LATE_SURFACES,
)
def test_da_post_boundary_table_surfaces_fail_phase_checker(
    late_surface,
):
    text = da_text(ids=("C1",)).replace(
        "\n\n#### MAJOR",
        f"\n\n{late_surface}\n\n#### MAJOR",
        1,
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="issue tables are terminal",
    ):
        phase.check_da_anchors(report)


@pytest.mark.parametrize("late_surface", _DA_TERMINAL_LATE_SURFACES)
def test_da_post_major_table_surfaces_fail_phase_checker(
    late_surface,
):
    report = panel.parse_report(
        "da.md", da_text(ids=("C1",)) + f"\n\n{late_surface}", FULL
    )
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="issue tables are terminal",
    ):
        phase.check_da_anchors(report)


def test_da_fenced_payload_after_major_fails_phase_checker():
    text = da_text(ids=("C1",)) + (
        "\n\n```markdown\n"
        '| C2 | Hidden critical issue | text: "hidden evidence" p. 2 |\n'
        "```"
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="issue tables are terminal",
    ):
        phase.check_da_anchors(report)


def test_da_html_comment_inside_fence_fails_phase_checker():
    text = da_text(ids=()) + (
        "\n\n```\n<!-- hidden adjudication payload -->\n```"
    )
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="HTML comments are forbidden",
    ):
        phase.check_da_anchors(report)


def test_da_html_commented_tables_fail_phase_checker():
    text = da_text(ids=()).replace(
        "#### CRITICAL", "<!--\n#### CRITICAL", 1
    )
    text += "\n-->"
    report = panel.parse_report("da.md", text, FULL)
    with pytest.raises(
        (panel.ReportError, phase.panel.ReportError, phase.ConformanceError),
        match="HTML comments are forbidden",
    ):
        phase.check_da_anchors(report)


@pytest.mark.parametrize(
    "old,new,fragment",
    [
        ("#### CRITICAL", "#### Critical", "DA-CRITICAL-PARSE"),
        ("#### MAJOR", "#### Major", "DA-MAJOR-PARSE"),
        ("#### MAJOR", "#### MAJOR\n\n#### MAJOR", "DA-MAJOR-PARSE"),
    ],
)
def test_da_required_sections_fail_closed(old, new, fragment):
    report = panel.parse_report(
        "da.md", da_text().replace(old, new, 1), FULL
    )
    with pytest.raises(
        (phase.ConformanceError, phase.panel.ReportError), match=re.escape(fragment)
    ):
        phase.check_da_anchors(report)


def write_cli_files(tmp_path: Path, role: str) -> list[str]:
    phase1 = tmp_path / "p1.md"
    phase2 = tmp_path / "p2.md"
    manuscript = tmp_path / "m.md"
    metadata = tmp_path / "meta.json"
    phase1.write_text(phase1_text(role), encoding="utf-8")
    phase2.write_text(phase2_text(role), encoding="utf-8")
    manuscript.write_text("short synthetic manuscript", encoding="utf-8")
    metadata.write_text(json.dumps({
        "title": "Synthetic", "field": "testing", "word_count": 3
    }), encoding="utf-8")
    return [
        "--contract", str(FULL_PATH),
        "--phase1", str(phase1),
        "--phase2", str(phase2),
        "--manuscript", str(manuscript),
        "--metadata", str(metadata),
    ]


def test_full_cli_pass(tmp_path):
    assert phase.main(
        write_cli_files(tmp_path, "methodology") + ["--role", "methodology"]
    ) == 0


def phase1_only_args(tmp_path: Path, role: str) -> list[str]:
    args = write_cli_files(tmp_path, role)
    del args[args.index("--phase2"):args.index("--phase2") + 2]
    return args + ["--phase1-only", "--role", role]


def test_phase1_only_cli_passes_before_phase2_exists(tmp_path, capsys):
    assert phase.main(phase1_only_args(tmp_path, "methodology")) == \
        phase.EXIT_PASS
    assert "PHASE1-CONFORMANCE: PASS" in capsys.readouterr().out


def test_phase1_only_cli_rejects_a_malformed_plan(tmp_path, capsys):
    args = phase1_only_args(tmp_path, "methodology")
    phase1_path = Path(args[args.index("--phase1") + 1])
    phase1_path.write_text(
        phase1_text("methodology").replace(
            "what_triggers_fatal: fatal evidence pattern for D3", "", 1
        ),
        encoding="utf-8",
    )
    assert phase.main(args) == phase.EXIT_CONFORMANCE
    assert "[PHASE1-GRAMMAR:" in capsys.readouterr().out


def test_phase1_only_cli_still_checks_manuscript_blindness(tmp_path, capsys):
    args = phase1_only_args(tmp_path, "methodology")
    phase1_path = Path(args[args.index("--phase1") + 1])
    manuscript = Path(args[args.index("--manuscript") + 1])
    leak = " ".join(f"leaked{index}" for index in range(14))
    manuscript.write_text(leak, encoding="utf-8")
    phase1_path.write_text(
        phase1_text("methodology") + "\n" + leak + "\n", encoding="utf-8"
    )
    assert phase.main(args) == phase.EXIT_CONFORMANCE
    assert "LEAK" in capsys.readouterr().out


def test_phase1_only_and_phase2_are_mutually_exclusive(tmp_path):
    args = write_cli_files(tmp_path, "methodology")
    with pytest.raises(SystemExit):
        phase.main(args + ["--role", "methodology", "--phase1-only"])


def test_one_of_phase1_only_or_phase2_is_required(tmp_path):
    args = write_cli_files(tmp_path, "methodology")
    del args[args.index("--phase2"):args.index("--phase2") + 2]
    with pytest.raises(SystemExit):
        phase.main(args + ["--role", "methodology"])


def test_multi_dissent_emits_its_machine_token_on_the_violation_line(
    tmp_path, capsys
):
    args = write_cli_files(tmp_path, "methodology")
    Path(args[args.index("--phase2") + 1]).write_text(
        phase2_with_dissent_section([
            "dimension_id: D1",
            "rationale: the plan understated the risk here",
            "dimension_id: D3",
            "rationale: the plan understated a second risk here",
        ]),
        encoding="utf-8",
    )
    assert phase.main(args + ["--role", "methodology"]) == \
        phase.EXIT_CONFORMANCE
    violations = [
        line for line in capsys.readouterr().out.splitlines()
        if line.lstrip().startswith("[PROTOCOL-VIOLATION:")
    ]
    assert len(violations) == 1, violations
    assert "multi_dissent=true" in violations[0]


def test_phase1_requires_the_paraphrase_section():
    text = re.sub(r"## Contract Paraphrase.*?(?=## Scoring Plan)", "",
                  phase1_text("methodology"), flags=re.S)
    with pytest.raises(phase.ConformanceError,
                       match="Contract Paraphrase"):
        phase.parse_phase1("p1.md", text, FULL, "methodology")


def test_phase1_requires_the_terminal_acknowledgement():
    text = phase1_text("methodology").replace(
        "[CONTRACT-ACKNOWLEDGED]", "").rstrip() + "\n"
    with pytest.raises(phase.ConformanceError,
                       match="CONTRACT-ACKNOWLEDGED"):
        phase.parse_phase1("p1.md", text, FULL, "methodology")


def test_phase1_requires_the_paraphrase_paragraph_floor():
    text = re.sub(
        r"## Contract Paraphrase.*?(?=## Scoring Plan)",
        "## Contract Paraphrase\n\nAll dimensions understood.\n\n",
        phase1_text("methodology"), flags=re.S)
    with pytest.raises(phase.ConformanceError, match="fewer than"):
        phase.parse_phase1("p1.md", text, FULL, "methodology")


def test_phase1_requires_the_exact_h2_sequence():
    good = phase1_text("methodology")
    reordered = good.replace("## Contract Paraphrase", "## ZZZ", 1)
    reordered = reordered.replace("## Scoring Plan",
                                  "## Contract Paraphrase", 1)
    reordered = reordered.replace("## ZZZ", "## Scoring Plan", 1)
    with pytest.raises(phase.ConformanceError, match="H2 sections"):
        phase.parse_phase1("p1.md", reordered, FULL, "methodology")
    extra = good.replace("## Scoring Plan",
                         "## Reviewer Notes\n\nan extra section\n\n"
                         "## Scoring Plan", 1)
    with pytest.raises(phase.ConformanceError, match="H2 sections"):
        phase.parse_phase1("p1.md", extra, FULL, "methodology")


def test_phase1_heading_only_paraphrase_fails_the_paragraph_floor():
    headings = "\n\n".join(
        f"### {dim['id']}" for dim in FULL["acceptance_dimensions"])
    text = re.sub(
        r"## Contract Paraphrase.*?(?=## Scoring Plan)",
        f"## Contract Paraphrase\n\n{headings}\n\n",
        phase1_text("methodology"), flags=re.S)
    with pytest.raises(phase.ConformanceError, match="fewer than"):
        phase.parse_phase1("p1.md", text, FULL, "methodology")


def test_phase1_headings_do_not_join_two_prose_paragraphs():
    dims = FULL["acceptance_dimensions"]
    body = "\n\n".join(
        f"### {dim['id']}\n{dim['id']} concerns {dim['name']} as the "
        "contract defines it." for dim in dims)
    text = re.sub(
        r"## Contract Paraphrase.*?(?=## Scoring Plan)",
        f"## Contract Paraphrase\n\n{body}\n\n",
        phase1_text("methodology"), flags=re.S)
    parsed = phase.parse_phase1("p1.md", text, FULL, "methodology")
    assert parsed is not None


def test_phase1_zero_content_blocks_do_not_satisfy_the_floor():
    for filler in ("---", "- - -", "***", "<!-- noted -->"):
        blocks = "\n\n".join([filler] * len(FULL["acceptance_dimensions"]))
        text = re.sub(
            r"## Contract Paraphrase.*?(?=## Scoring Plan)",
            f"## Contract Paraphrase\n\n{blocks}\n\n",
            phase1_text("methodology"), flags=re.S)
        with pytest.raises(phase.ConformanceError, match="fewer than"):
            phase.parse_phase1("p1.md", text, FULL, "methodology")


def test_phase1_a_bulleted_paraphrase_still_counts_as_content():
    dims = FULL["acceptance_dimensions"]
    bullets = "\n\n".join(
        f"- {dim['id']} concerns {dim['name']} as the contract defines "
        "it." for dim in dims)
    text = re.sub(
        r"## Contract Paraphrase.*?(?=## Scoring Plan)",
        f"## Contract Paraphrase\n\n{bullets}\n\n",
        phase1_text("methodology"), flags=re.S)
    parsed = phase.parse_phase1("p1.md", text, FULL, "methodology")
    assert parsed is not None


def test_phase1_multiline_html_comments_do_not_satisfy_the_floor():
    block = "<!--\nhidden not-a-paraphrase\n-->"
    blocks = "\n\n".join([block] * len(FULL["acceptance_dimensions"]))
    text = re.sub(
        r"## Contract Paraphrase.*?(?=## Scoring Plan)",
        f"## Contract Paraphrase\n\n{blocks}\n\n",
        phase1_text("methodology"), flags=re.S)
    with pytest.raises(phase.ConformanceError, match="fewer than"):
        phase.parse_phase1("p1.md", text, FULL, "methodology")


def test_phase1_prose_mentioning_a_comment_opener_still_counts():
    dims = FULL["acceptance_dimensions"]
    body = "\n\n".join(
        f"{dim['id']} concerns {dim['name']}; authors sometimes hide "
        "text with <!-- markers --> in drafts." for dim in dims)
    text = re.sub(
        r"## Contract Paraphrase.*?(?=## Scoring Plan)",
        f"## Contract Paraphrase\n\n{body}\n\n",
        phase1_text("methodology"), flags=re.S)
    parsed = phase.parse_phase1("p1.md", text, FULL, "methodology")
    assert parsed is not None


def test_phase1_lone_list_markers_do_not_satisfy_the_floor():
    for marker in ("-", "*", "+"):
        blocks = "\n\n".join([marker] * len(FULL["acceptance_dimensions"]))
        text = re.sub(
            r"## Contract Paraphrase.*?(?=## Scoring Plan)",
            f"## Contract Paraphrase\n\n{blocks}\n\n",
            phase1_text("methodology"), flags=re.S)
        with pytest.raises(phase.ConformanceError, match="fewer than"):
            phase.parse_phase1("p1.md", text, FULL, "methodology")




W1_BACKREF_BODY = (
    "### W1: reported mean is unreachable\n"
    "**Severity**: Critical\n"
    "**Evidence Anchor**: table: Table 2, M=3.847 with N=87\n"
    "**Confidence**: 5 — quantitative methods reviewer\n"
    "**Arithmetic Receipt**: AR1\n"
)


def grim_receipt(**overrides) -> list[str]:
    fields = {
        "procedure_id": "grim",
        "evidence_anchor": "table: Table 2, M=3.847 with N=87",
        "reported_inputs": "single 1-5 integer item, N=87, M=3.847, "
                           "three-decimal precision",
        "assumptions": "unweighted single-item mean as stated in §3.2",
        "derivation": "integer sums 334 and 335 bracket 87 * 3.847",
        "derived_value_or_range": "334/87 = 3.8390...; 335/87 = 3.8505...",
        "comparison_rule": "an achievable sum must round to 3.847 at three "
                           "decimals",
        "rounding_interval": "[3.8465, 3.8475)",
        "nearest_achievable": "334/87 = 3.8390...; 335/87 = 3.8505...",
        "status": "mismatch",
        "finding_ref": "W1",
    }
    fields.update(overrides)
    return [f"{key}: {value}" for key, value in fields.items()
            if value is not None]


def p_receipt(**overrides) -> list[str]:
    fields = {
        "procedure_id": "p_from_test_statistic",
        "evidence_anchor": 'text: §4.1 "t(140) = 1.31, p = .008"',
        "reported_inputs": "independent t, t=1.31, df=140, p=.008, no tail "
                           "stated",
        "assumptions": "central t distribution; no paper-licensed tail",
        "tail_convention": "unstated",
        "derivation": "p from t=1.31 at df=140 under both tail readings",
        "derived_value_or_range": "two-tailed p ≈ .192; one-tailed p ≈ .096",
        "comparison_rule": "reported .008 must match either tail value at "
                           "reported precision",
        "status": "mismatch",
        "finding_ref": "W1",
    }
    fields.update(overrides)
    return [f"{key}: {value}" for key, value in fields.items()
            if value is not None]


def n_from_df_receipt(**overrides) -> list[str]:
    fields = {
        "procedure_id": "n_from_df",
        "evidence_anchor": 'text: §4.2 "t(156)" against the stated maximum '
                           'analytic sample',
        "reported_inputs": "independent-groups t with df=156; stated maximum "
                           "analytic N=142",
        "assumptions": "equal-variance independent t as the paper names",
        "df_identity": "df = N1 + N2 - 2",
        "derivation": "df=156 requires total N=158 under the named identity",
        "derived_value_or_range": "required N = 158",
        "comparison_rule": "required N must not exceed the stated analytic "
                           "ceiling of 142",
        "status": "mismatch",
        "finding_ref": "W1",
    }
    fields.update(overrides)
    return [f"{key}: {value}" for key, value in fields.items()
            if value is not None]


def receipt_section(*receipts: list[str]) -> list[str]:
    lines: list[str] = []
    for index, fields in enumerate(receipts, start=1):
        lines += [f"### AR{index}", *fields, ""]
    return lines


def methodology_report(receipts=None, body=W1_BACKREF_BODY):
    text = phase2_text("methodology", body=body, receipts=receipts)
    return panel.parse_report("p2.md", text, FULL)


def check_receipts(receipts=None, body=W1_BACKREF_BODY):
    phase.check_methodology_receipts(methodology_report(receipts, body))


def test_receipt_attestation_card_passes():
    check_receipts(receipts=None, body="prose review body without findings")


def test_valid_grim_mismatch_receipt_passes():
    check_receipts(receipt_section(grim_receipt()))


def test_valid_p_unstated_both_tails_receipt_passes():
    check_receipts(receipt_section(p_receipt()))


def test_valid_n_from_df_receipt_passes():
    check_receipts(receipt_section(n_from_df_receipt()))


def test_valid_consistent_receipt_needs_no_finding():
    check_receipts(
        receipt_section(
            grim_receipt(status="consistent", finding_ref=None)
        ),
        body="prose only",
    )


def test_valid_not_computable_receipt_passes():
    check_receipts(
        receipt_section(p_receipt(
            status="not_computable",
            not_computable_reason="tail_ambiguous",
            finding_ref=None,
            derived_value_or_range="not derived; tail choice flips the "
                                   "verdict",
        )),
        body="prose only",
    )


def test_receipt_lines_tolerate_bold_and_list_decoration():
    decorated = [
        line if ":" not in line else "- **" + line.replace(": ", "**: ", 1)
        for line in grim_receipt()
    ]
    check_receipts(receipt_section(decorated))


def test_missing_receipt_section_fails():
    text = phase2_text("methodology", body=W1_BACKREF_BODY)
    text = text[: text.index("\n## Arithmetic Receipts")]
    report = panel.parse_report("p2.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match=r"RECEIPT-MISSING"):
        phase.check_methodology_receipts(report)


def test_duplicate_receipt_section_fails():
    text = phase2_text("methodology", body="prose") + \
        "\n\n## Arithmetic Receipts\n\nno_recomputable_statistics: twice\n"
    report = panel.parse_report("p2.md", text, FULL)
    with pytest.raises(phase.ConformanceError, match="duplicate"):
        phase.check_methodology_receipts(report)


def test_receipt_section_before_review_body_fails():
    text = phase2_text("methodology", body="prose", receipts=())
    text = text[: text.index("\n## Arithmetic Receipts")]
    text = text.replace(
        "## Review Body",
        "## Arithmetic Receipts\n\nno_recomputable_statistics: early\n\n"
        "## Review Body",
        1,
    )
    report = panel.parse_report("p2.md", text, FULL)
    with pytest.raises(
        phase.ConformanceError, match="must be the final section"
    ):
        phase.check_methodology_receipts(report)


def test_empty_receipt_section_without_attestation_fails():
    with pytest.raises(phase.ConformanceError, match="exactly one"):
        check_receipts(receipts=(), body="prose")


def test_attestation_alongside_receipts_fails():
    lines = receipt_section(grim_receipt())
    lines.append("no_recomputable_statistics: but also receipts")
    with pytest.raises(phase.ConformanceError, match="forbidden when"):
        check_receipts(lines)


def test_non_dense_receipt_ids_fail():
    lines = ["### AR2", *grim_receipt(), ""]
    with pytest.raises(phase.ConformanceError, match="dense"):
        check_receipts(lines)


def test_invalid_receipt_heading_fails():
    lines = ["### AR0", *grim_receipt(), ""]
    with pytest.raises(phase.ConformanceError, match="invalid receipt"):
        check_receipts(lines)


def test_duplicate_receipt_heading_fails():
    lines = [
        "### AR1", *grim_receipt(), "",
        "### AR1", *grim_receipt(), "",
    ]
    with pytest.raises(phase.ConformanceError, match="duplicate receipt"):
        check_receipts(lines)


def test_unknown_procedure_id_fails():
    with pytest.raises(
        phase.ConformanceError, match="not a bounded procedure"
    ):
        check_receipts(
            receipt_section(grim_receipt(procedure_id="effect_size_check"))
        )


@pytest.mark.parametrize("key", [
    "procedure_id", "evidence_anchor", "reported_inputs", "assumptions",
    "derivation", "derived_value_or_range", "comparison_rule", "status",
])
def test_each_missing_canonical_receipt_field_fails(key):
    with pytest.raises(phase.ConformanceError, match="RECEIPT-GRAMMAR"):
        check_receipts(receipt_section(grim_receipt(**{key: None})))


def test_duplicated_receipt_field_fails():
    lines = receipt_section(grim_receipt())
    lines.insert(2, "status: consistent")
    with pytest.raises(phase.ConformanceError, match="found 2"):
        check_receipts(lines)


def test_unknown_status_fails():
    with pytest.raises(phase.ConformanceError, match="closed status enum"):
        check_receipts(
            receipt_section(grim_receipt(status="plausible"))
        )


def test_not_computable_without_reason_fails():
    with pytest.raises(phase.ConformanceError, match="not_computable_reason"):
        check_receipts(
            receipt_section(grim_receipt(
                status="not_computable", finding_ref=None
            )),
            body="prose",
        )


def test_reason_on_verdict_status_fails():
    with pytest.raises(phase.ConformanceError, match="forbidden unless"):
        check_receipts(
            receipt_section(grim_receipt(
                not_computable_reason="rounding_rule_ambiguous"
            ))
        )


def test_unknown_not_computable_reason_fails():
    with pytest.raises(phase.ConformanceError, match="closed v1 enum"):
        check_receipts(
            receipt_section(grim_receipt(
                status="not_computable",
                not_computable_reason="model_was_unsure",
                finding_ref=None,
            )),
            body="prose",
        )


def test_p_receipt_without_tail_convention_fails():
    with pytest.raises(phase.ConformanceError, match="tail_convention"):
        check_receipts(receipt_section(p_receipt(tail_convention=None)))


def test_tail_convention_on_grim_is_forbidden():
    with pytest.raises(phase.ConformanceError, match="forbidden for"):
        check_receipts(
            receipt_section(grim_receipt(tail_convention="two-tailed"))
        )


def test_unknown_tail_convention_fails():
    with pytest.raises(phase.ConformanceError, match="closed enum"):
        check_receipts(
            receipt_section(p_receipt(tail_convention="lower-tail"))
        )


@pytest.mark.parametrize("derived", [
    "two-tailed p ≈ .192 only",
    "one-tailed p ≈ .096 only",
    "p ≈ .192 under the default reading",
])
def test_unstated_tail_verdict_must_show_both_tails(derived):
    with pytest.raises(phase.ConformanceError, match="RECEIPT-TAILS"):
        check_receipts(
            receipt_section(p_receipt(derived_value_or_range=derived))
        )


def test_stated_tail_needs_no_both_tail_display():
    check_receipts(
        receipt_section(p_receipt(
            tail_convention="two-tailed",
            reported_inputs="paired t, t=1.31, df=140, p=.008, two-tailed "
                            "stated in §4.1",
            derived_value_or_range="two-tailed p ≈ .192",
        ))
    )


@pytest.mark.parametrize("key", ["rounding_interval", "nearest_achievable"])
def test_grim_verdict_without_reachability_fields_fails(key):
    with pytest.raises(phase.ConformanceError, match=key):
        check_receipts(receipt_section(grim_receipt(**{key: None})))


def test_grim_not_computable_may_omit_reachability_fields():
    check_receipts(
        receipt_section(grim_receipt(
            status="not_computable",
            not_computable_reason="scale_granularity_unknown",
            rounding_interval=None,
            nearest_achievable=None,
            finding_ref=None,
        )),
        body="prose",
    )


def test_rounding_interval_on_p_procedure_is_forbidden():
    with pytest.raises(phase.ConformanceError, match="forbidden for"):
        check_receipts(
            receipt_section(p_receipt(rounding_interval="[.0075, .0085)"))
        )


def test_n_from_df_verdict_without_identity_fails():
    with pytest.raises(phase.ConformanceError, match="df_identity"):
        check_receipts(receipt_section(n_from_df_receipt(df_identity=None)))


def test_df_identity_on_grim_is_forbidden():
    with pytest.raises(phase.ConformanceError, match="forbidden for"):
        check_receipts(
            receipt_section(grim_receipt(df_identity="df = N - 1"))
        )


def test_invalid_receipt_anchor_fails():
    with pytest.raises(phase.ConformanceError):
        check_receipts(
            receipt_section(grim_receipt(evidence_anchor="somewhere in §4"))
        )


def test_mismatch_without_finding_ref_fails():
    with pytest.raises(phase.ConformanceError, match="finding_ref"):
        check_receipts(receipt_section(grim_receipt(finding_ref=None)))


def test_finding_ref_on_consistent_receipt_fails():
    with pytest.raises(phase.ConformanceError, match="RECEIPT-LINKAGE"):
        check_receipts(
            receipt_section(grim_receipt(status="consistent"))
        )


def test_malformed_finding_ref_fails():
    with pytest.raises(phase.ConformanceError, match="must name one W<n>"):
        check_receipts(receipt_section(grim_receipt(finding_ref="C1")))


def test_finding_ref_to_absent_weakness_fails():
    with pytest.raises(phase.ConformanceError, match="no matching"):
        check_receipts(receipt_section(grim_receipt(finding_ref="W9")))


def test_two_receipts_sharing_a_finding_ref_fail():
    with pytest.raises(phase.ConformanceError, match="share a finding_ref"):
        check_receipts(
            receipt_section(grim_receipt(), n_from_df_receipt())
        )


def test_mismatch_weakness_without_backref_fails():
    body = W1_BACKREF_BODY.replace("**Arithmetic Receipt**: AR1\n", "")
    with pytest.raises(phase.ConformanceError, match="back-reference"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_backref_naming_wrong_receipt_fails():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1", "**Arithmetic Receipt**: AR2"
    )
    with pytest.raises(phase.ConformanceError, match="RECEIPT-LINKAGE"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_stale_backref_without_mismatch_receipt_fails():
    with pytest.raises(
        phase.ConformanceError, match="does not correspond"
    ):
        check_receipts(
            receipt_section(
                grim_receipt(status="consistent", finding_ref=None)
            ),
            body=W1_BACKREF_BODY,
        )


def test_fenced_receipt_content_is_read_not_dropped():
    lines = ["```", *receipt_section(grim_receipt()), "```"]
    check_receipts(lines)


def test_fenced_receipts_beside_unfenced_attestation_abort():
    lines = [
        "no_recomputable_statistics: nothing recomputable here",
        "",
        "```",
        *receipt_section(grim_receipt()),
        "```",
    ]
    with pytest.raises(phase.ConformanceError, match="forbidden when"):
        check_receipts(lines)


def test_fenced_malformed_receipt_still_fails_its_field_counts():
    lines = ["```", *receipt_section(grim_receipt(status=None)), "```"]
    with pytest.raises(phase.ConformanceError, match="exactly one"):
        check_receipts(lines)


def test_fenced_h2_inside_receipt_section_does_not_delimit():
    lines = receipt_section(grim_receipt()) + [
        "```",
        "## Not A Real Section",
        "```",
    ]
    check_receipts(lines)


def test_receipt_section_must_be_the_final_h2():
    text = phase2_text(
        "methodology",
        body=W1_BACKREF_BODY,
        receipts=receipt_section(grim_receipt()),
    ) + "\n\n## Trailing Notes\n\nnothing\n"
    report = panel.parse_report("p2.md", text, FULL)
    with pytest.raises(
        phase.ConformanceError, match="must be the final section"
    ):
        phase.check_methodology_receipts(report)


@pytest.mark.parametrize("derived", [
    "two-tailed; one-tailed p ≈ .096",
    "two-tailed p ≈ .192; one-tailed",
    "two-tailed and one-tailed; both p ≈ .192",
])
def test_unstated_tail_label_without_value_in_segment_fails(derived):
    with pytest.raises(phase.ConformanceError, match="RECEIPT-TAILS"):
        check_receipts(
            receipt_section(p_receipt(derived_value_or_range=derived))
        )


@pytest.mark.parametrize("derived", [
    "two–tailed p ≈ .192; one–tailed p ≈ .096",
    "two‐tailed p = 0.192; one tailed p = 0.096",
    "TWO-TAILED p ≈ .192; One-Tailed p ≈ .096",
])
def test_unstated_tail_hyphen_and_case_variants_pass(derived):
    check_receipts(
        receipt_section(p_receipt(derived_value_or_range=derived))
    )


def test_attestation_pass_prints_declaration_only_advisory(capsys):
    check_receipts(receipts=None, body="prose review body without findings")
    out = capsys.readouterr().out
    assert "[RECEIPT-ATTESTATION: declaration-only" in out


def test_receipt_pass_prints_no_attestation_advisory(capsys):
    check_receipts(receipt_section(grim_receipt()))
    assert "[RECEIPT-ATTESTATION" not in capsys.readouterr().out


@pytest.mark.parametrize("decorated", [
    "**status:** mismatch",
    "| status: mismatch |",
    "1. status: mismatch",
    "> status: mismatch",
    "  status: mismatch",
    "`status`: mismatch",
    "sTaTus: mismatch",
    "ｓｔａｔｕｓ: mismatch",
])
def test_decorated_status_line_aborts_loudly(decorated):
    lines = receipt_section(grim_receipt(status=None))
    lines.insert(lines.index("finding_ref: W1"), decorated)
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)


def test_decorated_forbidden_field_cannot_pass_silently():
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"), "**tail_convention:** two-tailed"
    )
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)


def test_prose_naming_a_field_mid_sentence_stays_tolerated():
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"),
        "The reported status: a value the paper never reconciles.",
    )
    check_receipts(lines)


@pytest.mark.parametrize("backref", [
    "**Arithmetic Receipt**: AR1, AR2",
    "**Arithmetic Receipt**: AR1 which shows the mismatch",
    "**Arithmetic Receipt:** AR1",
    "**Arithmetic Receipt**: see AR1",
])
def test_non_exact_backref_value_aborts(backref):
    body = W1_BACKREF_BODY.replace("**Arithmetic Receipt**: AR1", backref)
    with pytest.raises(phase.ConformanceError, match="RECEIPT-LINKAGE"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_fenced_backref_declaration_aborts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "```\n**Arithmetic Receipt**: AR1\n```\n",
    )
    with pytest.raises(phase.ConformanceError, match="RECEIPT-LINKAGE"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_prose_mentioning_the_receipts_section_stays_tolerated():
    body = W1_BACKREF_BODY + (
        "\nSee the Arithmetic Receipts section: AR1 documents the "
        "reachability check.\n"
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


def grimmer_receipt(**overrides) -> list[str]:
    fields = {
        "procedure_id": "grimmer",
        "evidence_anchor": "table: Table 3, SD=0.10 with N=10, M=3.00",
        "reported_inputs": "single 1-5 integer item, N=10, M=3.00, SD=0.10, "
                           "sample SD, two-decimal precision",
        "assumptions": "sample SD as stated in §3.4; integer responses on "
                       "the published 1-5 scale",
        "derivation": "sum fixed at 30; all-3s give SD 0; any deviation "
                      "pair gives squared-deviation sum >= 2, so minimum "
                      "nonzero sample SD is sqrt(2/9)",
        "derived_value_or_range": "attainable sample SDs: 0 or >= 0.4714...",
        "comparison_rule": "an attainable SD must round to 0.10 at two "
                           "decimals",
        "rounding_interval": "[0.095, 0.105)",
        "nearest_achievable": "0 and sqrt(2/9) = 0.4714... straddle the "
                              "reported 0.10",
        "status": "mismatch",
        "finding_ref": "W1",
    }
    fields.update(overrides)
    return [f"{key}: {value}" for key, value in fields.items()
            if value is not None]


def test_valid_grimmer_mismatch_receipt_passes():
    check_receipts(receipt_section(grimmer_receipt()))


@pytest.mark.parametrize("key", [
    "rounding_interval", "nearest_achievable", "derivation",
])
def test_grimmer_verdict_missing_field_fails(key):
    with pytest.raises(phase.ConformanceError, match=key):
        check_receipts(receipt_section(grimmer_receipt(**{key: None})))




def test_comment_hidden_receipt_block_aborts():
    lines = ["<!--", *receipt_section(grim_receipt()), "-->"]
    with pytest.raises(phase.ConformanceError, match="HTML comment"):
        check_receipts(lines)


def test_comment_hidden_attestation_aborts():
    lines = ["<!--", "no_recomputable_statistics: nothing", "-->"]
    with pytest.raises(phase.ConformanceError, match="HTML comment"):
        check_receipts(lines, body="prose")


def test_unclosed_comment_cannot_swallow_the_receipts():
    lines = ["<!--", *receipt_section(grim_receipt())]
    with pytest.raises(phase.ConformanceError, match="HTML comment"):
        check_receipts(lines)


def test_visible_receipts_with_hidden_duplicate_field_abort():
    lines = receipt_section(grim_receipt()) + [
        "<!--", "status: consistent", "-->",
    ]
    with pytest.raises(phase.ConformanceError, match="HTML comment"):
        check_receipts(lines)


def test_comment_markup_in_receipt_section_aborts():
    lines = receipt_section(grim_receipt()) + [
        "<!--", "internal note, no machine fields", "-->",
    ]
    with pytest.raises(phase.ConformanceError, match="HTML comment markup"):
        check_receipts(lines)


def test_inline_comment_opener_in_receipt_section_aborts():
    lines = [
        "visible explanation <!--",
        *receipt_section(grim_receipt()),
        "-->",
    ]
    with pytest.raises(phase.ConformanceError, match="HTML comment markup"):
        check_receipts(lines)


def test_fenced_comment_markup_in_receipts_is_literal_text():
    lines = receipt_section(grim_receipt()) + [
        "```", "<!-- rendered literally inside the fence -->", "```",
    ]
    check_receipts(lines)


def test_inline_comment_span_hidden_backref_aborts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "prose lead-in <!--\n**Arithmetic Receipt**: AR1\n-->\n",
    )
    with pytest.raises(phase.ConformanceError, match="paragraph-inline"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_inline_comment_span_dies_at_a_blank_line():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "prose mentioning <!-- an unclosed marker\n\n"
        "**Arithmetic Receipt**: AR1\n",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


@pytest.mark.parametrize("entity_line", [
    "tail_convention&#xFF1A; two-tailed",
    "status&#65306; mismatch",
])
def test_fullwidth_colon_entity_field_spelling_aborts(entity_line):
    lines = receipt_section(grim_receipt())
    lines.insert(lines.index("finding_ref: W1"), entity_line)
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)


def test_fullwidth_colon_entity_backref_aborts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1",
        "**Arithmetic Receipt**: AR1\n**Arithmetic Receipt**&#xFF1A; AR2",
    )
    with pytest.raises(phase.ConformanceError, match="RECEIPT-LINKAGE"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_pipe_inside_link_destination_is_not_a_cell(
):
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"),
        "Quoted source: [record](https://example.org/a|status:pending)",
    )
    check_receipts(lines)


def test_escaped_pipe_and_code_span_pipes_are_not_cells():
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"),
        "See the raw marker \\| and the cited `a|status:pending` token.",
    )
    check_receipts(lines)


def test_comment_hidden_backref_aborts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "<!--\n**Arithmetic Receipt**: AR1\n-->\n",
    )
    with pytest.raises(phase.ConformanceError, match="commented-out"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_indented_code_backref_is_not_credited():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "\n    **Arithmetic Receipt**: AR1\n",
    )
    with pytest.raises(phase.ConformanceError, match="indented-code"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_four_space_paragraph_continuation_backref_still_counts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "prose lead-in line\n    **Arithmetic Receipt**: AR1\n",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


@pytest.mark.parametrize("bad", [
    "procedure_id: cohen_d_check",
    "finding_ref: W9",
    "not_computable_reason: bogus_reason",
    "status: not_applicable",
])
def test_machine_line_in_section_preamble_aborts(bad):
    lines = [bad, "", *receipt_section(grim_receipt())]
    with pytest.raises(
        phase.ConformanceError, match="outside every ### AR<n>"
    ):
        check_receipts(lines)


def test_attestation_card_with_stray_machine_line_aborts():
    lines = [
        "no_recomputable_statistics: nothing recomputable",
        "status: consistent",
    ]
    with pytest.raises(
        phase.ConformanceError, match="outside every ### AR<n>"
    ):
        check_receipts(lines, body="prose")


def test_forbidden_field_in_a_later_table_cell_aborts():
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"),
        "| note | **tail_convention:** two-tailed |",
    )
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)


def test_entity_colon_field_spelling_aborts():
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"), "tail_convention&#58; two-tailed"
    )
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)


def test_cjk_prose_in_a_table_cell_stays_tolerated():
    lines = receipt_section(grim_receipt())
    lines.insert(lines.index("finding_ref: W1"), "| 註記 | 狀態說明:如上 |")
    check_receipts(lines)


@pytest.mark.parametrize("half_bold", ["**status: mismatch", "status**: mismatch"])
def test_half_bold_field_is_not_canonical(half_bold):
    lines = receipt_section(grim_receipt(status=None))
    lines.insert(lines.index("finding_ref: W1"), half_bold)
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)


def test_canonical_plus_malformed_backref_on_one_line_aborts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1",
        "**Arithmetic Receipt**: AR1 | **Arithmetic Receipt:** see AR2",
    )
    with pytest.raises(phase.ConformanceError, match="RECEIPT-LINKAGE"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_indented_trailing_h2_still_violates_terminal_rule():
    text = phase2_text(
        "methodology",
        body=W1_BACKREF_BODY,
        receipts=receipt_section(grim_receipt()),
    ) + "\n\n   ## Trailing Section\n\ntext\n"
    report = panel.parse_report("p2.md", text, FULL)
    with pytest.raises(
        phase.ConformanceError, match="must be the final section"
    ):
        phase.check_methodology_receipts(report)


def test_three_space_indented_fence_is_read_dedented():
    lines = ["   ```"] + [
        "   " + line for line in receipt_section(grim_receipt())
    ] + ["   ```"]
    check_receipts(lines)


def test_indented_fence_hiding_direction_still_aborts():
    lines = [
        "no_recomputable_statistics: nothing",
        "",
        "   ```",
        *("   " + line for line in receipt_section(grim_receipt())),
        "   ```",
    ]
    with pytest.raises(phase.ConformanceError, match="forbidden when"):
        check_receipts(lines)


def test_tail_value_before_label_in_segment_passes():
    check_receipts(receipt_section(p_receipt(
        derived_value_or_range="p = .192 (two-tailed); p = .096 (one-tailed)",
    )))


def test_embedded_word_tail_labels_do_not_satisfy_the_rule():
    with pytest.raises(phase.ConformanceError, match="RECEIPT-TAILS"):
        check_receipts(receipt_section(p_receipt(
            derived_value_or_range="notwo-tailed note 2; someone-tailed 1",
        )))


def test_fused_tail_label_with_value_still_counts():
    check_receipts(receipt_section(p_receipt(
        derived_value_or_range="twotailed p=.192; onetailed p=.096",
    )))


def test_field_name_leading_prose_abort_is_a_declared_boundary():
    lines = receipt_section(grim_receipt()) + [
        "Assumptions: none beyond what the paper licenses.",
    ]
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)




def test_code_span_backref_cannot_outrank_the_rendered_one():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1",
        "`| **Arithmetic Receipt**: AR1 |` **Arithmetic Receipt**: AR7",
    )
    with pytest.raises(phase.ConformanceError, match="exactly one"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_inert_code_span_beside_a_canonical_backref_is_harmless():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1",
        "`inert` **Arithmetic Receipt**: AR1",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


def test_backref_after_a_closing_comment_on_the_same_line_is_live():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "open <!-- note\nclosed --> **Arithmetic Receipt**: AR1\n",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


def test_spurious_backref_after_a_closing_comment_still_aborts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "**Arithmetic Receipt**: AR1\n"
        "open <!-- x\nclosed --> **Arithmetic Receipt**: AR2\n",
    )
    with pytest.raises(phase.ConformanceError, match="exactly one"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_backref_behind_an_opener_on_its_own_line_is_not_credited():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "prose <!-- | **Arithmetic Receipt**: AR1\n-->\n",
    )
    with pytest.raises(phase.ConformanceError, match="paragraph-inline"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_unequal_code_ticks_do_not_hide_a_later_cell_field():
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"),
        "| `note | **tail_convention:** two-tailed`` |",
    )
    with pytest.raises(
        phase.ConformanceError, match="decorated or non-canonical"
    ):
        check_receipts(lines)


def test_equal_code_ticks_with_pipes_stay_tolerated():
    lines = receipt_section(grim_receipt())
    lines.insert(
        lines.index("finding_ref: W1"),
        "raw `|status: pending` token cited here.",
    )
    check_receipts(lines)


def test_second_line_of_an_indented_code_block_is_still_code():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "\n    note\n    **Arithmetic Receipt**: AR1\n",
    )
    with pytest.raises(phase.ConformanceError, match="indented-code"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_literal_comment_marker_in_a_code_span_opens_nothing():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "prose `<!--` literal\n**Arithmetic Receipt**: AR1\n",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


def test_hidden_declaration_beside_a_visible_one_still_aborts():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "**Arithmetic Receipt**: AR1 <!-- | **Arithmetic Receipt**: AR2\n"
        "-->\n",
    )
    with pytest.raises(phase.ConformanceError, match="paragraph-inline"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_prose_span_cannot_shield_a_declaration_in_the_next_span():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "**Arithmetic Receipt**: AR1 <!-- reviewer note --> "
        "<!-- **Arithmetic Receipt**: AR2 -->\n",
    )
    with pytest.raises(phase.ConformanceError, match="paragraph-inline"):
        check_receipts(receipt_section(grim_receipt()), body=body)


def test_fragments_across_spans_cannot_synthesize_a_declaration():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "**Arithmetic Receipt**: AR1 <!-- Arithmetic --> "
        "<!-- Receipt: typo -->\n",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


def test_hidden_prose_beside_a_visible_declaration_is_harmless():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "**Arithmetic Receipt**: AR1 <!-- reviewer note\n-->\n",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


def test_any_atx_heading_ends_an_inline_comment_span():
    body = W1_BACKREF_BODY.replace(
        "**Arithmetic Receipt**: AR1\n",
        "prose <!-- open\n#### Detail\n**Arithmetic Receipt**: AR1\n",
    )
    check_receipts(receipt_section(grim_receipt()), body=body)


def test_grimmer_grim_inconsistent_mean_is_not_computable():
    check_receipts(
        receipt_section(grimmer_receipt(
            status="not_computable",
            not_computable_reason="mean_grim_inconsistent",
            rounding_interval=None,
            nearest_achievable=None,
            finding_ref=None,
        )),
        body="prose",
    )


@pytest.mark.parametrize("role", ["eic", "domain", "perspective", "da"])
def test_receipt_section_is_forbidden_on_other_seats(role):
    text = phase2_text(role) + \
        "\n\n## Arithmetic Receipts\n\nno_recomputable_statistics: rogue\n"
    report = panel.parse_report("p2.md", text, FULL)
    with pytest.raises(
        phase.ConformanceError, match="RECEIPT-SECTION-FORBIDDEN"
    ):
        phase.check_receipt_section_forbidden(report)


def test_full_cli_pass_with_real_receipts(tmp_path):
    args = write_cli_files(tmp_path, "methodology")
    phase2_path = Path(args[args.index("--phase2") + 1])
    phase2_path.write_text(
        phase2_text(
            "methodology",
            body=W1_BACKREF_BODY,
            receipts=receipt_section(grim_receipt()),
        ),
        encoding="utf-8",
    )
    assert phase.main(args + ["--role", "methodology"]) == phase.EXIT_PASS


def test_full_cli_rejects_missing_receipt_section(tmp_path, capsys):
    args = write_cli_files(tmp_path, "methodology")
    phase2_path = Path(args[args.index("--phase2") + 1])
    text = phase2_text("methodology", body="prose")
    phase2_path.write_text(
        text[: text.index("\n## Arithmetic Receipts")], encoding="utf-8"
    )
    assert phase.main(args + ["--role", "methodology"]) == \
        phase.EXIT_CONFORMANCE
    assert "[RECEIPT-MISSING:" in capsys.readouterr().out




from scripts import recompute_receipts as recompute  # noqa: E402


GRIM_EXTRACTION = (
    "## Recompute Extraction\n"
    "\n"
    "### RR1\n"
    "procedure_id: grim\n"
    "evidence_anchor: table: Table 2, M=3.847 with N=87\n"
    "reported_inputs: single 1-5 integer item, N=87, M=3.847\n"
    "assumptions: unweighted single-item mean as stated in §3.2\n"
    "n: 87\n"
    "reported_mean: 3.847\n"
    "scale_min: 1\n"
    "scale_max: 5\n"
    "rounding_rule: unstated\n"
)
ATTESTATION_EXTRACTION = (
    "## Recompute Extraction\n"
    "\n"
    "no_recomputable_statistics: the manuscript reports no statistic a "
    "bounded procedure covers\n"
)


def extraction_args(tmp_path: Path, extraction_text: str,
                    role: str = "methodology") -> list[str]:
    args = write_cli_files(tmp_path, role)
    del args[args.index("--phase2"):args.index("--phase2") + 2]
    extraction = tmp_path / "extraction.md"
    extraction.write_text(extraction_text, encoding="utf-8")
    return args + ["--extraction", str(extraction), "--role", role]


def test_extraction_stage_passes_on_rr_grammar(tmp_path, capsys):
    assert phase.main(extraction_args(tmp_path, GRIM_EXTRACTION)) == \
        phase.EXIT_PASS
    assert "EXTRACTION-CONFORMANCE: PASS" in capsys.readouterr().out


def test_extraction_stage_passes_on_attestation_with_advisory(tmp_path,
                                                              capsys):
    assert phase.main(extraction_args(tmp_path, ATTESTATION_EXTRACTION)) == \
        phase.EXIT_PASS
    out = capsys.readouterr().out
    assert "EXTRACTION-CONFORMANCE: PASS" in out
    assert "[RECEIPT-ATTESTATION:" in out


def test_extraction_stage_is_methodology_only(tmp_path, capsys):
    assert phase.main(
        extraction_args(tmp_path, GRIM_EXTRACTION, role="eic")
    ) == phase.EXIT_CONTRACT
    assert "[ROLE-BINDING:" in capsys.readouterr().out


def test_extraction_preamble_prose_is_nonconforming(tmp_path, capsys):
    assert phase.main(extraction_args(
        tmp_path, "I will now extract the statistics.\n\n" + GRIM_EXTRACTION
    )) == phase.EXIT_CONFORMANCE
    assert "[EXTRACTION-GRAMMAR:" in capsys.readouterr().out


def test_extraction_extra_section_is_nonconforming(tmp_path, capsys):
    assert phase.main(extraction_args(
        tmp_path, GRIM_EXTRACTION + "\n## Notes\n\nsome prose\n"
    )) == phase.EXIT_CONFORMANCE
    assert "[EXTRACTION-GRAMMAR:" in capsys.readouterr().out


def test_extraction_missing_section_is_nonconforming(tmp_path, capsys):
    assert phase.main(extraction_args(
        tmp_path, "## Wrong Heading\n\nn: 87\n"
    )) == phase.EXIT_CONFORMANCE
    assert "[EXTRACTION-GRAMMAR:" in capsys.readouterr().out


def test_extraction_unknown_field_is_nonconforming(tmp_path, capsys):
    assert phase.main(extraction_args(
        tmp_path, GRIM_EXTRACTION + "surprise_field: value\n"
    )) == phase.EXIT_CONFORMANCE
    assert "unknown field" in capsys.readouterr().out


def test_extraction_prose_line_inside_section_is_nonconforming(tmp_path,
                                                               capsys):
    assert phase.main(extraction_args(
        tmp_path, GRIM_EXTRACTION + "This mean looks impossible to me.\n"
    )) == phase.EXIT_CONFORMANCE
    assert "not a machine line" in capsys.readouterr().out


def test_extraction_invalid_anchor_is_nonconforming(tmp_path, capsys):
    bad = GRIM_EXTRACTION.replace(
        "evidence_anchor: table: Table 2, M=3.847 with N=87",
        "evidence_anchor: somewhere in the paper",
    )
    assert phase.main(extraction_args(tmp_path, bad)) == \
        phase.EXIT_CONFORMANCE
    assert "ANCHOR" in capsys.readouterr().out


def test_extraction_and_phase2_stages_are_mutually_exclusive(tmp_path):
    args = write_cli_files(tmp_path, "methodology")
    extraction = tmp_path / "extraction.md"
    extraction.write_text(GRIM_EXTRACTION, encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        phase._parse_args(
            args + ["--extraction", str(extraction), "--role", "methodology"]
        )
    assert exc.value.code == 2


def test_injected_receipts_flag_requires_phase2(tmp_path):
    args = phase1_only_args(tmp_path, "methodology")
    with pytest.raises(SystemExit) as exc:
        phase._parse_args(args + ["--injected-receipts", "x.md"])
    assert exc.value.code == 2


def injected_receipts_text() -> str:
    return recompute.compute_receipts(
        recompute.parse_extraction(GRIM_EXTRACTION)
    )


def injected_cli(tmp_path: Path, card_receipt_lines: list[str],
                 injected_text: str, body: str = W1_BACKREF_BODY,
                 role: str = "methodology") -> list[str]:
    args = write_cli_files(tmp_path, role)
    (tmp_path / "p2.md").write_text(
        phase2_text(role, body=body, receipts=card_receipt_lines),
        encoding="utf-8",
    )
    injected = tmp_path / "injected.md"
    injected.write_text(injected_text, encoding="utf-8")
    return args + ["--role", role, "--injected-receipts", str(injected)]


def faithful_card_lines(injected_text: str) -> list[str]:
    lines = [line for line in injected_text.splitlines()[1:] if line]
    return lines + ["finding_ref: W1"]


def test_injected_identity_passes_on_verbatim_copy(tmp_path):
    injected = injected_receipts_text()
    assert phase.main(injected_cli(
        tmp_path, faithful_card_lines(injected), injected
    )) == phase.EXIT_PASS


def test_injected_identity_rejects_an_altered_line(tmp_path, capsys):
    injected = injected_receipts_text()
    lines = [
        line.replace("status: mismatch", "status: consistent")
        if line == "status: mismatch" else line
        for line in faithful_card_lines(injected)
        if line != "finding_ref: W1"
    ]
    assert phase.main(injected_cli(
        tmp_path, lines, injected, body="clean methodology review prose"
    )) == phase.EXIT_CONFORMANCE
    assert "[RECEIPT-IDENTITY:" in capsys.readouterr().out


def test_injected_identity_rejects_a_paraphrased_line(tmp_path, capsys):
    injected = injected_receipts_text()
    lines = [
        "derivation: I re-derived this my own way" if
        line.startswith("derivation: ") else line
        for line in faithful_card_lines(injected)
    ]
    assert phase.main(injected_cli(tmp_path, lines, injected)) == \
        phase.EXIT_CONFORMANCE
    assert "[RECEIPT-IDENTITY:" in capsys.readouterr().out


def test_injected_identity_rejects_an_extra_receipt(tmp_path, capsys):
    injected = injected_receipts_text()
    extra = [
        "### AR2",
        "procedure_id: n_from_df",
        "evidence_anchor: table: Table 3, t(156) with N at most 142",
        "reported_inputs: df=156, stated analytic N at most 142",
        "assumptions: independent-groups t as stated",
        "derivation: df=N1+N2-2 gives N = 158",
        "derived_value_or_range: implied N = 158",
        "comparison_rule: implied N must not exceed 142",
        "status: consistent",
        "df_identity: df=N1+N2-2",
    ]
    assert phase.main(injected_cli(
        tmp_path, faithful_card_lines(injected) + extra, injected
    )) == phase.EXIT_CONFORMANCE
    assert "[RECEIPT-IDENTITY:" in capsys.readouterr().out


def test_injected_identity_survives_added_blank_lines(tmp_path):
    injected = injected_receipts_text()
    spaced = []
    for line in faithful_card_lines(injected):
        spaced += [line, ""]
    assert phase.main(injected_cli(tmp_path, spaced, injected)) == \
        phase.EXIT_PASS


def test_injected_receipts_are_methodology_only(tmp_path, capsys):
    injected = injected_receipts_text()
    args = write_cli_files(tmp_path, "eic")
    injected_path = tmp_path / "injected.md"
    injected_path.write_text(injected, encoding="utf-8")
    assert phase.main(
        args + ["--role", "eic", "--injected-receipts", str(injected_path)]
    ) == phase.EXIT_CONTRACT
    assert "[ROLE-BINDING:" in capsys.readouterr().out


def test_injected_file_without_heading_is_a_contract_error(tmp_path, capsys):
    injected = injected_receipts_text()
    assert phase.main(injected_cli(
        tmp_path, faithful_card_lines(injected),
        "### AR1\nprocedure_id: grim\n",
    )) == phase.EXIT_CONTRACT
    assert "[INJECTED-RECEIPTS-INVALID:" in capsys.readouterr().out


def test_injected_identity_pass_emits_its_witness_marker(tmp_path, capsys):
    injected = injected_receipts_text()
    assert phase.main(injected_cli(
        tmp_path, faithful_card_lines(injected), injected
    )) == phase.EXIT_PASS
    assert "RECEIPT-IDENTITY: PASS" in capsys.readouterr().out


def test_injected_identity_rejects_a_decorated_finding_ref(tmp_path, capsys):
    injected = injected_receipts_text()
    lines = [
        "- **finding_ref**: W1" if line == "finding_ref: W1" else line
        for line in faithful_card_lines(injected)
    ]
    assert phase.main(injected_cli(tmp_path, lines, injected)) == \
        phase.EXIT_CONFORMANCE
    assert "[RECEIPT-IDENTITY:" in capsys.readouterr().out


def test_an_escaped_backtick_span_cannot_hide_a_dissent(
):
    text = phase2_with_dissent_section([
        "Note: \\` <!-- \\` end.",
        "dimension_id: D1",
        "rationale: plan understated the sampling frame. -->",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


def test_a_cross_line_code_span_cannot_hide_a_dissent():
    text = phase2_with_dissent_section([
        "Note on markup: `",
        "` <!-- `",
        "dimension_id: D1",
        "rationale: plan was inadequate -->",
    ])
    with pytest.raises(phase.ConformanceError,
                       match="DISSENT-HIDDEN|DISSENT-GRAMMAR"):
        phase.parse_dissent_dimensions(text)


def test_balanced_inline_code_mention_still_parses_after_the_fix():
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: the seat wrote `<!--` and `-->` in inline code",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_an_empty_comment_closer_overlap_does_not_false_abort():
    for empty in ("<!-->", "<!--->"):
        text = phase2_with_dissent_section([
            f"note {empty}",
            "dimension_id: D1",
            "rationale: plan was inadequate",
        ])
        assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_a_mid_line_reopen_after_a_close_hides_again():
    text = phase2_with_dissent_section([
        "prose <!-- first --> more <!--",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        "-->",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-HIDDEN"):
        phase.parse_dissent_dimensions(text)


def test_a_mid_line_double_close_leaves_fields_parsed():
    text = phase2_with_dissent_section([
        "prose <!-- a --> and <!-- b --> clear:",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


@pytest.mark.parametrize("raw_html", [
    "<script>",
    "</script>",
    "<style media=\"screen\">",
    "<template>",
    "<div hidden>",
    "<span style=\"display:none\">",
    "<input type=\"hidden\" />",
    "<details>",
    "<svg aria-hidden=\"true\">",
    "<!DOCTYPE html>",
    "<![CDATA[",
    "<?xml version=\"1.0\"?>",
    "<script",
    "<span>dimension_id</span>: D1",
])
def test_non_comment_raw_html_in_dissent_aborts(raw_html):
    text = phase2_with_dissent_section([
        raw_html,
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-RAW-HTML"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("container", ["- ", "* ", "1. ", "> ", "> - "])
def test_container_prefixed_raw_html_in_dissent_aborts(container):
    text = phase2_with_dissent_section([
        f"{container}<template hidden>",
        "dimension_id: D1",
        "rationale: plan was inadequate",
        f"{container}</template>",
    ])
    with pytest.raises(phase.ConformanceError, match="DISSENT-RAW-HTML"):
        phase.parse_dissent_dimensions(text)


@pytest.mark.parametrize("code", [
    "`<script>`",
    "``<template data-tick=`x`>``",
    "```<span hidden>```",
])
def test_inline_code_raw_html_mention_in_dissent_is_permitted(code):
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        f"rationale: the seat mentioned {code} as literal syntax",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_fenced_raw_html_example_in_dissent_keeps_existing_semantics():
    text = phase2_with_dissent_section([
        "```html",
        "<script>",
        "const example = true;",
        "</script>",
        "```",
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_raw_html_outside_dissent_span_is_not_scanned():
    text = phase2_with_dissent_section([
        "dimension_id: D1",
        "rationale: plan was inadequate",
    ]).replace(
        "## Review Body",
        "## Review Body\n\n<script hidden>outside the dissent span</script>",
        1,
    )
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


@pytest.mark.parametrize("prose", [
    "rationale: compare x < y before accepting the plan",
    "rationale: see <https://example.test> for the public protocol",
    "rationale: contact <reviewer@example.test> for the archived note",
])
def test_non_html_angle_bracket_prose_in_dissent_is_permitted(prose):
    text = phase2_with_dissent_section(["dimension_id: D1", prose])
    assert phase.parse_dissent_dimensions(text).dimensions == {"D1"}


def test_raw_html_without_fields_aborts_instead_of_empty_advisory():
    text = phase2_with_dissent_section(["<template>withdrawn draft</template>"])
    with pytest.raises(phase.ConformanceError, match="DISSENT-RAW-HTML"):
        phase.parse_dissent_dimensions(text)
