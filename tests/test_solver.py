"""Mocked checks for the Nebius coding agent's bounded tool loop."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from autodebug.nebius import NebiusSettings
from autodebug.solver import _TaskTools, solve_task


def _tool_call(call_id: str, name: str, arguments: dict):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


class FakeChatClient:
    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.turns.pop(0)


def _response(*, content=None, calls=(), finish_reason="tool_calls"):
    message = SimpleNamespace(content=content, tool_calls=list(calls))
    choice = SimpleNamespace(message=message, finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice])


def test_solver_writes_patch_and_runs_only_public_tests(tmp_path: Path, monkeypatch) -> None:
    from autodebug.isolation import IsolationResult
    monkeypatch.setattr("autodebug.solver.run_public_tests", lambda workspace, timeout: IsolationResult(True, 0, "1 passed"))
    root = tmp_path / "project"
    task = root / "tasks" / "task_demo"
    task.mkdir(parents=True)
    original = "def total(values):\n    return sum(v for v in values if v > 0)\n"
    fixed = "def total(values):\n    return sum(values)\n"
    (task / "buggy.py").write_text(original, encoding="utf-8")
    (task / "test_buggy.py").write_text(
        "from buggy import total\n\ndef test_signed():\n    assert total([8, -3]) == 5\n",
        encoding="utf-8",
    )
    (task / "hidden_test_buggy.py").write_text("raise RuntimeError('must not be copied')", encoding="utf-8")

    fake = FakeChatClient(
        [
            _response(calls=[_tool_call("1", "read_task_file", {"path": "../hidden_test_buggy.py"})]),
            _response(calls=[_tool_call("2", "write_source", {"content": fixed})]),
            _response(calls=[_tool_call("3", "run_public_tests", {})]),
            _response(content="Updated buggy.py and the public tests pass.", calls=(), finish_reason="stop"),
        ]
    )
    settings = NebiusSettings(api_key="test-secret", base_url="https://tokenfactory.test/v1", model="vendor/test-model")

    result = solve_task(root, "task_demo", settings, tmp_path / "output", client=fake)

    assert result.success is True
    assert result.public_tests_passed is True
    assert result.tool_calls == 3
    assert Path(result.patch_path).read_text(encoding="utf-8").startswith("--- a/buggy.py")
    assert Path(result.source_path).read_text(encoding="utf-8") == fixed
    assert (task / "buggy.py").read_text(encoding="utf-8") == original
    assert not (Path(result.source_path).parent / "hidden_test_buggy.py").exists()
    tool_messages = [
        message
        for request in fake.requests
        for message in request["messages"]
        if message.get("role") == "tool"
    ]
    assert any("Only buggy.py" in message["content"] for message in tool_messages)
    assert all("shell" not in tool["function"]["name"] for tool in fake.requests[0]["tools"])


def test_task_tools_reject_traversal_and_invalid_python(tmp_path: Path) -> None:
    (tmp_path / "buggy.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "test_buggy.py").write_text("", encoding="utf-8")
    (tmp_path.parent / "secret.txt").write_text("secret", encoding="utf-8")
    tools = _TaskTools(tmp_path, test_timeout=1)

    assert tools.call("read_task_file", {"path": "../secret.txt"})["ok"] is False
    assert tools.call("write_source", {"content": "def broken(:\n"})["ok"] is False
    assert "return 1" in (tmp_path / "buggy.py").read_text(encoding="utf-8")


def test_task_tools_reject_oversized_public_file(tmp_path: Path) -> None:
    (tmp_path / "buggy.py").write_text("x" * 8001, encoding="utf-8")
    (tmp_path / "test_buggy.py").write_text("", encoding="utf-8")
    result = _TaskTools(tmp_path, test_timeout=1).call("read_task_file", {"path": "buggy.py"})
    assert result["ok"] is False
    assert "read limit" in result["error"]


def test_invalid_task_id_is_rejected_before_model_call(tmp_path: Path) -> None:
    settings = NebiusSettings(api_key="test-secret", base_url="https://tokenfactory.test/v1", model="vendor/test-model")
    with pytest.raises(ValueError, match=r"task_\*"):
        solve_task(tmp_path, "../task_demo", settings, tmp_path / "out", client=object())
