from pathlib import Path

from autodebug.isolation import IMAGE, IsolationResult, run_public_tests


def test_runner_passes_constraints_and_collects_logs(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "buggy.py").write_text("", encoding="utf-8")
    (tmp_path / "test_buggy.py").write_text("", encoding="utf-8")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1] == "run":
            return type("R", (), {"returncode": 0, "stdout": "id", "stderr": ""})()
        if args[1] == "inspect" and "Running" in args[3]:
            return type("R", (), {"returncode": 0, "stdout": "false", "stderr": ""})()
        if args[1] == "inspect":
            return type("R", (), {"returncode": 0, "stdout": "0", "stderr": ""})()
        return type("R", (), {"returncode": 0, "stdout": "1 passed", "stderr": ""})()

    monkeypatch.setattr("autodebug.isolation.subprocess.run", fake_run)
    result = run_public_tests(tmp_path, timeout=2)
    assert result == IsolationResult(True, 0, "1 passed\n")
    run = calls[0]
    assert run[run.index("--network") + 1] == "none"
    assert "--read-only" in run and "--cap-drop" in run and "ALL" in run
    assert IMAGE in run
    assert calls[-1][1:3] == ["rm", "--force"]


def test_runner_requires_both_public_files(tmp_path: Path) -> None:
    import pytest
    from autodebug.isolation import IsolationError
    with pytest.raises(IsolationError, match="requires"):
        run_public_tests(tmp_path, timeout=1)
