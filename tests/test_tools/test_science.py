from __future__ import annotations

import pytest

from olivia.tools import science


def test_python_exec_ok():
    out = science.python_exec("print(2 + 2)")
    assert out["ok"] and out["stdout"].strip() == "4"


def test_python_exec_error():
    out = science.python_exec("raise ValueError('boom')")
    assert not out["ok"] and "boom" in out["stderr"]
    assert "AttributeError" not in out["stderr"]
    assert out["stderr"].strip().endswith("ValueError: boom")


def test_python_exec_timeout():
    out = science.python_exec("while True: pass", timeout=1.0)
    assert not out["ok"] and "timeout" in out["stderr"]


@pytest.mark.parametrize(
    "code",
    [
        'x = "_" + "_"\nprint(x)',
        'x = "".join(["_", "_"])\nprint(x)',
        'x = "%s%s" % ("_", "_")\nprint(x)',
        # Single quotes nested in the f-string: the double-quote-nested form
        # is PEP 701 syntax that only parses on Python 3.12+, and CI gates 3.10.
        "x = f\"{'_'}{'_'}\"\nprint(x)",
        'x = "{a}{a}".format(a="_")\nprint(x)',
        'x = ("_" + "_") * 1\nprint(x)',
    ],
)
def test_dunder_strings_are_blocked_even_via_concatenation(code):
    # The policy constant-folds literal string expressions, so building "__"
    # out of fragments is caught before execution, not just the literal form.
    out = science.python_exec(code)
    assert not out["ok"]
    assert "execution blocked" in out["stderr"]
    assert "dunder" in out["stderr"]


def test_calls_missing_from_the_restricted_runtime_are_blocked_in_the_ast():
    # chr/format are not provided by the sandboxed runtime; the AST policy
    # blocks them too so the two layers stay consistent.
    for code in ("print(chr(95))", "print(format(95, 'c'))"):
        out = science.python_exec(code)
        assert not out["ok"] and "execution blocked" in out["stderr"]


def test_ordinary_string_building_still_runs():
    out = science.python_exec('names = ["a", "b"]\nprint("-".join(names))')
    assert out["ok"] and out["stdout"].strip() == "a-b"


def test_symbolic_math_or_honest_error():
    result = science.symbolic_math("(x**2 - 4)", "solve")
    try:
        import sympy  # noqa: F401

        assert "2" in result and not result.startswith("error:")
    except ImportError:
        assert result.startswith("error: sympy not installed")


def test_symbolic_math_rejects_unknown_operation():
    assert science.symbolic_math("x", "hack").startswith("error: unknown operation")


def test_symbolic_math_parses_implicit_multiplication_and_falls_back_to_real_symbols():
    pytest.importorskip("sympy")
    assert science.symbolic_math("2x + 3", "solve") == "[-3/2]"
    assert science.symbolic_math("z**2 - 9", "solve", variable="x") == "[-3, 3]"


def test_safe_sympify_does_not_execute_sympy_meta_functions(tmp_path):
    pytest.importorskip("sympy")
    secret = tmp_path / "secret.txt"
    secret.write_text("do not read", encoding="utf-8")
    expression = f"sympify(\"open('{secret.as_posix()}').read()\")"
    with pytest.raises(ValueError):
        science.safe_sympify(expression)
    with pytest.raises(ValueError):
        science.safe_sympify(f"S(\"open('{secret.as_posix()}').read()\")")


def test_stats_summary():
    summary = science.stats_summary([1.0, 2.0, 3.0, 4.0])
    assert summary["n"] == 4 and summary["mean"] == 2.5 and "stdev" in summary
    assert science.stats_summary([]) == {"n": 0}


def test_welch_ttest_separated_vs_identical():
    a = [10.0, 11.0, 9.5, 10.5, 10.2, 9.8]
    b = [2.0, 2.5, 1.8, 2.2, 2.1, 1.9]
    separated = science.welch_ttest(a, b)
    assert separated["p_value"] < 0.001 and separated["cohens_d"] > 2

    identical = science.welch_ttest(a, list(a))
    assert identical["p_value"] > 0.9 and abs(identical["t"]) < 1e-9


def test_required_sample_size_known_value():
    assert science.required_sample_size(0.5) == 63
    assert science.required_sample_size(0) == 0


def test_required_sample_size_rejects_non_finite_or_invalid_parameters():
    assert science.required_sample_size(float("nan")) == 0
    assert science.required_sample_size(float("inf")) == 0
    with pytest.raises(ValueError):
        science.required_sample_size(0.5, alpha=1.5)
    with pytest.raises(ValueError):
        science.required_sample_size(0.5, power=0)


def test_register_tools():
    from olivia.tools.registry import ToolRegistry

    registry = ToolRegistry()
    science.register_tools(registry)
    assert {"python_exec", "symbolic_math", "stats_test", "sample_size"} <= set(registry.names())
