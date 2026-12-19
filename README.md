# AutoDebug-H²

A staged experiment integrating a Python debugging benchmark with the **actual
upstream Harness²** recursion scheduler. The standalone `demo` remains a narrow,
deterministic fixture demonstration; it is not a general code repair agent.
`harness2` currently runs a separate deterministic integration smoke task and is
not a debugging solver. It requires the pinned upstream Harness² package.

## Requirements

Python 3.12 or 3.13 and pytest. For the upstream integration, follow the
[Harness² Linux installation instructions](https://github.com/google-research/harness2).
Use WSL2 Ubuntu if developing on Windows. External model credentials are **not**
needed for either deterministic mode.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
pytest -q
python -m autodebug.main demo --output runs
```

The demo prints results for two Python fixtures and writes `runs/results.json`.
It uses the existing fixture-specific repair prototype and modifies temporary
copies, not `tasks/`. This behavior is not used by the Harness² integration.

## Actual Harness² integration

Install the official repo alongside this project using its documented Linux
steps. With its Python package available in the same environment, run:

```bash
python -m autodebug.main harness2 --output runs --k 1
```

The adapter maps one signed-ledger smoke task to a custom Harness² domain and
calls `harness2.core.schedule.run_domain`. Harness² owns recursion, candidate
selection, reflection, and experience-library persistence. A clearly labeled
deterministic proposer test double edits an allowed harness script; it is not an
LLM. This verifies the integration seam and artifacts only. It does not repair
buggy task source or demonstrate a debugging solver. The integration depends on
the pinned upstream version; check compatibility if the public API changes.

## Nebius solver inside Harness²

The `harness2-nebius` command uses Harness² `run_domain`, recursion, selection,
reflection, and the experience library with the local debugging fixtures. Its
custom proposer implements the pinned `Proposer.call()` / `Reply` interface over
Nebius Chat Completions. The solver is a separate Nebius Chat Completions agent;
Harness² proposer edits only the harness tree. The selector and reflection use a
separate proposer instance, and `k=2` exercises the selector (the pinned scheduler
skips it at `k=1`). No OpenCode or Codex runtime is assumed for this direct
Chat Completions route.

```powershell
python -m autodebug.main harness2-nebius --env-file .env --output runs --k 1
python -m autodebug.main harness2-nebius --env-file .env --output runs --k 2 --tasks task_001
```

The first command streams both fixtures through one Harness² domain; the second
is a one-task selector-role check. Artifacts include per-task `summary.json`,
proposer/selector role audits, solver trajectories, and library entries when
reflection produces evidence-backed experience. See
[`docs/NEBIUS_HARNESS2_EXPERIMENT.md`](docs/NEBIUS_HARNESS2_EXPERIMENT.md) for
the observed results and current transfer limitation.

## Nebius Chat Completions smoke test

Copy `.env.example` to `.env`, set the key and exact model ID from your Nebius
Token Factory catalog, then run:

```powershell
Copy-Item .env.example .env
python -m autodebug.main nebius-smoke --env-file .env
```

The command prints the configured model and token counts, never the API key or
response text. An explicit `--env-file` is authoritative for these settings;
without it, process environment variables take precedence over the project
`.env`. This standalone check verifies Chat Completions only; it does not itself
configure Harness²'s OpenCode solver or proposer roles.

## Nebius debugging solver

Run the model-backed solver on a fixture with:

```powershell
python -m autodebug.main solve --task task_001 `
  --env-file C:\path\to\your\.env --output runs
```

The solver receives only `buggy.py` and the fixture's public `test_buggy.py`.
Its bounded tools can read those files, replace `buggy.py`, and run only that
public test file. It writes `patch.diff`, the candidate source, and a sanitized
tool trajectory under `runs/solver/<task-id>/`. Build the isolated test-runner
image once with:

```powershell
docker build -t autodebug-h2-test-runner:py312 -f docker/solver-runner/Dockerfile .
```

Docker Desktop must be running. Tests run
without network access in a constrained container with a read-only workspace.
The solver is separate from Harness²'s harness proposer.

## Security

The solver's public tests execute only in the constrained Docker runner. The
upstream Codex executor is not isolated by this project and should not receive
untrusted task code. The Docker runner is defense in depth, not a hardened
multi-tenant sandbox.

## Limitations

Only two small public debugging fixtures are included. A Nebius-backed solver
can attempt other source problems, but this repository has no broad benchmark
results. Public pytest outcomes are not hidden-test evaluation or the paper's
answer-free selection.
