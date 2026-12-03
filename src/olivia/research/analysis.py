"""Analysis — execute the experiment and read off the statistics.

Measurement beats reasoning: when the plan carries simulation code we run it
in the sandbox and parse the JSON it prints; the LLM is only consulted for
codeless plans, and its output is explicitly labelled reasoning, not data.
"""

from __future__ import annotations

import logging
import math

from olivia.core.records import AnalysisResult, ExperimentPlan
from olivia.llm.client import LLMClient, get_client
from olivia.llm.prompts import RESEARCH_SYSTEM
from olivia.llm.structured import ask_json, extract_json
from olivia.tools.science import python_exec

logger = logging.getLogger(__name__)

_ALPHA = 0.05
_Z_95 = 1.959963984540054


def _as_float(value: object) -> float | None:
    try:
        result = float(value)  # type: ignore[arg-type]
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _extract_ci(
    payload: dict,
    effect_size: float | None,
    statistics: dict[str, float],
) -> tuple[float | None, float | None, bool]:
    """Return ``(low, high, derived)`` for the 95% CI of the effect size.

    Reported bounds are used as given. Otherwise a Hedges-Olkin interval is
    derived, but only from a per-group count that the run itself reports: a bare
    ``n`` is often the total, and a planned sample size was never observed.
    """
    ci_low = _as_float(payload.get("ci_low"))
    ci_high = _as_float(payload.get("ci_high"))
    if ci_low is None or ci_high is None:
        raw_ci = payload.get("ci") or payload.get("ci_95")
        if isinstance(raw_ci, list) and len(raw_ci) == 2:
            ci_low = _as_float(raw_ci[0])
            ci_high = _as_float(raw_ci[1])
    derived = False
    if (ci_low is None or ci_high is None) and effect_size is not None:
        per_group = statistics.get("n_per_group")
        if per_group is not None and per_group >= 2.0:
            se = math.sqrt((2.0 / per_group) + (effect_size * effect_size) / (4.0 * per_group))
            ci_low = effect_size - _Z_95 * se
            ci_high = effect_size + _Z_95 * se
            derived = True
    if ci_low is not None and ci_high is not None and ci_low > ci_high:
        ci_low, ci_high = ci_high, ci_low
    return ci_low, ci_high, derived


def _repair_simulation_code(
    plan: ExperimentPlan,
    failure_detail: str,
    client: LLMClient,
) -> str:
    """Ask the LLM once to fix broken simulation code (stdlib-only JSON output)."""
    prompt = (
        f"The following pure-Python experiment simulation for design '{plan.design}' failed.\n\n"
        f"Original code:\n```python\n{plan.code}\n```\n\n"
        f"Error/output:\n{failure_detail[:600]}\n\n"
        "Fix the code using ONLY Python stdlib (json, math, random, statistics; no numpy/scipy), "
        "deterministic seed, no names starting with '_' (use 'for i in range(n)', never '_'), "
        "printing exactly one JSON object to stdout with keys: "
        '"effect_size", "p_value", "ci_low", "ci_high", "statistics". '
        'Respond as JSON: {"code": "<fixed python code>"}.'
    )
    payload = ask_json(client, prompt, system=RESEARCH_SYSTEM, max_tokens=2000)
    if isinstance(payload, dict):
        code = str(payload.get("code") or "").strip()
        if code:
            return code
    return ""


def _from_execution(plan: ExperimentPlan, output: dict, code: str) -> AnalysisResult:
    """Build an AnalysisResult from a sandbox run's stdout JSON."""
    payload = extract_json(output.get("stdout", "")) or {}
    if not isinstance(payload, dict):
        payload = {}

    raw_stats = payload.get("statistics")
    statistics: dict[str, float] = {}
    if isinstance(raw_stats, dict):
        for key, value in raw_stats.items():
            number = _as_float(value)
            if number is not None:
                statistics[str(key)] = number
    effect_size = _as_float(payload.get("effect_size"))
    p_value = _as_float(payload.get("p_value"))
    ci_low, ci_high, ci_derived = _extract_ci(payload, effect_size, statistics)
    direction = plan.expected_effect_direction
    direction_ok = effect_size is not None and (
        direction == "any"
        or (direction == "positive" and effect_size > 0)
        or (direction == "negative" and effect_size < 0)
    )
    ci_consistent = not (ci_low is not None and ci_high is not None and ci_low <= 0 <= ci_high)
    supports = (
        (
            p_value is not None
            and 0.0 <= p_value <= 1.0
            and direction_ok
            and ci_consistent
            and p_value < _ALPHA
        )
        if effect_size is not None
        else None
    )

    pieces = [f"Simulation executed ({plan.design})."]
    if effect_size is not None:
        pieces.append(f"effect size = {effect_size:.3f}")
    if ci_low is not None and ci_high is not None:
        label = "95% CI (derived by O.L.I.V.I.A. from n per group)" if ci_derived else "95% CI"
        pieces.append(f"{label} = [{ci_low:.3f}, {ci_high:.3f}]")
    if p_value is not None:
        pieces.append(f"p = {p_value:.4g}")
    if not payload:
        pieces.append("stdout contained no parseable JSON — result inconclusive")

    return AnalysisResult(
        experiment_id=plan.id,
        summary="; ".join(pieces),
        statistics=statistics,
        effect_size=effect_size,
        ci_low=ci_low,
        ci_high=ci_high,
        p_value=p_value,
        interpretation=(
            "SIMULATED, NOT MEASURED: outcome of model-written code run on numbers it "
            f"chose itself (alpha = {_ALPHA}). It is not evidence about the question."
            if payload
            else "Execution succeeded but produced no structured result."
        ),
        supports_hypothesis=supports if payload else None,
        basis="simulation",
        code=code,
    )


def run_analysis(
    plan: ExperimentPlan,
    client: LLMClient | None = None,
) -> AnalysisResult:
    """Analyse one experiment plan: execute code, or reason, or abstain."""
    client = client or get_client()

    if plan.code.strip():
        output = python_exec(plan.code, timeout=60.0)
        if output.get("ok"):
            result = _from_execution(plan, output, plan.code)
            if result.supports_hypothesis is not None or not client.available:
                return result
            failure_detail = output.get("stdout") or "no structured JSON with effect_size/p_value"
        else:
            failure_detail = (output.get("stderr") or "unknown error")[-500:]

        if client.available:
            repaired_code = _repair_simulation_code(plan, failure_detail, client)
            if repaired_code:
                repaired_output = python_exec(repaired_code, timeout=60.0)
                if repaired_output.get("ok"):
                    repaired_result = _from_execution(plan, repaired_output, repaired_code)
                    if repaired_result.supports_hypothesis is not None:
                        return repaired_result

        if output.get("ok"):
            return _from_execution(plan, output, plan.code)
        return AnalysisResult(
            experiment_id=plan.id,
            summary=f"Simulation failed to execute: {failure_detail}",
            interpretation="No measurement available; the experiment code errored.",
            supports_hypothesis=None,
            basis="simulation",
        )

    if client.available:
        prompt = (
            f"Experiment design: {plan.design}\n"
            f"Procedure: {plan.procedure}\n"
            f"Analysis plan: {plan.analysis_plan}\n\n"
            "No executable code or data is available. Reason about the most likely "
            "outcome and its interpretation. Respond as JSON: "
            '{"summary": str, "interpretation": str, "supports_hypothesis": true|false|null}.'
        )
        payload = ask_json(client, prompt, system=RESEARCH_SYSTEM)
        if isinstance(payload, dict):
            supports = payload.get("supports_hypothesis")
            return AnalysisResult(
                experiment_id=plan.id,
                summary=str(payload.get("summary", "")).strip(),
                interpretation=(
                    "REASONED, NOT MEASURED: " + str(payload.get("interpretation", "")).strip()
                ),
                supports_hypothesis=supports if isinstance(supports, bool) else None,
                basis="reasoned",
            )

    return AnalysisResult(
        experiment_id=plan.id,
        summary="inconclusive — no executable experiment code",
        interpretation="Neither simulation code nor an LLM backend was available.",
        supports_hypothesis=None,
    )
