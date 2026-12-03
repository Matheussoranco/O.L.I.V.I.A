"""Discovery report — deterministic IMRaD-ish markdown, LLM-polished conclusion.

The skeleton is assembled symbolically from the cycle's records, so a report
always exists offline; when a model is available it contributes only the
conclusion, open questions, and a calibrated confidence.
"""

from __future__ import annotations

import dataclasses
import logging
import math
from contextlib import suppress
from statistics import fmean

from olivia.core.records import (
    AnalysisResult,
    DiscoveryReport,
    ExperimentPlan,
    Hypothesis,
    Paper,
)
from olivia.llm.client import LLMClient, get_client
from olivia.llm.prompts import WRITER_SYSTEM
from olivia.llm.structured import ask_json

logger = logging.getLogger(__name__)


def _verdicts_by_hypothesis(
    analyses: list[AnalysisResult], experiments: list[ExperimentPlan]
) -> dict[str, list[bool | None]]:
    """Map hypothesis ids to the verdicts of every analysis that tested them."""
    by_experiment = {e.id: e.hypothesis_id for e in experiments}
    grouped: dict[str, list[bool | None]] = {}
    for analysis in analyses:
        if analysis.basis != "data":
            continue  # a simulation or an opinion cannot settle a hypothesis
        hypothesis_id = by_experiment.get(analysis.experiment_id)
        if hypothesis_id:
            grouped.setdefault(hypothesis_id, []).append(analysis.supports_hypothesis)
    return grouped


def _supported_ids(grouped: dict[str, list[bool | None]]) -> set[str]:
    """Hypothesis ids with at least one supporting and no refuting analyses."""
    return {
        hypothesis_id
        for hypothesis_id, verdicts in grouped.items()
        if any(verdict is True for verdict in verdicts)
        and not any(verdict is False for verdict in verdicts)
    }


def _fallback_conclusion(
    hypotheses: list[Hypothesis], supported: set[str], analyses: list[AnalysisResult]
) -> str:
    tested = sum(1 for a in analyses if a.supports_hypothesis is not None)
    return (
        f"{len(supported)} of {len(hypotheses)} hypotheses were supported by the "
        f"{tested} conclusive analyses in this cycle. "
        + (
            "The supported hypotheses warrant replication with pre-registered designs."
            if supported
            else "No hypothesis found support; the question remains open."
        )
    )


def _no_data_notice(analyses: list[AnalysisResult]) -> str:
    """The statement that opens a report none of whose analyses used data."""
    simulated = sum(1 for a in analyses if a.basis == "simulation")
    reasoned = sum(1 for a in analyses if a.basis == "reasoned")
    return (
        "**No data about this question were collected.** "
        f"{simulated} result(s) come from model-written simulations and {reasoned} from "
        "model reasoning. The proposed experiments were not carried out, and no "
        "hypothesis is supported or refuted by this report."
    )


def _simulated_sections(
    experiments: list[ExperimentPlan], analyses: list[AnalysisResult]
) -> tuple[str, str, str]:
    """Methods, Discussion and Conclusion written without the model's prose."""
    notice = _no_data_notice(analyses)
    designs = " ".join(
        f"Experiment {e.id} proposes a {e.design} design"
        + (f" with n = {e.sample_size}/group" if e.sample_size else "")
        + "; it was not carried out."
        for e in experiments
    )
    methods = (
        f"{notice} {designs} Where code was run, it generated its own numbers from "
        "parameters the model chose; see Simulation Code."
    )
    as_predicted = sum(
        1 for a in analyses if a.basis == "simulation" and a.supports_hypothesis is True
    )
    discussion = (
        f"{notice} A simulated result shows what follows from the assumed parameters, "
        "not whether the assumption holds."
    )
    conclusion = (
        f"{notice} In simulation, {as_predicted} analysis(es) came out as predicted. "
        "The question remains open until the proposed experiments are run on real data."
    )
    return methods, discussion, conclusion


def _as_prose(value: object) -> str:
    """Coerce an LLM JSON field to clean prose, never dumping raw Python dict reprs."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = [_as_prose(item) for item in value]
        return "\n".join(p for p in parts if p)
    if isinstance(value, dict):
        parts = [_as_prose(val) for val in value.values()]
        return "\n\n".join(p for p in parts if p)
    return ""


def _fallback_introduction(
    question: str,
    papers: list[Paper],
    hypotheses: list[Hypothesis],
    literature_synthesis: str,
) -> str:
    intro = (
        f"This investigation evaluates the question: {question} "
        f"Based on {len(papers)} retrieved literature record(s), the cycle formulated "
        f"{len(hypotheses)} falsifiable hypothesis(es) for empirical testing."
    )
    if literature_synthesis.strip():
        return f"{intro}\n\n{literature_synthesis.strip()}"
    return intro


def _fallback_methods(experiments: list[ExperimentPlan]) -> str:
    if not experiments:
        return "No experimental protocols were executed in this cycle."
    parts = []
    for e in experiments:
        vars_desc = (
            ", ".join(f"{v.name} ({v.kind})" for v in e.variables) or "unspecified variables"
        )
        power_desc = (
            f"n = {e.sample_size}/group (power = {e.power:.2f})"
            if e.sample_size and e.power
            else f"n = {e.sample_size}/group"
            if e.sample_size
            else "unpowered"
        )
        plan_desc = e.analysis_plan or "standard effect-size and significance testing"
        parts.append(
            f"Experiment {e.id} used a {e.design} design ({power_desc}) over {vars_desc}; "
            f"analysis plan: {plan_desc}."
        )
    return " ".join(parts)


def _fallback_discussion(
    hypotheses: list[Hypothesis],
    supported: set[str],
    analyses: list[AnalysisResult],
    critique: str,
) -> str:
    refuted = sum(1 for h in hypotheses if h.status == "refuted")
    tested = sum(1 for a in analyses if a.supports_hypothesis is not None)
    base = (
        f"Across {tested} conclusive analysis(es), {len(supported)} of {len(hypotheses)} "
        f"hypotheses were supported and {refuted} were refuted."
    )
    if critique.strip():
        return f"{base} Popperian review noted: {critique.strip().splitlines()[0]}"
    return base


def _markdown(
    question: str,
    papers: list[Paper],
    hypotheses: list[Hypothesis],
    experiments: list[ExperimentPlan],
    analyses: list[AnalysisResult],
    critique: str,
    introduction: str,
    methods: str,
    results_narrative: str,
    discussion: str,
    conclusion: str,
    open_questions: list[str],
) -> str:
    lines = [f"# Discovery Report: {question}", ""]

    lines += ["## Introduction", introduction, ""]

    lines.append("## Literature")
    if papers:
        lines += [
            f"{i}. {p.title} ({p.year or 'n.d.'}, {p.venue or p.source})"
            for i, p in enumerate(papers, 1)
        ]
    else:
        lines.append("_No literature retrieved._")

    lines += ["", "## Hypotheses"]
    for h in hypotheses:
        lines += [
            f"- **{h.statement}**",
            f"  - status: {h.status}, confidence: {h.confidence:.2f}",
            f"  - falsification test: {h.falsification_test or '—'}",
        ]

    lines += ["", "## Methods", methods]

    lines += ["", "## Experiments"]
    if experiments:
        for e in experiments:
            variables = ", ".join(f"{v.name} ({v.kind})" for v in e.variables) or "—"
            sample = f", n = {e.sample_size}/group" if e.sample_size else ""
            lines.append(f"- **{e.id}** — {e.design}{sample}; variables: {variables}")
    else:
        lines.append("_No experiments designed._")

    lines += ["", "## Results"]
    if results_narrative.strip():
        lines += [results_narrative.strip(), ""]
    if analyses:
        for a in analyses:
            effect = f"d = {a.effect_size:.3f}" if a.effect_size is not None else "d = —"
            ci = (
                f", 95% CI [{a.ci_low:.3f}, {a.ci_high:.3f}]"
                if a.ci_low is not None and a.ci_high is not None
                else ""
            )
            p = f"p = {a.p_value:.4g}" if a.p_value is not None else "p = —"
            verdict = {True: "supports", False: "refutes", None: "inconclusive"}[
                a.supports_hypothesis
            ]
            if a.basis != "data" and a.supports_hypothesis is not None:
                where = "in simulation" if a.basis == "simulation" else "by reasoning only"
                verdict = f"{verdict} ({where}; not evidence)"
            lines.append(f"- {a.experiment_id}: {a.summary} ({effect}{ci}, {p}) -> **{verdict}**")
    else:
        lines.append("_No analyses run._")

    programs = [a for a in analyses if a.basis == "simulation" and a.code.strip()]
    if programs:
        lines += ["", "## Simulation Code"]
        for a in programs:
            lines += [f"{a.experiment_id}:", "```python", a.code.strip()[:4000], "```"]
    lines += ["", "## Discussion", discussion]
    lines += ["", "## Limitations", critique or "_No critique recorded._"]
    lines += ["", "## Conclusion", conclusion]
    lines += ["", "## Open Questions"]
    lines += [f"- {q}" for q in open_questions] or ["_None recorded._"]
    return "\n".join(lines)


def write_report(
    question: str,
    papers: list[Paper],
    hypotheses: list[Hypothesis],
    experiments: list[ExperimentPlan],
    analyses: list[AnalysisResult],
    critique: str = "",
    client: LLMClient | None = None,
    literature_synthesis: str = "",
) -> DiscoveryReport:
    """Assemble the end-to-end IMRaD product of one research cycle."""
    client = client or get_client("strong")
    analysed_by_hypothesis = _verdicts_by_hypothesis(analyses, experiments)
    supported = _supported_ids(analysed_by_hypothesis)
    rendered_hypotheses = [
        dataclasses.replace(
            hypothesis,
            status=(
                "supported"
                if hypothesis.id in supported
                else "refuted"
                if any(v is False for v in analysed_by_hypothesis.get(hypothesis.id, []))
                else hypothesis.status
            ),
        )
        for hypothesis in hypotheses
    ]

    supported_confidences = [h.confidence for h in hypotheses if h.id in supported]
    confidence = fmean(supported_confidences) if supported_confidences else 0.0
    introduction = _fallback_introduction(
        question, papers, rendered_hypotheses, literature_synthesis
    )
    methods = _fallback_methods(experiments)
    results_narrative = ""
    discussion = _fallback_discussion(rendered_hypotheses, supported, analyses, critique)
    conclusion = _fallback_conclusion(hypotheses, supported, analyses)
    open_questions = [
        f"What alternative operationalisation would decisively test: {h.statement[:120]}?"
        for h in hypotheses
        if h.id not in supported
    ]

    # With no data at all, these sections are fixed text: model prose must not
    # turn a simulation into a finding.
    no_data = bool(analyses) and not any(a.basis == "data" for a in analyses)
    if no_data:
        methods, discussion, conclusion = _simulated_sections(experiments, analyses)
        results_narrative = _no_data_notice(analyses)
        introduction = f"{_no_data_notice(analyses)}\n\n{introduction}"

    if client.available:
        experiment_summary = [
            {
                "id": e.id,
                "design": e.design,
                "sample_size": e.sample_size,
                "power": e.power,
                "variables": [(v.name, v.kind) for v in e.variables],
                "analysis_plan": e.analysis_plan,
            }
            for e in experiments
        ]
        result_summary = [
            {
                "experiment_id": a.experiment_id,
                "summary": a.summary,
                "effect_size": a.effect_size,
                "ci_low": a.ci_low,
                "ci_high": a.ci_high,
                "p_value": a.p_value,
                "supports": a.supports_hypothesis,
                "basis": a.basis,
            }
            for a in analyses
        ]
        hyp_summary = [(h.statement, h.status, h.falsification_test) for h in rendered_hypotheses]
        prompt = (
            f"Question: {question}\n"
            f"Literature synthesis: {literature_synthesis[:1200] or 'none'}\n"
            f"Hypotheses: {hyp_summary}\n"
            f"Experiments: {experiment_summary}\n"
            f"Key results: {result_summary}\n"
            f"Critique: {critique[:800]}\n\n"
            "Write a grounded IMRaD discovery report from the records above. "
            "Do not invent numbers or citations not present above. A result whose basis is "
            "simulation or reasoned is not a finding about the world; never present it as one. "
            "Every prose field must be a "
            "plain string (not a nested JSON object). Respond as JSON: "
            '{"introduction": "plain string, 1-2 paragraphs framing question, literature, '
            'hypotheses", '
            '"methods": "plain string, 1-2 paragraphs summarising designs, variables, power, '
            'tests", '
            '"results_narrative": "plain string, 1-2 paragraphs reporting d, 95% CIs, p-values", '
            '"discussion": "plain string, 1-2 paragraphs interpreting verdicts and critique '
            'caveats", '
            '"conclusion": "plain string, 2-4 precise sentences grounded in the results above", '
            '"open_questions": [str], "confidence": 0..1}.'
        )
        payload = ask_json(client, prompt, system=WRITER_SYSTEM, max_tokens=3000)
        if isinstance(payload, dict):
            if not no_data:
                introduction = _as_prose(payload.get("introduction")) or introduction
                methods = _as_prose(payload.get("methods")) or methods
                results_narrative = _as_prose(payload.get("results_narrative"))
                discussion = _as_prose(payload.get("discussion")) or discussion
                conclusion = _as_prose(payload.get("conclusion")) or conclusion
            if isinstance(payload.get("open_questions"), list):
                open_questions = [
                    q for q in (_as_prose(item) for item in payload["open_questions"]) if q
                ]
            with suppress(TypeError, ValueError):
                candidate = float(payload.get("confidence", confidence))
                if math.isfinite(candidate):
                    confidence = 0.0 if no_data else min(max(candidate, 0.0), 1.0)

    return DiscoveryReport(
        question=question,
        papers=papers,
        hypotheses=rendered_hypotheses,
        experiments=experiments,
        analyses=analyses,
        conclusion=conclusion,
        open_questions=open_questions,
        confidence=confidence,
        report_markdown=_markdown(
            question,
            papers,
            rendered_hypotheses,
            experiments,
            analyses,
            critique,
            introduction,
            methods,
            results_narrative,
            discussion,
            conclusion,
            open_questions,
        ),
    )
