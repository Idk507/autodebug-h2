"""CLI for local baseline/refinement experiments and optional real Harness² run."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from .evaluator import evaluate_task


def main(argv: list[str] | None = None) -> int:
    """Run the requested experiment; return a shell-friendly exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["demo", "harness2", "harness2-nebius", "nebius-smoke", "solve"])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, default=Path("runs"))
    parser.add_argument("--k", type=int, default=1)
    parser.add_argument("--env-file", type=Path, help="dotenv file used by nebius-smoke")
    parser.add_argument("--task", help="task identifier required by solve")
    parser.add_argument("--tasks", nargs="*", help="optional task IDs for harness2-nebius")
    parser.add_argument("--turns", type=int, default=8, help="maximum model turns for solve")
    parser.add_argument("--test-timeout", type=int, default=20, help="public test timeout in seconds")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    output = args.output.resolve()
    if args.command == "nebius-smoke":
        from dataclasses import asdict

        from .nebius import NebiusSettings, run_smoke

        env_file = args.env_file.resolve() if args.env_file else root / ".env"
        try:
            settings = NebiusSettings.load(env_file, prefer_file=args.env_file is not None)
            result = run_smoke(settings)
        except Exception as exc:
            error = {"status": "failed", "error_type": type(exc).__name__}
            status_code = getattr(exc, "status_code", None)
            if status_code is not None:
                error["http_status"] = status_code
            print(json.dumps(error), file=sys.stderr)
            return 2
        print(json.dumps({"status": "success", **asdict(result)}))
        return 0
    if args.command == "solve":
        from dataclasses import asdict

        from .nebius import NebiusSettings
        from .solver import solve_task

        if not args.task:
            parser.error("solve requires --task task_<id>")
        env_file = args.env_file.resolve() if args.env_file else root / ".env"
        try:
            settings = NebiusSettings.load(env_file, prefer_file=args.env_file is not None)
            result = solve_task(
                root,
                args.task,
                settings,
                output / "solver",
                max_turns=args.turns,
                test_timeout=args.test_timeout,
            )
        except Exception as exc:
            error = {"status": "failed", "error_type": type(exc).__name__}
            status_code = getattr(exc, "status_code", None)
            if status_code is not None:
                error["http_status"] = status_code
            print(json.dumps(error), file=sys.stderr)
            return 2
        print(json.dumps(asdict(result), indent=2))
        return 0 if result.success else 1
    if args.command == "harness2-nebius":
        from .nebius import NebiusSettings
        from .harness2_nebius import run_harness2_nebius

        env_file = args.env_file.resolve() if args.env_file else root / ".env"
        try:
            settings = NebiusSettings.load(env_file, prefer_file=args.env_file is not None)
            result = run_harness2_nebius(
                root, output / "harness2-nebius", settings, k=args.k, task_ids=args.tasks
            )
        except Exception as exc:
            error = {"status": "failed", "error_type": type(exc).__name__}
            status_code = getattr(exc, "status_code", None)
            if status_code is not None:
                error["http_status"] = status_code
            print(json.dumps(error), file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2, default=str))
        return int(result.get("failed", 0) != 0)
    if args.k < 1:
        parser.error("--k must be positive")
    if args.command == "harness2":
        from .harness_adapter import run_harness2
        try:
            result = run_harness2(root, output / "harness2", k=args.k)
        except (RuntimeError, ValueError, OSError) as exc:
            parser.exit(2, f"Harness² run failed: {exc}\n")
        print(json.dumps(result, indent=2, default=str))
        return int(result.get("failed", 0) != 0)

    records = []
    tasks = sorted((root / "tasks").glob("task_*"))
    if not tasks:
        parser.exit(2, "No tasks found under tasks/\n")
    for task in tasks:
        try:
            baseline = evaluate_task(task, improved=False)
            refined = evaluate_task(task, improved=True)
        except (ValueError, OSError) as exc:
            parser.exit(2, f"Task {task.name} failed: {exc}\n")
        records.append({
            "task": task.name,
            "original_passed": baseline.original.passed,
            "baseline_passed": baseline.candidate.passed,
            "refined_passed": refined.candidate.passed,
            "change": refined.repair.explanation,
        })
    output.mkdir(parents=True, exist_ok=True)
    (output / "results.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    for record in records:
        print(json.dumps(record))
    return 0 if all(r["refined_passed"] for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
