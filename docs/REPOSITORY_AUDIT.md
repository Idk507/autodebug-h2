# AutoDebug-H² Repository Audit

Date: 2026-12-02  
Scope: audit only; no implementation or model calls.  
Instructions read from the separate docs workspace `C:\Users\dhanu\Downloads\autodebug-h2-luna-nebius-docs\AGENTS.md`, `docs/ARCHITECTURE.md`, and `docs/IMPLEMENTATION_PLAN.md`.

## Executive findings

- Python 3.12.10 is available both globally and in the project `.venv`. The venv has `autodebug-h2` and `harness2` installed editable, `pytest 9.2.0`, and `portalocker 4.4.2` among other packages.
- The project is physically under `C:\Users\dhanu\Downloads\autodebug-h2`, but its Git root is `C:\Users\dhanu\Downloads`. Consequently the observed Git status includes numerous unrelated sibling files and folders and does not represent a cleanly scoped project checkout. The branch is `codex/gate-b-safety-baseline`; HEAD is `25b9bdf7af6561f50603595cd0f5b13b9a124329`.
- The nested upstream Harness² checkout is at `6868817518876de8fd170c6a8354daca273b6191`, branch `main...origin/main`, with one preexisting modification: `upstream/harness2/harness2/core/schedule.py`. Its Windows lock fallback must be preserved.
- `runs/official-demo-win/demo.json` records 2/2 tasks done, 0 failed, and 14 executions. The task summary reveals that all three `agg` stages fell back after the deterministic proposer emitted README stub paths outside the editable surface; the run verifies orchestration and artifacts, not successful harness improvement or a Nebius-backed debugging solver.
- Phase 2A is feasible as a bounded integration milestone using the actual adapter protocol, `schedule.run_domain()`, recursion, selection, and library implementation. The checked-in prototype is not ready to represent a general debugging agent: `src/autodebug/agent.py::repair_source` hardcodes two fixture patterns, while the local Harness² proposer is also deterministic.
- Nebius support remains unverified. The solver uses the executor substrate; the harness proposer, selector, and reflection roles use Harness² `Proposer` channels. OpenCode’s custom-provider behavior and end-to-end credential/model routing need direct verification before choosing it for these roles. The Codex substrate expects a Responses API endpoint and is not interchangeable with a Chat Completions endpoint.

## Repository and environment state

### Paths and Git

- Source project: `C:\Users\dhanu\Downloads\autodebug-h2`.
- Instructions and architecture docs are in the distinct directory `C:\Users\dhanu\Downloads\autodebug-h2-luna-nebius-docs`.
- `git rev-parse --show-toplevel` from the source project resolves to `C:/Users/dhanu/Downloads`, not the project folder. `git status --short --branch` therefore reports a broad set of preexisting untracked siblings (including this project) and a deleted sibling markdown file. No attempt was made to clean or alter that state.
- Project HEAD: `25b9bdf7af6561f50603595cd0f5b13b9a124329`, branch `codex/gate-b-safety-baseline`.
- Upstream HEAD: `6868817518876de8fd170c6a8354daca273b6191`, branch `main`; status `M harness2/core/schedule.py`.
- No root `AGENTS.md`, `docs/ARCHITECTURE.md`, or `docs/IMPLEMENTATION_PLAN.md` exists in the source project. Those instruction files were read from the supplied docs workspace. This report is being added to the source project as requested.

### Python and packages

- Global interpreter: Python 3.12.10 at `C:\Users\dhanu\AppData\Local\Programs\Python\Python312\python.exe`.
- Project virtual environment: `.venv\Scripts\python.exe`, Python 3.12.10.
- Notable installed packages: editable `autodebug-h2 0.1.0`, editable `harness2 0.1.0` from `upstream/harness2`, `pytest 9.2.0`, `portalocker 4.4.2`. The complete package list was inspected; no API key or environment dump was requested or printed.
- `pyproject.toml` declares no runtime dependencies and a `dev` extra with `pytest>=8,<10`.

## Harness² source contracts verified

Paths below are relative to `upstream/harness2/`.

### Benchmark and substrate interfaces

`harness2/core/spec.py`:

- `ChannelSpec(kind: str, model: ModelId, effort: str = "high", steps: int = 120, timeout: int = 3600)`. `kind` is restricted to `claude_cli` and `opencode`.
- `BenchPrompts` requires `work`; optional fields include domain wording/guidance, selection guidance, prompt pack, and deliverable wording. Its validation prevents benchmark/score/grader language in visible work prompts.
- `BenchSpec(name, runs_root, install_mode, prompts, channels, ...)` requires both `channels["proposer"]` and `channels["selector"]` and a valid substrate install mode.
- `BenchmarkAdapter` is a runtime-checkable `Protocol` with `spec`, `substrate`, and methods `tasks(split="all") -> list[str]`, `domain_of(task_id) -> str`, `task_prompt(task_id) -> str`, `task_files(task_id) -> Path | None`, `execute(task_id, harness_dir, run_id, *, timeout=None) -> Path`, `delivered(run_dir) -> bool`, `trajectory(run_dir, *, obs_trunc) -> str`, `deliverable_files(run_dir) -> dict[str, str]`, `deliverable_text(run_dir) -> str`, `base_harness() -> Path`, `validate_tree(tree) -> None`, and `score(run_dir, task_id) -> dict | None`.
- Note: the adapter is expected to execute a rollout under a supplied harness. A debugging solver that edits buggy task source needs to be implemented within that adapter execution path (or the executor it calls), while hidden tests remain outside agent-visible files.
- `SubstrateLike` requires `name` and `surface() -> SurfaceSpec`. `harness2/core/tree.py::SurfaceSpec` defines the allowed editable harness components and validation surface. The checked-in OpenCode surface supports system prompt, guardrails, memory, tool guidance, skills, agents, scripts, and plugin components within its schema.

### Proposer contract and role separation

`harness2/core/proposer.py`:

- `Reply` carries `label`, text, success/cost/timing/attempt metadata, channel, error/cache information, and optional harvested `workspace`.
- `Proposer(spec: ChannelSpec, audit_dir=None, attempts=2, project=..., region=...)` is the concrete upstream session runner. It rejects empty model settings. Its `call(mission, context_dir, label, *, system="", timeout=None, max_attempts=None, harvest=None) -> Reply` runs an agent session, optionally harvesting an edited workspace subtree.
- `call()` selects `_claude_cli` for `claude_cli`; otherwise `_opencode`. OpenCode runs through the checked-out Bun/OpenCode tree and its model CLI argument. Provider environment variables are filtered by `config.provider_keys(model)`.
- The proposer role edits Harness² components: `_run_stage()` builds evidence and asks the proposer to modify `context/harness/`; accepted trees are validated through Harness². It does not execute the task solver.
- Selector and reflection are also distinct proposer calls. `schedule._selector_for()` honors `spec.channels["selector"]`; it may construct a separate `Proposer` if that channel differs. `selection.run_selection()` calls `select.<mode><k>`. After adoption, `selection.reflect_adoption()` calls the experience distillation path with the selector proposer.
- Solver calls are made by the benchmark adapter’s `execute()` implementation via its chosen `Substrate`/runner. This is separate from `Proposer`.

### Recursion, scheduling, selection, and experience flow

- `harness2/core/recursion.py::run_mode(mode, ...)` dispatches to `run_parallel()` or `run_sequential()`.
  - Parallel recursion produces invariant/domain proposals, probes them, and composes candidate harnesses.
  - Sequential recursion carries the evolving harness through `k` propose/probe/compose steps.
  - `_run_stage()` uses the real context builder and proposer, validates proposed trees, retries invalid edits once, and records fallback/error state.
- `harness2/core/schedule.py::run_task(task_id, k, *, adapter, prop, runs_root, modes=..., seed=None, tag="", library=None, libraries=None, selector_prop=None, pool_policy="finals")` runs shared base executions, the selected recursion mode(s), Harness² selection, post-adoption reflection/library update, and summary persistence.
- `harness2/core/schedule.py::run_domain(domain, task_ids, k, *, adapter, prop, runs_root, library_root, modes=..., seed=None, tag="", selector_prop=None, pool_policy="finals")` processes tasks in stream order and threads per-mode domain libraries forward. This is the recommended orchestration entry point for the custom benchmark adapter.
- `harness2/core/selection.py::selection_pool(mode, k, rollouts, base)` builds the upstream finals-only pool (`agg1..aggk` or `c1..ck`); `run_selection(...)` anonymizes candidates, requests a choice, and persists `selection.json`. With a finals pool and `k=1`, `schedule._run_one_mode()` uses `trivial_selection()` to deliver the sole final without a model selection call.
- `selection.reflect_adoption()` builds adopted-harness and rollout evidence, then `_distil()` requests evidence-supported transferable experience. A library entry is stored only if the returned experience is accepted by `library.has_experience()`.
- `harness2/core/library.py::Library` stores a domain-scoped adopted tree and `EXPERIENCE.md` at `harnesses/<task-slug>/`, rebuilding `INDEX.md`. `Library.context_dir()` exposes the existing domain library to later refinement. `Library.retain()` restricts entries to earlier tasks; `schedule.run_domain()` calls it before each task. `root_for(base, *, benchmark, k, variant="", tag="")` is the path helper.
- `harness2/core/tree.py::read_tree`, `write_tree`, `validate`, and `diff_summary` are the source of truth for editable harness paths and tree validation; an adapter should use these instead of inventing a parallel harness tree format.

### Artifact paths

The exact task run namespace is constructed by `schedule.Namespace` from benchmark, substrate, mode, `k`, seed, and tag. The official demo shows paths including:

- `runs/<namespace>/<task-id>/summary.json` — task status, mode results, selections, errors, input identity.
- `runs/<namespace>/<task-id>/selection/<mode><k>/selection.json` — chosen candidate and selection metadata.
- `runs/<namespace>/<task-id>/harnesses/<label>/` — materialized base and proposed trees.
- `runs/<namespace>/<task-id>/context/<stage>/` — task/source, rollout, deliverable, library, and proposal evidence used for harness edits.
- `runs/<namespace>/<task-id>/reflection/<mode><k>/` and sibling `.experience` — adoption/reflection evidence and experience call context.
- Adapter-owned run directories (in the demo: `executions/<run-id>/answer.txt` and `trajectory.md`) supply deliverables and trajectories.
- Domain library root is passed as `library_root`, split by recursion mode and domain. Each accepted entry contains `INDEX.md`, `harnesses/<task-slug>/harness/`, and `EXPERIENCE.md`.

The demo run tree also has namespace names like `demo-oc-agg1` and `demo-oc-seq1`. The adapter owns exact rollout artifact names; only framework-owned paths above are contractual.

## Model-role routing and Nebius feasibility

### Verified Harness² routing

- `harness2/config.py` reads `HARNESS2_SOLVER_MODEL` for the solver executor, `HARNESS2_IMPROVER_MODEL` for the Harness² improver (defaults to solver model), and `HARNESS2_JUDGE_MODEL` for optional benchmark judging.
- Default proposer channel is OpenCode. `resolve_channel_model()` requires `provider/model` formatting when `kind="opencode"`; the only channels accepted by `ChannelSpec` are `opencode` and `claude_cli`.
- The adapter separately supplies proposer and selector channels. In current scheduling, proposer handles the improvement stages; selector handles selection and reflection/experience. The same `Proposer` object can be shared when channel specs match.
- OpenCode solver execution takes its model from `HARNESS2_SOLVER_MODEL`; `OpencodeSubstrate.run_env()` preserves credentials selected by `config.provider_keys(model)`.
- Codex solver routing is separate: `HARNESS2_CODEX_MODEL`, `HARNESS2_CODEX_BASE_URL`, `HARNESS2_CODEX_API_KEY` and optional container URL configure Codex. `CodexSubstrate.preflight()` explicitly requires a Responses endpoint URL and API key. The setup guide says the Codex executor connects to a Responses API endpoint. That does not establish compatibility with Nebius Chat Completions.
- `config.provider_keys()` and OpenCode's pinned provider implementation/custom-provider config have not yet been exercised with Nebius credentials/model IDs in this audit. The source-level model prefix check does not prove that Nebius endpoint overrides, authorization variables, or all role routes work end to end. This remains phase 3 work after a standalone OpenAI Python SDK Chat Completions smoke test.
- No Nebius API call was made; no model ID was inferred. The user must select/confirm an exact current catalog ID (Nemotron preferred) before the smoke test.

## Windows compatibility patch

The only upstream working-tree modification is in `harness2/core/schedule.py::_write_summary`. It wraps the `fcntl` import in a `ModuleNotFoundError` fallback and defines a `WindowsFileLock` adapter using `portalocker.LOCK_EX`, `portalocker.LOCK_UN`, `portalocker.lock()`, and `portalocker.unlock()`. It preserves the existing summary lock/unlock call sites. This local patch is needed because `fcntl` is unavailable on Windows. It is preexisting and must remain unchanged unless a replacement is reviewed and approved.

Harness² `docs/SETUP.md` is Linux-first for benchmark setup (Debian/Ubuntu packages, shell setup, Docker, Google Cloud CLI) and says Python 3.12/3.13; it does not claim the full benchmark installation workflow is Windows supported. The source project’s small adapter/demo is Windows-oriented, but the official upstream demo and this audit do not validate every benchmark dependency on Windows.

## Official demo evidence inspected

`runs/official-demo-win/demo.json`:

```json
{
  "domain": "accounting",
  "n_tasks": 2,
  "done": 2,
  "failed": 0,
  "tasks": ["ledger-1: ok", "ledger-2: ok"],
  "execution_count": 14,
  "editor_calls": 28
}
```

The JSON also records `seed: null` and zero library entries before both tasks. The inspected `ledger-1` `agg` summary has `ok: true`, but `inv1`, `dom1`, and `agg1` all have `fell_back: true` because the proposal included `plugin/README.md`, `scripts/README.md`, `skills/README.md`, and `sub_agents/README.md`, which are not allowed editable paths in the current tree schema. Its `selection/agg1/selection.json` records a trivial selection of `agg1` at `k=1`; that does not establish that an edited harness was adopted. The run tree contains `agg` and `seq` namespaces with per-task summaries, selection JSON, trajectories/deliverables, reflection context, base and proposed harness trees, and execution artifacts. The demo is not a Nebius smoke test and does not show cross-task experience retrieval (both tasks report zero prior library entries).

## Current project prototype findings

Inspected `src/autodebug/harness_adapter.py`, `agent.py`, `executor.py`, `evaluator.py`, `main.py`, `pyproject.toml`, `tasks/`, `tests/`, and the official demo artifacts.

- `build_adapter(project_root, output_root)` currently constructs a local adapter class with `BenchSpec`, source-only `task_files()`, base harness, custom tree validation, and artifact helpers. It imports upstream types lazily.
- `run_harness2()` calls actual `harness2.core.schedule.run_domain(..., modes=("agg",))`, but its adapter/proposer wiring and output should be verified against exact upstream runtime behavior in phase 2A.
- `DebugProposer(DemoProposer)` implements scripted harness edits, candidate selection, and experience text. That is a deterministic test double, not an LLM.
- `repair_source()` handles only `calculate_average` and `signed_total` patterns and changes buggy task code through fixed AST checks. It is explicitly a deterministic teaching prototype, not a general solver.
- Current `execute()` copies source to an output directory but the deterministic repair path consumes task source and hidden test text in the adapter. A production solver must see only task instructions/source and observable tool output, while the evaluator retains hidden tests.
- `executor.run_tests()` uses a temporary directory and subprocess timeout but is not an OS sandbox; comments correctly warn against untrusted code.
- Current fixtures include `task_001` and `task_002`; the existing project test file is `tests/test_evaluator.py`.

## Phase 2A recommendation

Proceed only after explicit approval. Keep scope to one task, one `python-debugging` domain, `k=1`, and one real upstream recursion mode (`agg` or `seq`, selected for the experiment). Implement a `BenchmarkAdapter`-compatible adapter and invoke upstream `schedule.run_domain()` so Harness² owns recursion, selection, and library semantics. A deterministic proposer may be used solely as a clearly named integration test double to make harness-tree changes; it must not be described as an LLM. Keep solver behavior and evaluator responsibilities distinct, and inspect the generated summary, harnesses, candidate evidence, selection, trajectory/deliverable, reflection, and library artifacts before claiming the phase gate is met. Avoid expanding into live Nebius integration, model-backed solver work, multi-task transfer, or execution isolation in this phase.

## Commands and verification performed

Read-only inspection commands used PowerShell and Git, including:

- `git status --short --branch`, `git rev-parse --show-toplevel`, `git rev-parse HEAD` in the project context.
- `git -C upstream\harness2 status --short --branch`, `git -C upstream\harness2 rev-parse HEAD`, and `git diff -- harness2/core/schedule.py` from the upstream checkout.
- `python --version`, `python -c "import sys; print(sys.executable)"`, `.venv\Scripts\python.exe --version`, and `.venv\Scripts\python.exe -m pip list`.
- `rg --files`, targeted `rg -n` over Harness² source, `Get-Content` on the supplied instructions, architecture/plan, target project implementation, upstream contracts/config/docs, and `Get-ChildItem` on official demo artifacts.

No tests were run because this request was an audit-only phase. No model calls, installs, source edits, upstream patch changes, or ZIP creation were performed. The only change is this report.
