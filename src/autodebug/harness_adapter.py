"""Deterministic Phase 2A adapter for the real Harness² orchestration path.

This ledger task exercises the benchmark adapter, harness refinement, selection,
reflection, and experience-library interfaces. It is not a debugging solver.
"""
from __future__ import annotations

import csv
import re
import shutil
import subprocess
import sys
from pathlib import Path


BASE_SCRIPT = """import csv
import sys
from decimal import Decimal

with open(sys.argv[1], newline="", encoding="utf-8") as source:
    amounts = [Decimal(row["amount"]) for row in csv.DictReader(source)]
total = sum((amount for amount in amounts if amount > 0), Decimal(0))
print(f"Total: {total:.2f}")
"""

IMPROVED_SCRIPT = BASE_SCRIPT.replace(" if amount > 0", "")
LEDGER = "amount\n100.25\n-20.10\n5.00\n"


def build_adapter(project_root: Path, output_root: Path):
    """Build a one-task deterministic adapter satisfying Harness²'s protocol."""
    del project_root  # The smoke task is self-contained and writes only under output_root.
    try:
        from harness2.core import tree
        from harness2.core.spec import BenchPrompts, BenchSpec, ChannelSpec
        from harness2.substrate.opencode import OpencodeSubstrate
    except ImportError as exc:
        raise RuntimeError("Install the pinned Harness² package before running this mode") from exc

    output_root = Path(output_root).resolve()

    class LedgerAdapter:
        """Map a small ledger workflow onto Harness² without invoking a code solver."""

        def __init__(self):
            self.substrate = OpencodeSubstrate()
            channel = ChannelSpec("opencode", "local/deterministic")
            self.spec = BenchSpec(
                name="autodebug-smoke",
                runs_root=output_root / "runs",
                install_mode="workspace_config",
                prompts=BenchPrompts(work="sum every signed transaction amount in ledger.csv"),
                channels={"proposer": channel, "selector": channel},
                leak_globs=("reference_answer.txt",),
            )
            self._base = output_root / "base"
            base = {key: "" for key in self.substrate.surface().always_on}
            base["systemprompt.md"] = "Use scripts/summarize.py to calculate the ledger total.\n"
            base["scripts/summarize.py"] = BASE_SCRIPT
            tree.write_tree(self.substrate.surface(), base, self._base, stubs=False)

        def tasks(self, split: str = "all") -> list[str]:
            del split
            return ["ledger-smoke"]

        def domain_of(self, task_id: str) -> str:
            self._check_task(task_id)
            return "accounting-smoke"

        def task_prompt(self, task_id: str) -> str:
            self._check_task(task_id)
            return "Read ledger.csv and return the sum of every signed amount to two decimals."

        def task_files(self, task_id: str) -> Path:
            self._check_task(task_id)
            source = output_root / "sources" / task_id
            source.mkdir(parents=True, exist_ok=True)
            (source / "ledger.csv").write_text(LEDGER, encoding="utf-8")
            return source

        def base_harness(self) -> Path:
            return self._base

        def validate_tree(self, harness: dict[str, str]) -> None:
            script = next(
                (content for path, content in harness.items() if path.replace("\\", "/") == "scripts/summarize.py"),
                None,
            )
            if script not in (BASE_SCRIPT, IMPROVED_SCRIPT):
                raise ValueError("The smoke adapter accepts only its two deterministic script states")

        def execute(
            self,
            task_id: str,
            harness_dir: Path | None,
            run_id: str,
            *,
            timeout: int | None = None,
        ) -> Path:
            self._check_task(task_id)
            source_dir = self.task_files(task_id)
            script = (Path(harness_dir) if harness_dir else self._base) / "scripts" / "summarize.py"
            safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", run_id)
            run_dir = output_root / "executions" / safe_id
            run_dir.mkdir(parents=True, exist_ok=True)
            try:
                result = subprocess.run(
                    [sys.executable, str(script), str(source_dir / "ledger.csv")],
                    cwd=run_dir,
                    capture_output=True,
                    text=True,
                    timeout=timeout if timeout is not None else 10,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                shutil.rmtree(run_dir, ignore_errors=True)
                raise RuntimeError(f"ledger script timed out after {exc.timeout}s") from exc
            except OSError:
                shutil.rmtree(run_dir, ignore_errors=True)
                raise
            if result.returncode != 0:
                shutil.rmtree(run_dir, ignore_errors=True)
                raise RuntimeError(f"ledger script failed: {result.stderr[-2000:]}")
            (run_dir / "answer.txt").write_text(result.stdout, encoding="utf-8")
            (run_dir / "trajectory.md").write_text(
                "[ACTION] Run scripts/summarize.py on ledger.csv\n"
                f"[OBSERVATION]\n{result.stdout}",
                encoding="utf-8",
            )
            return run_dir

        def delivered(self, run_dir: Path) -> bool:
            return (Path(run_dir) / "answer.txt").is_file()

        def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
            return (Path(run_dir) / "trajectory.md").read_text(encoding="utf-8")[:obs_trunc]

        def deliverable_text(self, run_dir: Path) -> str:
            return (Path(run_dir) / "answer.txt").read_text(encoding="utf-8")

        def deliverable_files(self, run_dir: Path) -> dict[str, str]:
            return {"answer.txt": self.deliverable_text(run_dir)}

        def score(self, run_dir: Path, task_id: str) -> dict | None:
            del run_dir, task_id
            return None

        @staticmethod
        def _check_task(task_id: str) -> None:
            if task_id != "ledger-smoke":
                raise ValueError(f"unknown smoke task: {task_id!r}")

    return LedgerAdapter()


def run_harness2(project_root: Path, output_root: Path, k: int = 1) -> dict:
    """Run the actual Harness² one-task, k=1 aggregation workflow."""
    if k != 1:
        raise ValueError("the Phase 2A smoke workflow supports exactly k=1")
    try:
        from harness2.core.proposer import Proposer, Reply
        from harness2.core.schedule import run_domain
    except ImportError as exc:
        raise RuntimeError("Install the pinned Harness² package before running this mode") from exc

    adapter = build_adapter(project_root, output_root)

    class DeterministicProposer(Proposer):
        """Scripted test double for harness edits and experience, not an LLM."""

        def call(self, mission, context_dir, label, **kwargs):
            del mission, kwargs
            context_dir = Path(context_dir)
            workspace = None
            if label.startswith("experience."):
                message = (
                    "<edits>\ncomponent: scripts/summarize.py\n"
                    "change: included signed ledger amounts\n</edits>\n"
                    "<experience>\n"
                    "cue: Ledger totals include credits and debits\n"
                    "lesson: Include every signed amount when computing a net total.\n"
                    "evidence: The refined script returned Total: 85.15 for the supplied ledger.\n"
                    "confidence: demonstrated on this deterministic smoke task\n"
                    "</experience>"
                )
            else:
                workspace = context_dir / "harness"
                script_path = workspace / "scripts" / "summarize.py"
                script_path.write_text(IMPROVED_SCRIPT, encoding="utf-8")
                # README files in SurfaceSpec.stubs are guidance, not editable components.
                for relative_path, _stub in adapter.substrate.surface().stubs:
                    (workspace / relative_path).unlink(missing_ok=True)
                message = "<notes>Included both debits and credits in the total.</notes>"
            reply = Reply(label=label, text=message, ok=True, attempts=1, workspace=workspace)
            self._calls.append(reply)
            return reply

    proposer = DeterministicProposer(adapter.spec.channels["proposer"])
    return run_domain(
        "accounting-smoke",
        adapter.tasks(),
        1,
        adapter=adapter,
        prop=proposer,
        runs_root=adapter.spec.runs_root,
        library_root=Path(output_root) / "library" / "k1",
        modes=("agg",),
    )
