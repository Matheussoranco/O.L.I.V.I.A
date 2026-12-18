
from __future__ import annotations


class OliviaError(Exception):
    pass


class SolverParseError(OliviaError):

    def __init__(self, message: str, *, expression: str = "") -> None:
        super().__init__(message)
        self.expression = expression
