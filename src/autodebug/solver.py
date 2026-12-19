"""Nebius-backed coding agent with bounded task-file and public-test tools."""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .nebius import NebiusSettings, create_client
from .isolation import IsolationError, run_public_tests


MAX_SOURCE_CHARS = 100_000
MAX_TOOL_OUTPUT_CHARS = 8_000
MAX_TOOL_CALLS = 24

_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_task_file",
            "description": "Read buggy.py or the public test_buggy.py from this task.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "enum": ["buggy.py", "test_buggy.py"]}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_source",
            "description": "Replace buggy.py with a complete Python source file.",
            "parameters": {
                "type": "object",
                "properties": {"content": {"type": "string"}},
                "required": ["content"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_public_tests",
            "description": "Run only the public test_buggy.py in this disposable task workspace.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
]


@dataclass(frozen=True)
class SolverResult:
    task_id: str
    model: str
    success: bool
    public_tests_passed: bool
    tool_calls: int
    patch_path: str
    source_path: str
    trajectory_path: str
    final_message: str


class SolverError(RuntimeError):
    """Raised when the task workspace or model interaction cannot continue safely."""


class _TaskTools:
    """Expose two public files, one source writer, and one fixed public test command."""

    def __init__(self, workspace: Path, *, test_timeout: int):
        self.workspace = workspace.resolve()
        self.test_timeout = test_timeout
        self.test_runs = 0
        self.last_test: dict[str, Any] | None = None

    def call(self, name: str, arguments: dict) -> dict:
        if name == "read_task_file":
            relative = arguments.get("path")
            if relative not in ("buggy.py", "test_buggy.py"):
                return {"ok": False, "error": "Only buggy.py and public test_buggy.py can be read."}
            path = self.workspace / relative
            try:
                content = path.read_text(encoding="utf-8")
            except OSError:
                return {"ok": False, "error": "Requested public task file is unavailable."}
            if len(content) > MAX_TOOL_OUTPUT_CHARS:
                return {"ok": False, "error": f"Public file exceeds the {MAX_TOOL_OUTPUT_CHARS}-character read limit."}
            return {"ok": True, "path": relative, "content": content}

        if name == "write_source":
            content = arguments.get("content")
            if not isinstance(content, str):
                return {"ok": False, "error": "content must be a string."}
            if len(content) > MAX_SOURCE_CHARS:
                return {"ok": False, "error": "Source exceeds the size limit."}
            try:
                ast.parse(content, filename="buggy.py")
            except SyntaxError as exc:
                return {"ok": False, "error": f"Python syntax error at line {exc.lineno}."}
            (self.workspace / "buggy.py").write_text(content, encoding="utf-8")
            self.last_test = None
            return {"ok": True, "path": "buggy.py", "characters": len(content)}

        if name == "run_public_tests":
            if self.test_runs >= 6:
                return {"ok": False, "error": "Public test run limit reached."}
            self.test_runs += 1
            result = self._run_public_tests()
            self.last_test = {
                **result,
                "source_hash": hashlib.sha256(
                    (self.workspace / "buggy.py").read_bytes()
                ).hexdigest(),
            }
            return result

        return {"ok": False, "error": "Tool is not available."}

    def _run_public_tests(self) -> dict:
        try:
            result = run_public_tests(self.workspace, timeout=self.test_timeout)
            return {"ok": True, "passed": result.passed, "returncode": result.returncode, "output": result.output}
        except IsolationError as exc:
            return {
                "ok": False,
                "passed": False,
                "returncode": 125,
                "output": f"Could not start isolated public tests: {exc}",
            }


def solve_task(
    project_root: Path,
    task_id: str,
    settings: NebiusSettings,
    output_root: Path,
    *,
    max_turns: int = 8,
    test_timeout: int = 20,
    client=None,
    task_prompt: str | None = None,
    harness_prompt: str = "",
) -> SolverResult:
    """Ask Nebius to repair one fixture, exposing only bounded workspace tools.

    Test execution uses a disposable temporary workspace mounted read-only in a
    constrained, network-disabled Docker container. Docker must be running with the
    runner image built from docker/solver-runner/Dockerfile.
    """
    if not re.fullmatch(r"task_[A-Za-z0-9_-]+", task_id):
        raise ValueError("task_id must be a task_* fixture identifier")
    if max_turns < 1 or max_turns > 20:
        raise ValueError("max_turns must be between 1 and 20")
    if test_timeout < 1 or test_timeout > 120:
        raise ValueError("test_timeout must be between 1 and 120 seconds")

    root = Path(project_root).resolve()
    task_dir = (root / "tasks" / task_id).resolve()
    if root not in task_dir.parents:
        raise ValueError("task path escapes project_root")
    source_path = task_dir / "buggy.py"
    public_tests_path = task_dir / "test_buggy.py"
    if not source_path.is_file() or not public_tests_path.is_file():
        raise ValueError("task requires buggy.py and public test_buggy.py")
    original_source = source_path.read_text(encoding="utf-8")
    public_tests = public_tests_path.read_text(encoding="utf-8")

    artifact_dir = Path(output_root).resolve() / task_id
    artifact_dir.mkdir(parents=True, exist_ok=True)
    events: list[dict] = []
    total_tool_calls = 0
    final_message = ""
    tool_client = client or create_client(settings)
    tools_result: _TaskTools

    with tempfile.TemporaryDirectory(prefix="autodebug-solver-") as directory:
        workspace = Path(directory).resolve()
        (workspace / "buggy.py").write_text(original_source, encoding="utf-8")
        (workspace / "test_buggy.py").write_text(public_tests, encoding="utf-8")
        tools_result = _TaskTools(workspace, test_timeout=test_timeout)
        messages = [
            {
                "role": "system",
                "content": (
                    (harness_prompt.strip() + "\n\n" if harness_prompt.strip() else "")
                    + "You are a Python debugging agent. Repair buggy.py to satisfy the task and "
                    "the PUBLIC test_buggy.py. Use the provided tools; do not request shell or "
                    "filesystem access beyond them. Keep the public interface and unrelated "
                    "behavior intact. Write a complete source file, run public tests, inspect "
                    "failures, and report honestly."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Task ID: {task_id}\n"
                    + (f"Task contract: {task_prompt.strip()}\n" if task_prompt else "")
                    + "Read buggy.py and the public test_buggy.py. Repair buggy.py. "
                    "Only these public files are available; no hidden tests are provided."
                ),
            },
        ]

        for turn in range(1, max_turns + 1):
            try:
                response = tool_client.chat.completions.create(
                    model=settings.model,
                    messages=messages,
                    tools=_TOOLS,
                    tool_choice="auto",
                    max_tokens=4096,
                )
            except Exception as exc:
                events.append({"turn": turn, "error_type": type(exc).__name__})
                final_message = "Model request failed; see the sanitized trajectory for error type."
                break

            choice = response.choices[0]
            message = choice.message
            calls = list(message.tool_calls or [])
            assistant_message = {"role": "assistant", "content": message.content}
            if calls:
                assistant_message["tool_calls"] = [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                    for call in calls
                ]
            messages.append(assistant_message)
            event = {
                "turn": turn,
                "finish_reason": choice.finish_reason,
                "usage": {
                    "prompt_tokens": getattr(getattr(response, "usage", None), "prompt_tokens", None),
                    "completion_tokens": getattr(getattr(response, "usage", None), "completion_tokens", None),
                },
                "assistant_text": (message.content or "")[:MAX_TOOL_OUTPUT_CHARS],
                "tools": [],
            }
            if not calls:
                final_message = (message.content or "").strip()[:MAX_TOOL_OUTPUT_CHARS]
                events.append(event)
                break

            for call in calls:
                total_tool_calls += 1
                if total_tool_calls > MAX_TOOL_CALLS:
                    event["tools"].append({"name": call.function.name, "error": "Tool call limit reached."})
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": json.dumps({"ok": False, "error": "Tool call limit reached."}),
                        }
                    )
                    continue
                try:
                    arguments = json.loads(call.function.arguments or "{}")
                    if not isinstance(arguments, dict):
                        raise ValueError("tool arguments must be an object")
                    result = tools_result.call(call.function.name, arguments)
                except (json.JSONDecodeError, ValueError):
                    result = {"ok": False, "error": "Tool arguments are invalid."}
                event["tools"].append({"name": call.function.name, "result": result})
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}
                )
            events.append(event)
            _write_json(artifact_dir / "trajectory.json", events)
        else:
            final_message = "Tool-turn limit reached before the model returned a final message."

        candidate = (workspace / "buggy.py").read_text(encoding="utf-8")
        if tools_result.last_test is None or tools_result.last_test.get("source_hash") != hashlib.sha256(
            candidate.encode("utf-8")
        ).hexdigest():
            test_result = tools_result.call("run_public_tests", {})
        else:
            test_result = tools_result.last_test
        tests_passed = bool(test_result.get("passed"))
        changed = candidate != original_source
        _write_json(artifact_dir / "trajectory.json", events)
        (artifact_dir / "buggy.py").write_text(candidate, encoding="utf-8")
        patch = "".join(
            difflib.unified_diff(
                original_source.splitlines(keepends=True),
                candidate.splitlines(keepends=True),
                fromfile="a/buggy.py",
                tofile="b/buggy.py",
            )
        )
        (artifact_dir / "patch.diff").write_text(patch, encoding="utf-8")
        events.append(
            {
                "result": {
                    "source_changed": changed,
                    "public_tests_passed": tests_passed,
                    "public_test_returncode": test_result.get("returncode"),
                }
            }
        )
        _write_json(artifact_dir / "trajectory.json", events)

    return SolverResult(
        task_id=task_id,
        model=settings.model,
        success=changed and tests_passed,
        public_tests_passed=tests_passed,
        tool_calls=total_tool_calls,
        patch_path=str(artifact_dir / "patch.diff"),
        source_path=str(artifact_dir / "buggy.py"),
        trajectory_path=str(artifact_dir / "trajectory.json"),
        final_message=final_message,
    )


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
