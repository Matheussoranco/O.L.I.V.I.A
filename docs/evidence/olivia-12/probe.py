
import sys

from olivia.llm.client import NullClient
from olivia.study.solver import solve_problem

PROBES = [
    "the system 2x + y = 10 and x - y = 2",
    "solve 2x + y = 10, x - y = 2",
    "x^2 - 5x + 6 = 0",
    "2*x + 3 = 7",
    "solve 2x + y = 10; x - y = 2",
    "solve for x and y: 2x + y = 10, x - y = 2",
    "solve x + y + z = 6, 2x - y + z = 3, x + 2y - z = 2",
    "x² − 5x + 6 = 0",
    "2×x + 3 = 7",
    "solve x1 + x2 = 3 and x1 - x2 = 1",
    "solve v = u + a*t for t",
    "the value 2x = 4",
    "solve x + 1 = x + 1",
    "solve 3j = 6",
    "solve 0x + y = 1 and x + 0y = 2",
    "balance H2 + O2 = H2O",
    "If f(x) = 3x^2 + 2x, what is f'(x)?",
]

for problem in sys.argv[1:] or PROBES:
    solution = solve_problem(problem, client=NullClient())
    print(f"{problem!r:55} -> {solution.method:9} {solution.final_answer!r}")
