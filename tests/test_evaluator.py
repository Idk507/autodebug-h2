"""Tests for repair and evaluator behavior."""
from pathlib import Path
import pytest
from autodebug.agent import UnsupportedBug, repair_source
from autodebug.evaluator import evaluate_task
from autodebug.executor import run_tests

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("task_id", ["task_001", "task_002"])
def test_baseline_fails_and_refinement_passes(task_id: str) -> None:
    """Ensure both fixtures exhibit the intended correction."""
    source_dir = ROOT / "tasks" / task_id
    base = evaluate_task(source_dir, improved=False)
    fixed = evaluate_task(source_dir, improved=True)
    assert not base.candidate.passed
    assert fixed.candidate.passed
    assert fixed.repair.changed


def test_unrelated_code_is_not_changed() -> None:
    """Reject unknown source instead of guessing a patch."""
    with pytest.raises(UnsupportedBug):
        repair_source("def foo():\n    return 1\n", enable_edge_cases=True)


def test_timeout_validation() -> None:
    """Reject invalid timeouts before launching subprocesses."""
    with pytest.raises(ValueError):
        run_tests("", "", timeout=0)
