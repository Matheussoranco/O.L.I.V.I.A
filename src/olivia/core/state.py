from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from olivia.core.records import (
    AnalysisResult,
    DiscoveryReport,
    ExperimentPlan,
    Flashcard,
    Hypothesis,
    Paper,
    QuizQuestion,
    StudyPlan,
)


def _hypotheses_reducer(left: list[Hypothesis], right: list[Hypothesis]) -> list[Hypothesis]:
    """Merge hypothesis lists by replacing existing entries with the same ID.

    This allows :func:`olivia.core.graph.node_revise` to return a "retired" copy
    of the original hypothesis (status = "revised") alongside the new revision,
    so the original is marked as revised in the state without mutating the
    input object.
    """
    by_id = {h.id: h for h in left}
    for h in right:
        by_id[h.id] = h
    return list(by_id.values())


def _append(left: list[Any], right: list[Any]) -> list[Any]:
    return list(left) + list(right)


def _replace(left: Any, right: Any) -> Any:
    return right


Mode = Literal["ask", "research", "study"]


class OliviaState(TypedDict, total=False):
    messages: Annotated[list[dict[str, str]], _append]
    question: Annotated[str, _replace]
    mode: Annotated[Mode, _replace]
    phase: Annotated[str, _replace]
    iteration: Annotated[int, _replace]
    errors: Annotated[list[str], _append]

    papers: Annotated[list[Paper], _append]
    literature_synthesis: Annotated[str, _replace]
    hypotheses: Annotated[list[Hypothesis], _hypotheses_reducer]
    experiments: Annotated[list[ExperimentPlan], _append]
    analyses: Annotated[list[AnalysisResult], _append]
    critique: Annotated[str, _replace]
    needs_revision: Annotated[bool, _replace]
    report: Annotated[DiscoveryReport | None, _replace]

    study_plan: Annotated[StudyPlan | None, _replace]
    flashcards: Annotated[list[Flashcard], _append]
    quiz: Annotated[list[QuizQuestion], _append]

    answer: Annotated[str, _replace]
    answer_expert: Annotated[str, _replace]


def make_initial_state(question: str = "", mode: Mode | str = "ask") -> OliviaState:
    return OliviaState(
        messages=[],
        question=question,
        mode=mode,  # type: ignore[typeddict-item]
        phase="init",
        iteration=0,
        errors=[],
        papers=[],
        literature_synthesis="",
        hypotheses=[],
        experiments=[],
        analyses=[],
        critique="",
        needs_revision=False,
        report=None,
        study_plan=None,
        flashcards=[],
        quiz=[],
        answer="",
        answer_expert="",
    )
