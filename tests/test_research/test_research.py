"""Research cycle — falsifiability gates, offline templates, LLM parsing."""

from __future__ import annotations

import json
from typing import Any

from olivia.core.records import AnalysisResult, ExperimentPlan, Hypothesis, Paper, Variable
from olivia.llm.client import NullClient
from olivia.research import (
    critique_research,
    design_experiment,
    generate_hypotheses,
    is_falsifiable,
    review_literature,
    revise_hypothesis,
    run_analysis,
    write_report,
)


def _good_hypothesis(**overrides) -> Hypothesis:
    fields: dict[str, Any] = dict(
        statement="Spacing reviews increases retention.",
        predictions=["Spaced group scores higher at 30 days."],
        falsification_test="Randomise spacing; equal scores refute it.",
    )
    fields.update(overrides)
    return Hypothesis(**fields)


# ---------------------------------------------------------------------------
# is_falsifiable
# ---------------------------------------------------------------------------


def test_is_falsifiable_accepts_complete_hypothesis():
    assert is_falsifiable(_good_hypothesis())


def test_is_falsifiable_requires_test_and_predictions():
    assert not is_falsifiable(_good_hypothesis(falsification_test="  "))
    assert not is_falsifiable(_good_hypothesis(predictions=[]))


def test_is_falsifiable_rejects_untestable_wording():
    h = _good_hypothesis(statement="This holds in every possible world and cannot be tested.")
    assert not is_falsifiable(h)


# ---------------------------------------------------------------------------
# generate / revise hypotheses
# ---------------------------------------------------------------------------


def test_generate_hypotheses_offline_template():
    hypotheses = generate_hypotheses("Why do we sleep?", [], client=NullClient())
    assert len(hypotheses) == 1
    h = hypotheses[0]
    assert h.confidence == 0.3
    assert is_falsifiable(h)
    assert "Why do we sleep?" in h.statement


def test_generate_hypotheses_drops_unfalsifiable_llm_output(fake_client):
    payload = [
        {
            "statement": "Sleep consolidates memory.",
            "predictions": ["Sleep-deprived recall drops."],
            "falsification_test": "Deprivation study with equal recall refutes it.",
            "confidence": 0.7,
        },
        {
            "statement": "Sleep is beneficial in ways that cannot be measured.",
            "predictions": ["none"],
            "falsification_test": "",
        },
    ]
    hypotheses = generate_hypotheses("Why sleep?", [], client=fake_client(json.dumps(payload)))
    assert [h.statement for h in hypotheses] == ["Sleep consolidates memory."]
    assert hypotheses[0].confidence == 0.7


def test_generate_hypotheses_clamps_confidence(fake_client):
    payload = [
        {
            "statement": "S",
            "predictions": ["p"],
            "falsification_test": "t",
            "confidence": 7,
        }
    ]
    (h,) = generate_hypotheses("q", [], client=fake_client(json.dumps(payload)))
    assert h.confidence == 1.0


def test_generate_hypotheses_rejects_non_finite_confidence(fake_client):
    payload = [
        {
            "statement": "S",
            "predictions": ["p"],
            "falsification_test": "t",
            "confidence": "NaN",
        }
    ]
    (h,) = generate_hypotheses("q", [], client=fake_client(json.dumps(payload)))
    assert h.confidence == 0.5


def test_revise_hypothesis_offline_makes_low_confidence_child():
    parent = _good_hypothesis(confidence=0.5)
    child = revise_hypothesis(parent, "sample too small", client=NullClient())
    assert child.parent_id == parent.id
    assert child.id != parent.id
    assert child.confidence == 0.4
    assert "sample too small" in child.rationale


def test_revise_hypothesis_llm_child_keeps_lineage(fake_client):
    parent = _good_hypothesis()
    payload = {
        "statement": "Spacing helps only beyond 24h gaps.",
        "predictions": ["No gain for <24h gaps."],
        "falsification_test": "Compare 1h vs 48h gaps.",
        "confidence": 0.6,
    }
    client = fake_client(json.dumps(payload))
    child = revise_hypothesis(parent, "gap size unaddressed", client=client)
    assert child.parent_id == parent.id
    assert child.statement == "Spacing helps only beyond 24h gaps."


# ---------------------------------------------------------------------------
# design_experiment
# ---------------------------------------------------------------------------


def test_design_experiment_offline_template():
    plan = design_experiment(_good_hypothesis(), client=NullClient())
    assert plan.design == "simulation"
    kinds = {v.kind for v in plan.variables}
    assert {"independent", "dependent"} <= kinds
    assert plan.code == ""
    assert plan.risks  # flags itself as a template needing human review


def test_design_experiment_sample_size_is_symbolic_not_llm(fake_client):
    payload = {
        "design": "randomised controlled",
        "variables": [{"name": "gap", "kind": "independent"}],
        "procedure": ["randomise", "test"],
        "expected_effect_size": 0.5,
        "analysis_plan": "t-test",
        "code": "",
    }
    plan = design_experiment(_good_hypothesis(), client=fake_client(json.dumps(payload)))
    assert plan.sample_size == 63  # required_sample_size(0.5), not a model guess
    assert plan.power == 0.8
    assert plan.hypothesis_id


# ---------------------------------------------------------------------------
# run_analysis
# ---------------------------------------------------------------------------


def test_run_analysis_executes_code_and_reads_stats():
    code = 'import json; print(json.dumps({"effect_size": 0.8, "p_value": 0.01}))'
    plan = ExperimentPlan(design="simulation", code=code)
    result = run_analysis(plan, client=NullClient())
    assert result.effect_size == 0.8
    assert result.p_value == 0.01
    assert result.supports_hypothesis is True


def test_run_analysis_nonsignificant_does_not_support():
    code = 'import json; print(json.dumps({"effect_size": 0.1, "p_value": 0.6}))'
    result = run_analysis(ExperimentPlan(code=code), client=NullClient())
    assert result.supports_hypothesis is False


def test_run_analysis_ignores_unrepresentable_statistics():
    code = (
        "import json; print(json.dumps({'effect_size': 0.8, 'p_value': 0.01, "
        "'statistics': {'huge': 10**400}}))"
    )
    result = run_analysis(ExperimentPlan(code=code), client=NullClient())
    assert result.effect_size == 0.8
    assert result.statistics == {}


def test_run_analysis_broken_code_reports_failure():
    result = run_analysis(ExperimentPlan(code="raise RuntimeError('bad sim')"), client=NullClient())
    assert "failed" in result.summary.lower()
    assert result.supports_hypothesis is None


def test_run_analysis_codeless_offline_abstains():
    result = run_analysis(ExperimentPlan(), client=NullClient())
    assert result.supports_hypothesis is None
    assert "inconclusive" in result.summary


# ---------------------------------------------------------------------------
# critique_research
# ---------------------------------------------------------------------------


def test_critique_flags_structural_flaws_offline():
    bad_h = _good_hypothesis(falsification_test="")
    exp = ExperimentPlan(
        hypothesis_id=bad_h.id,
        variables=[Variable(name="x", kind="independent")],
        sample_size=4,
    )
    critique, needs_revision = critique_research("q", [bad_h], [exp], [], client=NullClient())
    assert needs_revision
    assert "not falsifiable" in critique
    assert "no controlled variables" in critique
    assert "never analysed" in critique
    assert "underpowered" in critique


def test_critique_flags_p_value_without_effect_size():
    exp = ExperimentPlan(variables=[Variable(name="c", kind="controlled")])
    analysis = AnalysisResult(experiment_id=exp.id, p_value=0.03)
    critique, needs_revision = critique_research(
        "q", [_good_hypothesis()], [exp], [analysis], client=NullClient()
    )
    assert needs_revision
    assert "without an effect size" in critique


def test_critique_clean_cycle_passes_offline():
    h = _good_hypothesis()
    exp = ExperimentPlan(
        hypothesis_id=h.id,
        variables=[Variable(name="c", kind="controlled")],
        sample_size=64,
    )
    analysis = AnalysisResult(experiment_id=exp.id, p_value=0.01, effect_size=0.5)
    critique, needs_revision = critique_research("q", [h], [exp], [analysis], client=NullClient())
    assert not needs_revision
    assert critique == "No structural flaws found."


def test_critique_llm_can_add_but_not_remove_findings(fake_client):
    client = fake_client(
        json.dumps(
            {
                "critique": "Confound: time of day.",
                "needs_revision": True,
                "fixes": ["Randomise session times."],
            }
        )
    )
    h = _good_hypothesis()
    exp = ExperimentPlan(
        hypothesis_id=h.id,
        variables=[Variable(name="c", kind="controlled")],
        sample_size=64,
    )
    analysis = AnalysisResult(experiment_id=exp.id, p_value=0.01, effect_size=0.5)
    critique, needs_revision = critique_research("q", [h], [exp], [analysis], client=client)
    assert needs_revision  # LLM verdict honoured even with clean structure
    assert "Confound: time of day." in critique
    assert "Randomise session times." in critique


def test_critique_ignores_non_boolean_needs_revision(fake_client):
    client = fake_client(json.dumps({"critique": "", "needs_revision": "false", "fixes": []}))
    h = _good_hypothesis()
    exp = ExperimentPlan(
        hypothesis_id=h.id,
        variables=[Variable(name="c", kind="controlled")],
        sample_size=64,
    )
    analysis = AnalysisResult(experiment_id=exp.id, p_value=0.01, effect_size=0.5)
    _, needs_revision = critique_research("q", [h], [exp], [analysis], client=client)
    assert not needs_revision


# ---------------------------------------------------------------------------
# write_report / review_literature
# ---------------------------------------------------------------------------


def test_write_report_offline_sections_and_conclusion():
    h = _good_hypothesis(confidence=0.6)
    exp = ExperimentPlan(hypothesis_id=h.id, design="simulation")
    analysis = AnalysisResult(
        experiment_id=exp.id, summary="ran", p_value=0.01, effect_size=0.7, supports_hypothesis=True
    )
    report = write_report(
        "q",
        [Paper(title="P1", year=2020)],
        [h],
        [exp],
        [analysis],
        critique="minor",
        client=NullClient(),
    )
    assert "1 of 1 hypotheses were supported" in report.conclusion
    assert report.confidence == 0.6  # mean confidence of supported hypotheses
    for section in (
        "## Literature",
        "## Hypotheses",
        "## Experiments",
        "## Results",
        "## Limitations",
        "## Conclusion",
        "## Open Questions",
    ):
        assert section in report.report_markdown
    assert "P1" in report.report_markdown


def test_write_report_unsupported_hypotheses_stay_open():
    h = _good_hypothesis()
    report = write_report("q", [], [h], [], [], client=NullClient())
    assert "No hypothesis found support" in report.conclusion
    assert report.confidence == 0.0
    assert any(h.statement[:50] in q for q in report.open_questions)


def test_write_report_rejects_non_finite_llm_confidence(fake_client):
    h = _good_hypothesis(confidence=0.6)
    exp = ExperimentPlan(hypothesis_id=h.id, design="simulation")
    analysis = AnalysisResult(
        experiment_id=exp.id, summary="ran", p_value=0.01, effect_size=0.7, supports_hypothesis=True
    )
    response = json.dumps({"conclusion": "Result.", "open_questions": [], "confidence": "NaN"})
    report = write_report("q", [], [h], [exp], [analysis], client=fake_client(response))
    assert report.confidence == 0.6


def test_review_literature_offline_is_honest_about_no_retrieval():
    papers, synthesis = review_literature("spaced repetition", client=NullClient())
    assert papers == []  # network is blocked; _get degrades to None
    assert "No literature could be retrieved" in synthesis


def test_run_analysis_extracts_ci_and_derives_hedges_olkin_fallback():
    code_with_ci = (
        'import json; print(json.dumps({"effect_size": 0.72, "p_value": 0.004, '
        '"ci_low": 0.35, "ci_high": 1.09}))'
    )
    res = run_analysis(ExperimentPlan(design="simulation", code=code_with_ci), client=NullClient())
    assert res.ci_low == 0.35
    assert res.ci_high == 1.09
    assert "95% CI = [0.350, 1.090]" in res.summary

    code_with_list_ci = (
        'import json; print(json.dumps({"effect_size": 0.65, "p_value": 0.01, "ci": [0.2, 1.1]}))'
    )
    res2 = run_analysis(
        ExperimentPlan(design="simulation", code=code_with_list_ci), client=NullClient()
    )
    assert (res2.ci_low, res2.ci_high) == (0.2, 1.1)

    code_without_ci = 'import json; print(json.dumps({"effect_size": 0.6, "p_value": 0.005}))'
    res3 = run_analysis(
        ExperimentPlan(design="simulation", sample_size=64, code=code_without_ci),
        client=NullClient(),
    )
    # A planned sample size was never observed, so nothing is derived from it.
    assert res3.ci_low is None and res3.ci_high is None

    def derived(statistics: str) -> AnalysisResult:
        code = (
            'import json; print(json.dumps({"effect_size": 0.3, "p_value": 0.04, '
            f'"statistics": {statistics}}}))'
        )
        return run_analysis(ExperimentPlan(design="simulation", code=code), client=NullClient())

    total = derived('{"n": 128}')  # commonly the total, not the size of each group
    assert total.ci_low is None and total.ci_high is None
    per_group = derived('{"n_per_group": 64}')
    assert per_group.ci_low < 0 < per_group.ci_high
    assert "derived by O.L.I.V.I.A." in per_group.summary


def test_run_analysis_repairs_broken_simulation_once_with_llm(fake_client):
    fixed_code = (
        'import json; print(json.dumps({"effect_size": 0.8, "p_value": 0.002, '
        '"ci_low": 0.4, "ci_high": 1.2}))'
    )
    client = fake_client(json.dumps({"code": fixed_code}))
    plan = ExperimentPlan(design="simulation", code="raise RuntimeError('oops')")
    res = run_analysis(plan, client=client)
    assert res.effect_size == 0.8
    assert res.p_value == 0.002
    assert (res.ci_low, res.ci_high) == (0.4, 1.2)
    assert res.supports_hypothesis is True


def test_write_report_renders_imrad_and_ci(fake_client):
    h = _good_hypothesis(confidence=0.8)
    exp = ExperimentPlan(
        hypothesis_id=h.id,
        design="randomised controlled",
        sample_size=64,
        power=0.8,
        variables=[
            Variable(name="schedule", kind="independent"),
            Variable(name="recall", kind="dependent"),
            Variable(name="study_time", kind="controlled"),
        ],
    )
    analysis = AnalysisResult(
        experiment_id=exp.id,
        summary="Simulation executed",
        effect_size=0.75,
        ci_low=0.39,
        ci_high=1.11,
        p_value=0.0001,
        supports_hypothesis=True,
    )
    payload = {
        "introduction": "Spaced practice distributes retrieval across time.",
        "methods": "We simulated 64 learners per arm holding total study time fixed.",
        "results_narrative": "Spaced retrieval yielded d = 0.75 (95% CI [0.39, 1.11], p = 0.0001).",
        "discussion": "Findings strongly support spaced retrieval over massed cramming.",
        "conclusion": "Spaced repetition outperformed massed practice with a large effect.",
        "open_questions": ["Does the optimal interval scale with retention horizon?"],
        "confidence": 0.85,
    }
    report = write_report(
        "Does spaced repetition beat massed practice?",
        [Paper(title="Cepeda et al.", year=2006)],
        [h],
        [exp],
        [analysis],
        critique="No structural flaws found.",
        literature_synthesis="Prior meta-analyses favour distributed practice.",
        client=fake_client(json.dumps(payload)),
    )
    for heading in (
        "## Introduction",
        "## Methods",
        "## Results",
        "## Discussion",
        "## Conclusion",
    ):
        assert heading in report.report_markdown
    assert "95% CI [0.390, 1.110]" in report.report_markdown
    assert "Spaced practice distributes retrieval across time." in report.report_markdown
    assert "We simulated 64 learners per arm" in report.report_markdown
    assert "Findings strongly support spaced retrieval" in report.report_markdown


def test_full_research_cycle_never_presents_a_simulation_as_a_finding():
    from olivia.core.graph import run_cycle
    from olivia.llm.client import LLMClient, LLMResponse

    sim_supported = (
        "import json, math, random, statistics\n"
        "rng = random.Random(42)\n"
        "n = 64\n"
        "a = [rng.gauss(0.75, 0.15) for i in range(n)]\n"
        "b = [rng.gauss(0.55, 0.15) for i in range(n)]\n"
        "ma, mb = statistics.mean(a), statistics.mean(b)\n"
        "va, vb = statistics.variance(a), statistics.variance(b)\n"
        "sp = math.sqrt(((n - 1) * va + (n - 1) * vb) / (2 * n - 2))\n"
        "d = (ma - mb) / sp\n"
        "se_d = math.sqrt(2.0 / n + (d * d) / (4.0 * n))\n"
        "t_stat = (ma - mb) / math.sqrt(va / n + vb / n)\n"
        "p = math.erfc(abs(t_stat) / math.sqrt(2.0))\n"
        "print(json.dumps({'effect_size': round(d, 4), 'p_value': p, "
        "'ci_low': round(d - 1.96 * se_d, 4), 'ci_high': round(d + 1.96 * se_d, 4), "
        "'statistics': {'n_per_group': n}}))\n"
    )

    hypotheses_resp = json.dumps(
        [
            {
                "statement": "Distributed study sessions increase 30-day recall over massed study.",
                "rationale": "Encoding variability and retrieval effort strengthen memory traces.",
                "predictions": ["Spaced learners score higher on 30-day delayed recall."],
                "falsification_test": "Equal or lower 30-day recall for spaced vs massed study.",
                "confidence": 0.85,
            },
            {
                "statement": "Expanding intervals outperform fixed equal intervals at 30-day.",
                "rationale": "Early retrieval success followed by harder retrieval boosts recall.",
                "predictions": ["Expanding schedule exceeds uniform spacing on delayed recall."],
                "falsification_test": "Uniform spacing matching or exceeding expanding schedule.",
                "confidence": 0.7,
            },
            {
                "statement": "Spacing advantage grows as the final retention interval lengthens.",
                "rationale": "Massed learning decays rapidly while spaced traces decay slowly.",
                "predictions": ["Gap between spaced and massed recall widens from 1d to 30d."],
                "falsification_test": "No interaction between study schedule and retention delay.",
                "confidence": 0.8,
            },
        ]
    )

    experiment_resp = json.dumps(
        {
            "design": "randomised controlled",
            "variables": [
                {"name": "schedule", "kind": "independent", "description": "Spaced vs massed"},
                {"name": "recall_30d", "kind": "dependent", "description": "30-day recall"},
                {"name": "total_minutes", "kind": "controlled", "description": "Fixed 60 min"},
            ],
            "procedure": ["Randomise subjects", "Deliver equal study time", "Test at 30 days"],
            "expected_effect_size": 0.5,
            "expected_effect_direction": "positive",
            "analysis_plan": "Welch's t-test with Cohen's d and 95% CI.",
            "materials": ["Word-pair deck"],
            "risks": ["Attrition at 30-day follow-up"],
            "code": sim_supported,
        }
    )

    critique_resp = json.dumps(
        {
            "critique": "Designs declare controlled study time and are adequately powered.",
            "needs_revision": False,
            "fixes": [],
        }
    )

    report_resp = json.dumps(
        {
            "introduction": "Spaced vs massed practice is a foundational memory question.",
            "methods": "Three powered simulations (n=64/group) tested spacing hypotheses.",
            "results_narrative": "All three arms produced positive Cohen's d with p < 0.001.",
            "discussion": "Consistent positive effects support distributed retrieval practice.",
            "conclusion": "Spaced repetition beat massed practice across all three hypotheses.",
            "open_questions": ["How does spacing interact with complex conceptual material?"],
            "confidence": 0.82,
        }
    )

    class _ScriptedClient(LLMClient):
        name = "scripted"

        def __init__(self) -> None:
            self.calls = 0

        @property
        def available(self) -> bool:
            return True

        def complete(self, messages, system="", max_tokens=None):
            prompt = messages[-1]["content"]
            self.calls += 1
            if "competing scientific hypotheses" in prompt:
                return LLMResponse(text=hypotheses_resp, model="scripted")
            if "Design ONE rigorous experiment" in prompt:
                return LLMResponse(text=experiment_resp, model="scripted")
            if "Attack the weakest remaining link" in prompt:
                return LLMResponse(text=critique_resp, model="scripted")
            if "Write a grounded IMRaD discovery report" in prompt:
                return LLMResponse(text=report_resp, model="scripted")
            return LLMResponse(text="Synthesised literature.", model="scripted")

    state = run_cycle(
        "Does spaced repetition beat massed practice?",
        mode="research",
        client=_ScriptedClient(),
    )
    report = state["report"]
    assert report is not None
    assert state["errors"] == []
    assert len(report.hypotheses) >= 3
    assert all(is_falsifiable(h) for h in report.hypotheses)
    # The scripted "experiment" fixes both group means, so it cannot test anything.
    assert not any(h.status in ("supported", "refuted") for h in report.hypotheses)
    assert all(a.basis == "simulation" and a.code for a in report.analyses)
    assert report.confidence == 0.0
    markdown = report.report_markdown
    for section in ("Introduction", "Methods", "Results", "Discussion", "Conclusion"):
        body = markdown.split(f"## {section}")[1].split("\n## ")[0]
        assert "No data about this question were collected" in body, section
    assert "## Simulation Code" in markdown and "rng.gauss" in markdown
    assert "(in simulation; not evidence)" in markdown
    # The writer model's claims are not used when there are no data.
    assert "beat massed practice across all three" not in markdown
    assert len(report.experiments) >= 3
    assert all(e.sample_size and e.power == 0.8 for e in report.experiments)
    assert all(
        a.effect_size is not None
        and a.p_value is not None
        and a.ci_low is not None
        and a.ci_high is not None
        for a in report.analyses
    )
    for section in ("## Introduction", "## Methods", "## Results", "## Discussion"):
        assert section in report.report_markdown
    assert "95% CI [" in report.report_markdown


def test_write_report_flattens_nested_llm_section_dicts(fake_client):
    h = _good_hypothesis(confidence=0.7)
    exp = ExperimentPlan(hypothesis_id=h.id, design="simulation")
    analysis = AnalysisResult(
        experiment_id=exp.id, summary="ran", p_value=0.01, effect_size=0.6, supports_hypothesis=True
    )
    nested_payload = {
        "introduction": {"background": "Memory decays over time.", "aim": "Test spacing."},
        "methods": {"design": "Two-arm simulation."},
        "results_narrative": ["Positive effect observed."],
        "discussion": {"interpretation": "Spacing helped."},
        "conclusion": "Spacing improved recall.",
        "open_questions": [{"q": "What about 90-day recall?"}],
        "confidence": 0.75,
    }
    report = write_report(
        "q", [], [h], [exp], [analysis], client=fake_client(json.dumps(nested_payload))
    )
    assert "{'background'" not in report.report_markdown
    assert "Memory decays over time." in report.report_markdown
    assert "Two-arm simulation." in report.report_markdown
    assert "Positive effect observed." in report.report_markdown
    assert "Spacing helped." in report.report_markdown
    assert report.open_questions == ["What about 90-day recall?"]


def test_reasoned_verdict_does_not_settle_a_hypothesis():
    h = _good_hypothesis(confidence=0.9)
    plan = ExperimentPlan(hypothesis_id=h.id, design="observational")
    opinion = AnalysisResult(
        experiment_id=plan.id, summary="likely", supports_hypothesis=True, basis="reasoned"
    )
    report = write_report("q", [], [h], [plan], [opinion], client=NullClient())

    assert report.hypotheses[0].status == "proposed"
    assert report.confidence == 0.0
    assert "(by reasoning only; not evidence)" in report.report_markdown
