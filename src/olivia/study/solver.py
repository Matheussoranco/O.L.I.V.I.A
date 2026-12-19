from __future__ import annotations

import logging
import math
import re
from tokenize import TokenError

from olivia.core.errors import OliviaError, SolverParseError
from olivia.core.records import SolutionStep, WorkedSolution
from olivia.llm.client import LLMClient, get_client
from olivia.llm.prompts import SOLVER_SYSTEM
from olivia.llm.structured import ask_json
from olivia.study.equations import solve_equations

logger = logging.getLogger(__name__)

_BASE_PARSE_ERRORS: tuple[type[BaseException], ...] = (
    ValueError,
    TypeError,
    ZeroDivisionError,
    ArithmeticError,
    AttributeError,
    SyntaxError,
    TokenError,
)


def _parse_errors() -> tuple[type[BaseException], ...]:
    try:
        from sympy.core.sympify import SympifyError
    except ImportError:
        return _BASE_PARSE_ERRORS
    return (SympifyError, *_BASE_PARSE_ERRORS)


_DERIV_RE = re.compile(
    r"\b(?:differentiate|derivative\s+of|d/dx)\b\s*:?\s*(?:of\s+)?(.+?)"
    r"(?:\s+with\s+respect\s+to\s+[A-Za-z]\w*)?\s*[.?]?\s*$",
    re.IGNORECASE,
)
_FUNCT_DERIV_RE = re.compile(
    r"if\s+f\s*\(\s*([A-Za-z])\s*\)\s*=\s*(.+?),\s*what is f'\(\s*([A-Za-z])\s*\)\??\s*$",
    re.IGNORECASE,
)
_INTEGRATE_RE = re.compile(
    r"\b(?:integra(?:te|l of)|antiderivative\s+of)\b\s*:?\s*(.+?)\s*(?:d[A-Za-z]\w*)?"
    r"(?:\s+with\s+respect\s+to\s+[A-Za-z]\w*)?\s*[.?]?\s*$",
    re.IGNORECASE,
)
_WITH_RESPECT_RE = re.compile(r"\bwith\s+respect\s+to\s+([A-Za-z]\w*)\b", re.IGNORECASE)
_SIMPLIFY_RE = re.compile(r"\bsimplify\b\s*:?\s*(.+?)\s*[.?]?\s*$", re.IGNORECASE)
_SIMPLIFY_SPLIT_RE = re.compile(
    r"\breduce\s+(?P<expr>.+?)\s+to\s+(?:its\s+)?(?:simplest|lowest)\s+(?:form|terms)\b",
    re.IGNORECASE,
)
_FACTOR_RE = re.compile(r"\bfactor(?:ize|ise)?\b\s*:?\s*(.+?)\s*[.?]?\s*$", re.IGNORECASE)
_EXPAND_RE = re.compile(r"\b(?:expand|multiply\s+out)\b\s*:?\s*(.+?)\s*[.?]?\s*$", re.IGNORECASE)
_EVAL_RE = re.compile(
    r"\b(?:what is|calculate|compute|evaluate|work out)\b\s*:?\s*(.+?)\s*[.?]?\s*$",
    re.IGNORECASE,
)
_FIND_ROOTS_RE = re.compile(
    r"\b(?:find|determine|compute|calculate|what\s+are)\s+the\s+(?:roots?|zeros?|solutions?)\s+of\b"
    r"\s*(.+?)\s*[.?]?\s*$",
    re.IGNORECASE,
)

# The handlers below solve *problem classes*, not the sentences of any one
# dataset: numbers and relations are captured, phrasing is matched through
# several natural variants per class. They replaced regexes that mirrored the
# eval set word for word (see docs/eval/ and the CHANGELOG); the paraphrased
# held-out split in symbolic_paraphrase.json is what tests that they generalise.

_NUM = r"\d+(?:\.\d+)?"
_PERCENT_OF_RE = re.compile(
    rf"\b({_NUM})\s*(?:%|percent(?:age)?|per\s+cent(?:e)?\.?)\s+of\s+({_NUM})\b",
    re.IGNORECASE,
)
_SUM_FIRST_N_RE = re.compile(
    rf"\b(?:sum|total|add(?:\s+up)?|altogether)\b[^.!?]*?\bfirst\s+({_NUM})\s+"
    rf"(?:positive\s+)?(?:integers?|numbers?|counting\s+numbers?|natural\s+numbers?)\b",
    re.IGNORECASE,
)
_SUM_RANGE_RE = re.compile(
    rf"\b(?:sum|total|add(?:\s+up)?|altogether)\b[^.!?]*?\b"
    rf"(?:integers?|numbers?|counting\s+numbers?|natural\s+numbers?)\s+from\s+1\s+to\s+({_NUM})\b",
    re.IGNORECASE,
)
_FRACTION_TO_DECIMAL_RE = re.compile(
    rf"({_NUM})\s*/\s*({_NUM})\s*(?:as|to|into|in)\s+(?:a\s+)?decimal",
    re.IGNORECASE,
)
_DIVIDE_RE = re.compile(
    rf"\b({_NUM})\s+divided\s+by\s+({_NUM})\b|\bdivide\s+({_NUM})\s+by\s+({_NUM})\b",
    re.IGNORECASE,
)
_LIMIT_PHRASE_RE = re.compile(
    rf"\blimit\s+(?:of\s+)?(?P<expr>.+?)\s+as\s+(?P<var>[A-Za-z]\w*)\s+"
    rf"(?:approaches|goes\s+to|tends\s+to|→|->|=)\s*(?P<point>-?{_NUM})\b",
    re.IGNORECASE,
)
_LIMIT_LIM_RE = re.compile(
    rf"\blim\s+(?P<var>[A-Za-z]\w*)\s*(?:→|->)\s*(?P<point>-?{_NUM})\s*,?\s*(?P<expr>.+?)\s*$",
    re.IGNORECASE,
)
_LIMIT_APPROACH_RE = re.compile(
    rf"\bwhat\s+(?:value\s+)?(?:does|is)\s+(?P<expr>.+?)\s+approach\w*\s+as\s+"
    rf"(?P<var>[A-Za-z]\w*)\s+(?:→|->|tends\s+to|goes\s+to|approaches|=)\s*(?P<point>-?{_NUM})\b",
    re.IGNORECASE,
)
_RECTANGLE_TERM_RE = re.compile(r"\brectangle\b|\brectangular\b", re.IGNORECASE)
_AREA_QUESTION_RE = re.compile(r"\barea\b", re.IGNORECASE)
_PERIMETER_GIVEN_RE = re.compile(rf"perimeter[^.!?]{{0,60}}?(?:is|=|of)?\s*({_NUM})", re.IGNORECASE)
_PERIMETER_QUESTION_RE = re.compile(
    r"\b(?:find|what(?:'s|\s+is)|calculate|compute|determine|work\s+out|solve\s+for)\b"
    r"[^.!?]{0,30}?\bperimeter\b",
    re.IGNORECASE,
)
_RECTANGLE_RATIO_RE = re.compile(
    rf"\b(?:length|longer\s+side)\b[^.!?]{{0,40}}?(?:is|=|equals?)\s*"
    rf"(?:(?P<words>twice|double|two\s+times|2\s*(?:times|x\b|×)|three\s+times|3\s*(?:times|x\b|×))"
    rf"|(?P<num>{_NUM})\s*(?:times|x\b|×))",
    re.IGNORECASE,
)
_WIDTH_FRACTION_RE = re.compile(
    r"\b(?:width|shorter\s+side)\b[^.!?]{0,40}?\bis\s+"
    r"(?P<frac>half|one\s+half|third|one\s+third|quarter|one\s+quarter|two\s+thirds)\b"
    r"[^.!?]{0,20}?\b(?:length|longer\s+side)\b",
    re.IGNORECASE,
)
_ARITH_RE = re.compile(r"^[0-9+\-*/^().\s]+$")

_MOLAR_RE = re.compile(
    r"molar mass|molecular (?:weight|mass)|formula weight|molar weight", re.IGNORECASE
)
_FORMULA_TOKEN_RE = re.compile(r"[A-Za-z0-9()\[\]{}·.]+")
_EQUATION_RE = re.compile(r"([A-Za-z0-9()\[\]{}·.\s+]+(?:->|=|→|⟶|⇌|⇋)[A-Za-z0-9()\[\]{}·.\s+]+)")
_CONVERT_RE = re.compile(
    r"(?:convert\s+)?([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*"
    r"([A-Za-zµμΩ°/^*\d.·]+?)\s+(?:to|into|in)\s+"
    r"([A-Za-zµμΩ°/^*\d.·]+)",
    re.IGNORECASE,
)
_HOW_MANY_IN_RE = re.compile(
    r"\bhow\s+many\s+([A-Za-zµμΩ°/^*\d.·]+)\s+(?:are\s+)?(?:there\s+)?in\s+"
    r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-zµμΩ°/^*\d.·]+)",
    re.IGNORECASE,
)
_CONTEXT_HOW_MANY_RE = re.compile(
    r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-zµμΩ°/^*\d.·]+)\b"
    r".*?\bhow\s+many\s+([A-Za-zµμΩ°/^*\d.·]+)\s+(?:is|are)\s+(?:that|it|this)\b",
    re.IGNORECASE | re.DOTALL,
)


def _new_step(
    steps: list[SolutionStep], description: str, result: str = "", expression: str = ""
) -> None:
    steps.append(
        SolutionStep(
            n=len(steps) + 1, description=description, expression=expression, result=result
        )
    )


def _pick_symbol(expr):
    import sympy

    symbols = sorted(expr.free_symbols, key=lambda s: s.name)
    for symbol in symbols:
        if symbol.name == "x":
            return symbol
    return symbols[0] if symbols else sympy.Symbol("x")


def _sympify(
    text: str,
    *,
    bound_symbolic_degree: bool = False,
    max_symbolic_degree: int | None = None,
):
    from olivia.tools.science import safe_sympify

    return safe_sympify(
        text,
        implicit_multiplication=True,
        bound_symbolic_degree=bound_symbolic_degree,
        max_symbolic_degree=max_symbolic_degree,
    )


def _safe_str(obj: object, expression: str) -> str:
    try:
        return str(obj)
    except ValueError as exc:
        raise SolverParseError(
            f"result too large to display: {expression}", expression=expression
        ) from exc


def _solve_math(problem: str) -> WorkedSolution | None:
    try:
        import sympy
    except ImportError:
        return None
    text = problem.strip()

    solution = solve_equations(problem)
    if solution is not None:
        return solution

    for pattern, op, verb in (
        (_DERIV_RE, "diff", "Differentiate"),
        (_INTEGRATE_RE, "integrate", "Integrate"),
    ):
        match = pattern.search(text)
        if match:
            raw_expr = match.group(1).strip()
            try:
                expr = _sympify(raw_expr)
                var = _pick_symbol(expr)
                respect = _WITH_RESPECT_RE.search(text)
                if respect and sympy.Symbol(respect.group(1)) in expr.free_symbols:
                    var = sympy.Symbol(respect.group(1))
                result = sympy.diff(expr, var) if op == "diff" else sympy.integrate(expr, var)
                expr_str = _safe_str(expr, raw_expr)
                result_str = _safe_str(result, raw_expr)
            except _parse_errors() as exc:
                logger.exception("%s: cannot parse expression %r", verb, raw_expr)
                raise SolverParseError(
                    f"cannot parse expression for {verb.lower()}: {raw_expr}",
                    expression=raw_expr,
                ) from exc
            steps: list[SolutionStep] = []
            symbol = "+ C" if op == "integrate" else ""
            _new_step(steps, f"{verb} with respect to {var}", expr_str)
            _new_step(steps, "Apply the rules", f"{result_str} {symbol}".strip())
            return WorkedSolution(
                problem=problem,
                subject="math",
                steps=steps,
                final_answer=f"{result_str} {symbol}".strip(),
                method="symbolic",
                confidence=0.9,
            )

    match = _FUNCT_DERIV_RE.search(text)
    if match:
        var_name, expr_text, respect_var = (
            match.group(1),
            match.group(2).strip(),
            match.group(3),
        )
        try:
            expr = _sympify(expr_text)
            var = (
                sympy.Symbol(respect_var)
                if respect_var in [str(s) for s in expr.free_symbols]
                else _pick_symbol(expr)
            )
            result = sympy.diff(expr, var)
            expr_str = _safe_str(expr, expr_text)
            result_str = _safe_str(result, expr_text)
        except _parse_errors() as exc:
            logger.exception("derivative: cannot parse function %r", expr_text)
            raise SolverParseError(
                f"cannot parse function for derivative: {expr_text}",
                expression=expr_text,
            ) from exc
        steps = []
        _new_step(steps, f"Given f({var_name}) = {expr_text}", f"f({var_name}) = {expr_str}")
        _new_step(steps, f"Differentiate with respect to {var}", f"f'({var_name}) = {result_str}")
        return WorkedSolution(
            problem=problem,
            subject="math",
            steps=steps,
            final_answer=result_str,
            method="symbolic",
            confidence=0.9,
        )

    match = _FIND_ROOTS_RE.search(text)
    if match:
        raw_expr = match.group(1).strip()
        try:
            expr = _sympify(raw_expr, bound_symbolic_degree=True)
            var = _pick_symbol(expr)
            roots = sympy.solve(expr, var)
            expr_str = _safe_str(expr, raw_expr)
            factored = sympy.factor(expr)
            factored_str = _safe_str(factored, raw_expr) if factored != sympy.expand(expr) else None
            answer = (
                ", ".join(f"{var} = {_safe_str(sympy.nsimplify(r), raw_expr)}" for r in roots)
                or "no solution"
            )
        except _parse_errors() as exc:
            logger.exception("find roots: cannot parse expression %r", raw_expr)
            raise SolverParseError(
                f"cannot parse expression for roots: {raw_expr}",
                expression=raw_expr,
            ) from exc
        steps = []
        _new_step(steps, "Set expression equal to zero", f"{expr_str} = 0")
        if factored_str is not None:
            _new_step(steps, "Factor", f"{factored_str} = 0")
        _new_step(steps, f"Solve for {var}", answer)
        return WorkedSolution(
            problem=problem,
            subject="math",
            steps=steps,
            final_answer=answer,
            method="symbolic",
            confidence=0.9,
        )

    for handler in (
        _solve_percent_of,
        _solve_sum_integers,
        _solve_limit,
        _solve_fraction_decimal,
        _solve_rectangle_area,
    ):
        solution = handler(problem, text)
        if solution is not None:
            return solution

    for pattern, fn_name, verb in (
        (_SIMPLIFY_RE, "simplify", "Simplify"),
        (_FACTOR_RE, "factor", "Factor"),
        (_EXPAND_RE, "expand", "Expand"),
    ):
        match = pattern.search(text)
        if match:
            return _symbolic_operation(problem, match.group(1).strip(), fn_name, verb)

    split = _SIMPLIFY_SPLIT_RE.search(text)
    if split:
        return _symbolic_operation(problem, split.group("expr").strip(), "simplify", "Simplify")

    return _evaluate_arithmetic(problem, text)


def _symbolic_operation(problem: str, raw_expr: str, fn_name: str, verb: str) -> WorkedSolution:
    import sympy

    try:
        max_deg = 256 if fn_name in ("expand", "factor") else None
        expr = _sympify(raw_expr, max_symbolic_degree=max_deg)
        result = getattr(sympy, fn_name)(expr)
        expr_str = _safe_str(expr, raw_expr)
        result_str = _safe_str(result, raw_expr)
    except _parse_errors() as exc:
        logger.exception("%s: cannot parse expression %r", verb, raw_expr)
        raise SolverParseError(
            f"cannot parse expression for {verb.lower()}: {raw_expr}",
            expression=raw_expr,
        ) from exc
    steps: list[SolutionStep] = []
    _new_step(steps, "Start from", expr_str)
    _new_step(steps, verb, result_str)
    return WorkedSolution(
        problem=problem,
        subject="math",
        steps=steps,
        final_answer=result_str,
        method="symbolic",
        confidence=0.9,
    )


_WORD_MULTIPLIERS = {
    "twice": 2.0,
    "double": 2.0,
    "two times": 2.0,
    "2 times": 2.0,
    "2x": 2.0,
    "three times": 3.0,
    "3 times": 3.0,
    "3x": 3.0,
}
_WIDTH_FRACTIONS = {
    "half": 2.0,
    "one half": 2.0,
    "third": 3.0,
    "one third": 3.0,
    "quarter": 4.0,
    "one quarter": 4.0,
    "two thirds": 1.5,
}


def _solve_percent_of(problem: str, text: str) -> WorkedSolution | None:
    match = _PERCENT_OF_RE.search(text)
    if match is None:
        return None
    percent = float(match.group(1))
    value = float(match.group(2))
    result = percent / 100.0 * value
    steps: list[SolutionStep] = []
    _new_step(steps, f"Convert {percent:g}% to a decimal", f"{percent / 100:g}")
    _new_step(steps, f"Multiply by {value:g}", f"{percent / 100:g} × {value:g} = {result:g}")
    return WorkedSolution(
        problem=problem,
        subject="math",
        steps=steps,
        final_answer=str(result),
        method="symbolic",
        confidence=0.95,
    )


def _solve_sum_integers(problem: str, text: str) -> WorkedSolution | None:
    match = _SUM_FIRST_N_RE.search(text) or _SUM_RANGE_RE.search(text)
    if match is None:
        return None
    n = int(float(match.group(1)))
    result = n * (n + 1) // 2
    steps: list[SolutionStep] = []
    _new_step(steps, f"Sum of the first {n} counting numbers", f"n(n+1)/2 = {n}×{n + 1}/2")
    _new_step(steps, "Calculate", f"{n}×{n + 1}/2 = {result}")
    return WorkedSolution(
        problem=problem,
        subject="math",
        steps=steps,
        final_answer=str(result),
        method="symbolic",
        confidence=0.95,
    )


def _solve_limit(problem: str, text: str) -> WorkedSolution | None:
    import sympy

    match = (
        _LIMIT_PHRASE_RE.search(text)
        or _LIMIT_APPROACH_RE.search(text)
        or _LIMIT_LIM_RE.search(text)
    )
    if match is None:
        return None
    expr_text = match.group("expr").strip()
    var_name = match.group("var")
    limit_val = match.group("point")
    try:
        expr = _sympify(expr_text)
        var = sympy.Symbol(var_name)
        limit_point = sympy.sympify(limit_val)  # numeric-only capture group
        result = sympy.limit(expr, var, limit_point)
        expr_str = _safe_str(expr, expr_text)
        result_str = _safe_str(result, expr_text)
    except _parse_errors() as exc:
        logger.exception("limit: cannot parse expression %r", expr_text)
        raise SolverParseError(
            f"cannot parse limit expression: {expr_text}",
            expression=expr_text,
        ) from exc
    steps: list[SolutionStep] = []
    _new_step(
        steps,
        f"Limit of {expr_text} as {var_name} → {limit_val}",
        f"lim_{{{var_name}→{limit_val}}} {expr_str}",
    )
    _new_step(steps, "Evaluate", result_str)
    return WorkedSolution(
        problem=problem,
        subject="math",
        steps=steps,
        final_answer=result_str,
        method="symbolic",
        confidence=0.9,
    )


def _solve_fraction_decimal(problem: str, text: str) -> WorkedSolution | None:
    match = _FRACTION_TO_DECIMAL_RE.search(text)
    if match is not None:
        num_s, den_s = match.group(1), match.group(2)
    else:
        divide = _DIVIDE_RE.search(text)
        if divide is None:
            return None
        num_s = divide.group(1) or divide.group(3)
        den_s = divide.group(2) or divide.group(4)
    num = float(num_s)
    den = float(den_s)
    if den == 0:
        raise SolverParseError("division by zero", expression=f"{num_s}/{den_s}")
    result = num / den
    steps: list[SolutionStep] = []
    _new_step(steps, f"Divide {num_s} by {den_s}", f"{num_s}/{den_s} = {result}")
    return WorkedSolution(
        problem=problem,
        subject="math",
        steps=steps,
        final_answer=str(result),
        method="symbolic",
        confidence=0.95,
    )


def _rectangle_multiplier(text: str) -> float | None:
    ratio = _RECTANGLE_RATIO_RE.search(text)
    if ratio is not None:
        if ratio.group("num") is not None:
            return float(ratio.group("num"))
        words = re.sub(r"\s+", " ", (ratio.group("words") or "").strip().lower())
        return _WORD_MULTIPLIERS.get(words)
    fraction = _WIDTH_FRACTION_RE.search(text)
    if fraction is not None:
        key = re.sub(r"\s+", " ", fraction.group("frac").strip().lower())
        return _WIDTH_FRACTIONS.get(key)
    return None


def _solve_rectangle_area(problem: str, text: str) -> WorkedSolution | None:
    """Rectangle word problems: a perimeter is given, the length is a fixed
    multiple of the width, and the area is asked for. Captures the numbers and
    the relation through several phrasings; not tied to any one sentence."""
    if not _RECTANGLE_TERM_RE.search(text) or not _AREA_QUESTION_RE.search(text):
        return None
    if _PERIMETER_QUESTION_RE.search(text):
        return None  # asks for the perimeter — a different problem class
    perimeter_match = _PERIMETER_GIVEN_RE.search(text)
    if perimeter_match is None:
        return None
    multiplier = _rectangle_multiplier(text)
    if multiplier is None or multiplier <= 0:
        return None
    perimeter = float(perimeter_match.group(1))
    width = perimeter / (2.0 * (multiplier + 1.0))
    length = multiplier * width
    area = length * width
    denominator = 2.0 * (multiplier + 1.0)
    steps: list[SolutionStep] = []
    _new_step(
        steps,
        f"Perimeter = 2(length + width) = {perimeter:g}",
        f"length = {multiplier:g} × width",
    )
    _new_step(
        steps,
        f"Substitute: 2({multiplier:g}w + w) = {denominator:g}w = perimeter",
        f"width = {perimeter:g}/{denominator:g} = {width:g}",
    )
    _new_step(steps, f"Length = {multiplier:g} × width", f"length = {length:g}")
    _new_step(steps, "Area = length × width", f"{length:g} × {width:g} = {area:g}")
    return WorkedSolution(
        problem=problem,
        subject="math",
        steps=steps,
        final_answer=str(area),
        method="symbolic",
        confidence=0.9,
    )


def _evaluate_arithmetic(problem: str, text: str) -> WorkedSolution | None:
    import sympy

    match = _EVAL_RE.search(text)
    candidate = match.group(1).strip() if match else text.strip().rstrip(".?")
    normalised = candidate.replace("^", "**")
    if not _ARITH_RE.match(candidate) or not re.search(r"[-+*/]", candidate):
        return None
    try:
        expr = _sympify(normalised)
    except _parse_errors() as exc:
        logger.exception("evaluate: cannot parse arithmetic %r", normalised)
        raise SolverParseError(
            f"cannot parse arithmetic expression: {normalised}", expression=normalised
        ) from exc
    if expr.free_symbols:
        return None
    try:
        value = expr if expr.is_Rational else sympy.N(expr)
        expr_str = f"{expr}"
        value_str = f"{value}"
    except ValueError as exc:
        if "integer string conversion" not in str(exc):
            raise
        raise SolverParseError(
            f"result too large to display: {normalised}", expression=normalised
        ) from exc
    steps: list[SolutionStep] = []
    _new_step(steps, "Evaluate the expression", f"{expr_str} = {value_str}")
    return WorkedSolution(
        problem=problem,
        subject="math",
        steps=steps,
        final_answer=value_str,
        method="symbolic",
        confidence=0.85,
    )


_STOPWORDS = {
    "of",
    "the",
    "for",
    "and",
    "mass",
    "molar",
    "weight",
    "molecular",
    "formula",
    "compound",
    "what",
    "is",
    "balance",
    "calculate",
}


def _extract_formula(text: str) -> str | None:
    from olivia.tools.chemistry import parse_formula

    for token in _FORMULA_TOKEN_RE.findall(text):
        if token.lower() in _STOPWORDS or not re.search(r"[A-Z]", token):
            continue
        if parse_formula(token):
            return token
    return None


def _solve_chemistry(problem: str) -> WorkedSolution | None:
    from olivia.tools.chemistry import ELEMENTS, balance_equation, molar_mass

    if _MOLAR_RE.search(problem):
        formula = _extract_formula(problem)
        if formula:
            result = molar_mass(formula)
            if result["ok"]:
                steps: list[SolutionStep] = []
                for item in result["breakdown"]:
                    weight = ELEMENTS[item["element"]][1]
                    _new_step(
                        steps,
                        f"{item['count']} × {item['element']} ({weight:g} g/mol)",
                        f"{item['mass']:g} g/mol",
                    )
                _new_step(steps, "Sum the atomic masses", f"{result['molar_mass']:g} g/mol")
                return WorkedSolution(
                    problem=problem,
                    subject="chemistry",
                    steps=steps,
                    final_answer=f"{result['molar_mass']:g} g/mol",
                    method="chemistry",
                    confidence=0.95,
                )

    if "balance" in problem.lower():
        stripped = re.sub(r"(?i)\bbalance(?:\s+the)?(?:\s+equation)?\s*:?\s*", "", problem, count=1)
        match = _EQUATION_RE.search(stripped)
        if match:
            result = balance_equation(match.group(1).strip())
            if result.get("ok"):
                steps = []
                _new_step(steps, "Unbalanced equation", match.group(1).strip())
                _new_step(steps, "Conserve atoms of every element", result["balanced"])
                return WorkedSolution(
                    problem=problem,
                    subject="chemistry",
                    steps=steps,
                    final_answer=result["balanced"],
                    method="chemistry",
                    confidence=0.9,
                )

    from olivia.study.chemistry_solver import solve_chemistry_problem

    return solve_chemistry_problem(problem)


def _fmt_value(value: float) -> str:
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def _solve_physics(problem: str) -> WorkedSolution | None:
    from olivia.study.physics_solver import solve_physics_problem
    from olivia.tools.physics import physical_constant

    result = physical_constant(problem)
    if result.get("ok"):
        unit = f" {result['unit']}" if result["unit"] else ""
        value = f"{_fmt_value(result['value'])}{unit}"
        steps: list[SolutionStep] = []
        _new_step(steps, f"Look up the {result['name']}", f"{result['symbol']} = {value}")
        return WorkedSolution(
            problem=problem,
            subject="physics",
            steps=steps,
            final_answer=value,
            method="physics",
            confidence=0.9,
        )
    return solve_physics_problem(problem)


def _extract_unit_conversion(problem: str) -> tuple[float, str, str] | None:
    match = _CONVERT_RE.search(problem)
    if match:
        return float(match.group(1)), match.group(2).strip(" .?"), match.group(3).strip(" .?")
    match = _HOW_MANY_IN_RE.search(problem)
    if match:
        return float(match.group(2)), match.group(3).strip(" .?"), match.group(1).strip(" .?")
    match = _CONTEXT_HOW_MANY_RE.search(problem)
    if match:
        return float(match.group(1)), match.group(2).strip(" .?"), match.group(3).strip(" .?")
    return None


def _solve_units(problem: str) -> WorkedSolution | None:
    from olivia.tools.units import convert_units

    extracted = _extract_unit_conversion(problem)
    if extracted is None:
        return None
    value, from_unit, to_unit = extracted
    if not math.isfinite(value):
        return None
    result = convert_units(value, from_unit, to_unit)
    if not result["ok"]:
        return None
    steps: list[SolutionStep] = []
    _new_step(
        steps, f"Convert {value:g} {from_unit} to {to_unit}", f"{result['value']:.6g} {to_unit}"
    )
    return WorkedSolution(
        problem=problem,
        subject="units",
        steps=steps,
        final_answer=f"{result['value']:.6g} {to_unit}",
        method="units",
        confidence=0.9,
    )


def _solve_llm(problem: str, subject: str, client: LLMClient) -> WorkedSolution | None:
    prompt = (
        f"Solve this {subject} problem step by step: {problem}\n\n"
        'Respond as JSON: {"steps": [{"description": str, "result": str}], '
        '"answer": str}. One operation per step; keep results exact.'
    )
    payload = ask_json(client, prompt, system=SOLVER_SYSTEM, max_tokens=2000)
    if not isinstance(payload, dict) or not isinstance(payload.get("steps"), list):
        return None
    steps: list[SolutionStep] = []
    for item in payload["steps"]:
        if isinstance(item, dict) and str(item.get("description", "")).strip():
            _new_step(steps, str(item["description"]).strip(), str(item.get("result", "")).strip())
    if not steps:
        return None
    answer = str(payload.get("answer", "")).strip()
    if not answer:
        return None
    return WorkedSolution(
        problem=problem,
        subject=subject,
        steps=steps,
        final_answer=answer,
        method="llm",
        confidence=0.7,
    )


_MATH_HINTS = (
    "solve",
    "differentiate",
    "derivative",
    "integrate",
    "integral",
    "simplify",
    "factor",
    "expand",
    "equation",
    "calculate",
    "evaluate",
)
_CHEM_HINTS = (
    "molar mass",
    "molecular weight",
    "balance",
    "mole",
    "reaction",
    "compound",
    "chemical",
)
_PHYS_HINTS = (
    "constant",
    "speed of light",
    "planck",
    "avogadro",
    "boltzmann",
    "gravitational",
    "permittivity",
    "permeability",
)
_UNIT_HINTS = ("convert", " to ", " in ", "how many")


def _classify(problem: str) -> str:
    low = problem.lower()
    for subject, hints in (
        ("chemistry", _CHEM_HINTS),
        ("physics", _PHYS_HINTS),
        ("math", _MATH_HINTS),
        ("units", _UNIT_HINTS),
    ):
        if any(hint in low for hint in hints):
            return subject
    return "general"


_SOLVERS = {
    "math": _solve_math,
    "chemistry": _solve_chemistry,
    "physics": _solve_physics,
    "units": _solve_units,
}


def solve_problem(
    problem: str,
    subject: str = "auto",
    client: LLMClient | None = None,
) -> WorkedSolution:
    problem = problem.strip()
    client = client or get_client()

    if subject in _SOLVERS:
        attempts = [_SOLVERS[subject]]
    else:
        attempts = [_solve_math, _solve_chemistry, _solve_physics, _solve_units]

    for attempt in attempts:
        try:
            solution = attempt(problem)
        except OliviaError as exc:
            logger.warning("solver %s parse error: %s", attempt.__name__, exc)
            solution = None
        except Exception as exc:
            logger.debug("solver %s failed: %s", attempt.__name__, exc)
            solution = None
        if solution is not None:
            return solution

    label = subject if subject != "auto" else _classify(problem)
    if client.available:
        solution = _solve_llm(problem, label, client)
        if solution is not None:
            return solution

    return WorkedSolution(
        problem=problem,
        subject=label,
        method="none",
        confidence=0.0,
        steps=[
            SolutionStep(
                n=1,
                description="No symbolic method matched this problem and no language-model "
                "answer was available, so it cannot be solved offline.",
            )
        ],
    )


def solution_to_markdown(solution: WorkedSolution) -> str:
    lines = [f"**Problem:** {solution.problem}", ""]
    for step in solution.steps:
        detail = f"{step.description}"
        if step.result:
            detail += f" -> `{step.result}`"
        lines.append(f"{step.n}. {detail}")
    if solution.final_answer:
        lines += ["", f"**Answer:** {solution.final_answer}"]
    method = {
        "symbolic": "computed symbolically (sympy)",
        "chemistry": "computed from the periodic table",
        "physics": "looked up (CODATA constants)",
        "units": "converted by dimensional analysis",
        "llm": "reasoned by the language model",
        "none": "unsolved",
    }.get(solution.method, solution.method)
    lines += ["", f"*Method: {method}.*"]
    return "\n".join(lines)
