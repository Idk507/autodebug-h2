"""Deterministic prototype of a harness-sensitive code repair agent.

This is not an LLM. It deliberately supports two narrow bug patterns so the
harness-improvement mechanics are repeatable without API keys.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass


class UnsupportedBug(ValueError):
    """Raised when the fixture does not match a supported repair pattern."""


@dataclass(frozen=True)
class Repair:
    """Represent a proposed source change and its explanation."""
    source: str
    explanation: str
    changed: bool


def repair_source(source: str, *, enable_edge_cases: bool) -> Repair:
    """Repair known average and signed-sum examples only when enabled.

    The AST check prevents editing an unrelated piece of source. This is a
    teaching prototype, not a general automated code-repair system.
    """
    try:
        module = ast.parse(source)
    except SyntaxError as exc:
        raise UnsupportedBug(f"Input Python syntax is invalid: {exc}") from exc
    functions = [node for node in module.body if isinstance(node, ast.FunctionDef)]
    if len(functions) != 1:
        raise UnsupportedBug("Expected exactly one top-level function")
    fn = functions[0]
    if fn.name not in {"calculate_average", "signed_total"}:
        raise UnsupportedBug(f"Unsupported function: {fn.name}")
    if not enable_edge_cases:
        return Repair(source, "Baseline harness did not diagnose the edge case", False)
    if fn.name == "calculate_average":
        if not (len(fn.body) == 2 and isinstance(fn.body[-1], ast.Return)):
            raise UnsupportedBug("Average fixture has unexpected structure")
        last = fn.body[-1]
        expr = ast.unparse(last.value) if last.value is not None else ""
        if expr != "sum(numbers) / len(numbers)":
            raise UnsupportedBug("Average fixture is not the expected faulty expression")
        lines = source.splitlines(keepends=True)
        insert = "    if not numbers:\n        return 0.0\n"
        # The return must be on one line in our controlled fixture.
        if last.lineno != last.end_lineno:
            raise UnsupportedBug("Multiline expression is not supported")
        lines.insert(last.lineno - 1, insert)
        return Repair("".join(lines), "Guarded division for empty input", True)
    # Match a single return generator with a positive-only predicate.
    if len(fn.body) != 2 or not isinstance(fn.body[-1], ast.Return):
        raise UnsupportedBug("Signed-total fixture has unexpected structure")
    last = fn.body[-1]
    expr = ast.unparse(last.value) if last.value is not None else ""
    if expr != "sum((x for x in numbers if x > 0))":
        raise UnsupportedBug("Signed-total fixture does not match expected filter")
    if last.lineno != last.end_lineno:
        raise UnsupportedBug("Multiline expression is not supported")
    lines = source.splitlines(keepends=True)
    lines[last.lineno - 1] = "    return sum(numbers)\n"
    return Repair("".join(lines), "Included both positive and negative values", True)
