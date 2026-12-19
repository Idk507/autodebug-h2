"""Run public fixture tests in a constrained Docker container."""
from __future__ import annotations

import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

IMAGE = "autodebug-h2-test-runner:py312"


@dataclass(frozen=True)
class IsolationResult:
    passed: bool
    returncode: int
    output: str


class IsolationError(RuntimeError):
    """Docker could not provide the required isolated runner."""


def run_public_tests(workspace: Path, *, timeout: int, docker: str = "docker") -> IsolationResult:
    """Run only test_buggy.py with no network, read-only input, and resource bounds."""
    workspace = Path(workspace).resolve(strict=True)
    if not (workspace / "buggy.py").is_file() or not (workspace / "test_buggy.py").is_file():
        raise IsolationError("isolated workspace requires buggy.py and test_buggy.py")
    container = f"autodebug-test-{uuid.uuid4().hex}"
    mount = f"type=bind,source={workspace},target=/task,readonly"
    args = [docker, "run", "--detach", "--name", container, "--network", "none",
            "--read-only", "--memory", "256m", "--cpus", "1", "--pids-limit", "64",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m", "--mount", mount, "--workdir", "/task",
            "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
            IMAGE, "python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_buggy.py"]
    try:
        try:
            started = subprocess.run(args, capture_output=True, text=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise IsolationError(f"could not start Docker runner ({type(exc).__name__})") from None
        if started.returncode != 0:
            detail = (started.stderr or started.stdout)[-2000:]
            raise IsolationError(f"Docker runner launch failed: {detail.strip()}")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = subprocess.run([docker, "inspect", "--format", "{{.State.Running}}", container],
                                   capture_output=True, text=True, timeout=5, check=False)
            if state.returncode != 0:
                raise IsolationError("Docker runner disappeared before completion")
            if state.stdout.strip().lower() == "false":
                code = subprocess.run([docker, "inspect", "--format", "{{.State.ExitCode}}", container],
                                      capture_output=True, text=True, timeout=5, check=False)
                logs = subprocess.run([docker, "logs", container], capture_output=True, text=True,
                                      timeout=5, check=False)
                output = (logs.stdout + "\n" + logs.stderr)[-8000:]
                returncode = int(code.stdout.strip()) if code.returncode == 0 else 125
                return IsolationResult(returncode == 0, returncode, output)
            time.sleep(0.2)
        return IsolationResult(False, 124, "Public tests timed out in the isolated container.")
    except subprocess.TimeoutExpired:
        raise IsolationError("Docker control command timed out") from None
    finally:
        _remove_container(docker, container)


def _remove_container(docker: str, container: str) -> None:
    try:
        subprocess.run([docker, "rm", "--force", container], capture_output=True,
                       text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass
