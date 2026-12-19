"""Integration checks for the deterministic, non-solver Harness² smoke task."""
import json
from pathlib import Path

from autodebug.harness_adapter import build_adapter, run_harness2


ROOT = Path(__file__).resolve().parents[1]


def test_adapter_exposes_one_task_without_buggy_fixtures(tmp_path: Path) -> None:
    adapter = build_adapter(ROOT, tmp_path)

    assert adapter.tasks() == ["ledger-smoke"]
    assert adapter.domain_of("ledger-smoke") == "accounting-smoke"
    source = adapter.task_files("ledger-smoke")
    assert (source / "ledger.csv").read_text(encoding="utf-8").startswith("amount\n")
    assert not list(source.glob("test_*.py"))


def test_real_harness2_domain_run_persists_task_and_experience_artifacts(tmp_path: Path) -> None:
    result = run_harness2(ROOT, tmp_path, k=1)

    assert result["done"] == 1
    assert result["failed"] == 0
    assert result["tasks"][0]["task"] == "ledger-smoke"
    assert result["tasks"][0]["status"] == "ok"

    summaries = list((tmp_path / "runs").rglob("summary.json"))
    assert len(summaries) == 1
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert summary["status"] == "ok"
    stages = summary["modes"]["agg"]["stages"]
    assert stages
    assert not any(stage["fell_back"] for stage in stages)

    selection_path = summaries[0].parent / "selection" / "agg1" / "selection.json"
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    assert selection["ok"] is True
    assert selection["chosen_label"] == "agg1"
    assert selection["trivial"] is True
    assert "85.15" in (Path(selection["chosen_run_dir"]) / "answer.txt").read_text(
        encoding="utf-8"
    )
    assert "[OBSERVATION]" in (Path(selection["chosen_run_dir"]) / "trajectory.md").read_text(
        encoding="utf-8"
    )

    reflection = summaries[0].parent / "reflection" / "agg1"
    assert (reflection / "adoption.json").is_file()
    entries = list((tmp_path / "library").rglob("EXPERIENCE.md"))
    assert len(entries) == 1
    assert "Include every signed amount" in entries[0].read_text(encoding="utf-8")
