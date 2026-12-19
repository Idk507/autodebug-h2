"""Read fixtures and evaluate a proposed repair without mutating source tasks."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from .agent import Repair, repair_source
from .executor import Execution, run_tests


@dataclass(frozen=True)
class Evaluation:
    """Original and candidate test outcomes."""
    task: str
    original: Execution
    candidate: Execution
    repair: Repair


def evaluate_task(task_dir: Path, *, improved: bool) -> Evaluation:
    """Evaluate a trusted fixture against either the base or enhanced harness."""
    src_path = task_dir / "buggy.py"
    test_path = task_dir / "test_buggy.py"
    try:
        source = src_path.read_text(encoding="utf-8")
        tests = test_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Task must include buggy.py and test_buggy.py: {task_dir}") from exc
    original = run_tests(source, tests)
    patch = repair_source(source, enable_edge_cases=improved)
    result = run_tests(patch.source, tests)
    return Evaluation(task_dir.name, original, result, patch)
