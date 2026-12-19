"""Execute trusted local test fixtures in a disposable directory.

WARNING: subprocess timeouts do not sandbox hostile Python programs. Never
use this runner with untrusted code without a separate OS security boundary.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Execution:
    """One test execution result."""
    passed: bool
    returncode: int
    output: str


def run_tests(source: str, tests: str, *, timeout: int = 15) -> Execution:
    """Run pytest against a source candidate and trusted test text."""
    if timeout < 1:
        raise ValueError("timeout must be positive")
    with tempfile.TemporaryDirectory(prefix="autodebug-") as directory:
        work = Path(directory)
        (work / "buggy.py").write_text(source, encoding="utf-8")
        (work / "test_buggy.py").write_text(tests, encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        try:
            finished = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_buggy.py"],
                cwd=work, env=env, capture_output=True, text=True,
                timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            return Execution(False, 124, f"pytest timed out after {timeout}s")
        except OSError as exc:
            return Execution(False, 125, f"Unable to start test subprocess: {exc}")
        combined = (finished.stdout + "\n" + finished.stderr)[-12000:]
        return Execution(finished.returncode == 0, finished.returncode, combined)
