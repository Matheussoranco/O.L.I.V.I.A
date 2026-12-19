from __future__ import annotations

import importlib.util
import json

import pytest

from olivia.core.records import WorkedSolution
from olivia.llm.client import NullClient
from olivia.study.solver import solution_to_markdown, solve_problem

_HAS_SYMPY = importlib.util.find_spec("sympy") is not None
_needs_sympy = pytest.mark.skipif(not _HAS_SYMPY, reason="sympy not installed")


@_needs_sympy
def test_solve_quadratic_shows_work():
    sol = solve_problem("solve x**2 - 5*x + 6 = 0 for x", client=NullClient())
    assert sol.method == "symbolic"
    assert sol.confidence == 0.9
    assert "x = 2" in sol.final_answer and "x = 3" in sol.final_answer
    descriptions = " ".join(s.description.lower() for s in sol.steps)
    assert "factor" in descriptions
    assert len(sol.steps) >= 3


@_needs_sympy
def test_solve_derivative_and_integral():
    deriv = solve_problem("differentiate x**3 + 2*x", client=NullClient())
    assert deriv.method == "symbolic"
    assert "3*x**2 + 2" in deriv.final_answer
    integral = solve_problem("integrate 2*x", client=NullClient())
    assert "x**2" in integral.final_answer and "+ C" in integral.final_answer


@_needs_sympy
def test_evaluate_arithmetic_is_exact():
    assert solve_problem("what is 12 * 8 + 5", client=NullClient()).final_answer == "101"
    assert solve_problem("what is 10/4", client=NullClient()).final_answer == "5/2"


def test_chemistry_molar_mass_route():
    sol = solve_problem("molar mass of H2SO4", client=NullClient())
    assert sol.method == "chemistry"
    assert sol.confidence == 0.95
    assert "98" in sol.final_answer
    assert sol.steps


def test_chemistry_balance_route():
    sol = solve_problem("balance H2 + O2 -> H2O", client=NullClient())
    assert sol.method == "chemistry"
    assert sol.final_answer == "2 H2 + O2 -> 2 H2O"


def test_chemistry_balance_route_accepts_equilibrium_arrows():
    sol = solve_problem("balance N2 + H2 ⇌ NH3", client=NullClient())
    assert sol.method == "chemistry"
    assert sol.final_answer == "N2 + 3 H2 -> 2 NH3"


def test_physics_constant_route():
    sol = solve_problem("what is the speed of light", client=NullClient())
    assert sol.method == "physics"
    assert "299792458" in sol.final_answer


def test_units_conversion_route():
    sol = solve_problem("convert 60 mph to m/s", client=NullClient())
    assert sol.method == "units"
    assert "26.8224" in sol.final_answer


def test_units_conversion_route_accepts_scientific_notation():
    sol = solve_problem("convert 1e3 m to km", client=NullClient())
    assert sol.method == "units"
    assert sol.final_answer == "1 km"


def test_unsolvable_offline_is_honest():
    sol = solve_problem("Discuss the causes of the French Revolution.", client=NullClient())
    assert sol.method == "none"
    assert sol.confidence == 0.0
    assert sol.final_answer == ""
    assert "cannot be solved offline" in sol.steps[0].description


def test_forced_subject_skips_other_solvers():
    sol = solve_problem("molar mass of H2O", subject="math", client=NullClient())
    assert sol.method == "none"


def test_llm_fallback_without_a_final_answer_abstains(fake_client):
    response = json.dumps({"steps": [{"description": "Think", "result": "done"}]})
    sol = solve_problem("Explain entropy in one sentence.", client=fake_client(response))
    assert sol.method == "none" and sol.confidence == 0.0


@_needs_sympy
def test_derivative_honours_with_respect_to():
    squared = solve_problem("derivative of x^2 with respect to x", client=NullClient())
    mixed = solve_problem("derivative of x*y with respect to y", client=NullClient())
    assert squared.method == "symbolic" and squared.final_answer == "2*x"
    assert mixed.method == "symbolic" and mixed.final_answer == "x"


@_needs_sympy
def test_solution_to_markdown_renders_steps_and_answer():
    md = solution_to_markdown(solve_problem("solve 2*x = 8 for x", client=NullClient()))
    assert "**Problem:**" in md
    assert "**Answer:** x = 4" in md
    assert "Method: computed symbolically" in md


def test_solve_returns_worked_solution_type():
    assert isinstance(solve_problem("molar mass of O2", client=NullClient()), WorkedSolution)


@_needs_sympy
@pytest.mark.parametrize(
    ("problem", "answer"),
    [
        # Phrasing-agnostic variants of the arithmetic/limit classes: the
        # handlers capture numbers and relations, not one dataset sentence.
        ("Find 20% of 350.", "70.0"),
        ("What is 12.5 percent of 480?", "60.0"),
        ("Add up all the integers from 1 to 50.", "1275"),
        ("What is the total of the first 75 counting numbers?", "2850"),
        ("Express 5/16 as a decimal.", "0.3125"),
        ("What do you get when you divide 9 by 8?", "1.125"),
        ("Compute the limit of (x^2 - 1)/(x - 1) as x goes to 1.", "2"),
        ("What value does sin(3x)/x approach as x tends to 0?", "3"),
        (
            "The perimeter of a rectangle is 48 cm. Its longer side is double "
            "the shorter side. Work out the area in square centimetres.",
            "128.0",
        ),
        (
            "A rectangular field has a perimeter of 90 metres, and its length "
            "is three times its width. Find its area.",
            "379.6875",
        ),
        (
            "The width of a rectangle is half its length. The perimeter is 60 "
            "cm. What is the area?",
            "200.0",
        ),
        ("What is the derivative of 4x^3 with respect to x?", "12*x**2"),
        ("Find the antiderivative of 6*x^2.", "2*x**3 + C"),
        ("What are the roots of x^2 - 10x + 21?", "x = 3, x = 7"),
        ("Reduce (x^2 - 9)/(x + 3) to its simplest form.", "x - 3"),
        ("Work out 25 * 4 - 30.", "70"),
        ("Multiply out (x + 2)(x + 3)", "x**2 + 5*x + 6"),
        ("solve 2x + y = 10 and x - y = 2", "x = 4, y = 2"),
        ("solve x + y = 2 and 2x + 2y = 4", "x = 2 - y"),
        ("solve x^2 = 1 and y = 2", "x = -1, y = 2; x = 1, y = 2"),
        ("2x + 3 = 7", "x = 2"),
        ("What is the derivative of x^2 with respect to x?", "2*x"),
        ("If f(x) = 3x^2 + 2x, what is f'(x)?", "6*x + 2"),
        ("Evaluate the limit of sin(x)/x as x approaches 0", "1"),
    ],
)
def test_extended_symbolic_notation(problem, answer):
    solution = solve_problem(problem, client=NullClient())
    assert solution.method == "symbolic"
    assert solution.final_answer == answer


@_needs_sympy
def test_rectangle_handler_refuses_to_guess_a_perimeter_question():
    # The area handler must not fire when the problem asks for the perimeter:
    # that is a different class, and answering it would be confidently wrong.
    solution = solve_problem(
        "A rectangle has an area of 72 square cm and its length is twice its "
        "width. Find its perimeter.",
        client=NullClient(),
    )
    assert solution.method == "none"
