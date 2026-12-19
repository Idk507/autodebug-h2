"""Windows reliability checks for the deterministic Harness² integration."""
from __future__ import annotations

import json
import multiprocessing
import tempfile
from pathlib import Path

import pytest

from autodebug import executor
from autodebug.harness_adapter import build_adapter, run_harness2
from harness2.core.schedule import TaskResult, _write_summary


ROOT = Path(__file__).resolve().parents[1]


def _write_summary_worker(summary: str, mode: str, barrier) -> None:
    """Contend on Harness²'s real summary lock from an independent process."""
    path = Path(summary)
    barrier.wait(timeout=20)
    for revision in range(5):
        result = TaskResult(task_id="parallel-task", domain="d", k=1)
        result.inputs = "stable-inputs"
        result.status = "ok"
        result.modes[mode] = {"ok": True, "revision": revision}
        result.selections[mode] = {"ok": True, "chosen_label": f"{mode}{revision}"}
        _write_summary(path, result)


def test_concurrent_summary_writes_merge_without_corruption(tmp_path: Path) -> None:
    summary = tmp_path / "summary.json"
    modes = ("agg", "seq", "first", "second")
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(len(modes))
    processes = [
        context.Process(target=_write_summary_worker, args=(str(summary), mode, barrier))
        for mode in modes
    ]
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=30)
        assert not [process.name for process in processes if process.is_alive()]
        assert [process.exitcode for process in processes] == [0] * len(processes)
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)

    record = json.loads(summary.read_text(encoding="utf-8"))
    assert set(record["modes"]) == set(modes)
    assert set(record["selections"]) == set(modes)
    assert record["status"] == "ok"


def test_repeated_domain_run_resumes_and_restores_experience(tmp_path: Path) -> None:
    first = run_harness2(ROOT, tmp_path, k=1)
    executions = list((tmp_path / "executions").iterdir())
    assert first["done"] == 1
    assert len(executions) == 4

    second = run_harness2(ROOT, tmp_path, k=1)
    assert second["done"] == 1
    assert second["failed"] == 0
    assert second["tasks"][0]["status"] == "skipped"
    assert len(list((tmp_path / "executions").iterdir())) == 4
    experiences = list((tmp_path / "library").rglob("EXPERIENCE.md"))
    assert len(experiences) == 1


def test_adapter_timeout_removes_partial_run_directory(tmp_path: Path) -> None:
    adapter = build_adapter(ROOT, tmp_path)
    script = adapter.base_harness() / "scripts" / "summarize.py"
    script.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    run_dir = tmp_path / "executions" / "timeout-run"

    with pytest.raises(RuntimeError, match="timed out"):
        adapter.execute("ledger-smoke", None, "timeout-run", timeout=1)

    assert not run_dir.exists()


def test_executor_timeout_cleans_temporary_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    result = executor.run_tests(
        "def wait_forever():\n    while True:\n        pass\n",
        "from buggy import wait_forever\nwait_forever()\n",
        timeout=1,
    )

    assert result.passed is False
    assert result.returncode == 124
    assert "timed out" in result.output
    assert list(tmp_path.iterdir()) == []


def test_executor_interruption_cleans_temporary_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(executor.subprocess, "run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        executor.run_tests("", "", timeout=10)

    assert list(tmp_path.iterdir()) == []
