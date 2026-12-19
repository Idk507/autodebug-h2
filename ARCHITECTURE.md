# AutoDebug-H² — Phase 1 Architecture and Integration Contract

**Status:** Phase 1 design complete; implementation not started.  
**Reviewed:** 2026-11-05  
**Upstream:** https://github.com/google-research/harness2  
**Goal:** A real Harness²-powered experimental Python debugging agent, not a scripted repair engine disguised as an AI agent.

## 1. Problem and outcome

Build an application that takes a Python bug report, executes a solver using a harness, captures its trace and patch, and makes those artifacts available to Harness² for evidence-based recursive harness improvement. In later phases, the solver must be a real LLM-backed coding agent running under a supported substrate. Phase 2 is deliberately **deterministic** so we can verify the upstream adapter contract before introducing model behavior and cost.

The experimental question is whether modifications to the **harness** (instructions, skills, tool guidance, scripts) improve a fixed model's performance on unseen debugging tasks. Changing the source code of a bug fixture is **task output**, not a harness change. Do not conflate these two editable surfaces.

## 2. Scope boundaries and design decisions

The application will **reuse** upstream `harness2.core.recursion`, `harness2.core.selection`, `harness2.core.schedule`, `harness2.core.library`, and `harness2.core.tree`. We will not implement lookalike Propose–Probe–Compose loops, a custom experience database, or a bespoke harness-selection algorithm. The application will provide a benchmark-style adapter, debugging tasks, execution integration, and independent post-run evaluation.

Phase 2 proves a single task path with a deterministic, intentionally limited proposer and executor. It is *not* evidence of autonomous debugging. Phase 3 supplies the real model-backed solver using OpenCode (preferred initial substrate), with Codex as a later option. No custom Azure OpenAI bridge will be invented before its endpoint compatibility and runtime configuration are verified.

The repository documents Linux and Python 3.12 for benchmark runs, and Python package metadata allows Python 3.12–3.13. On Windows use WSL2 Ubuntu as the proposed target. The official local demo does not require credentials; real model-backed benchmarking needs additional environment/configuration. The upstream Codex executor disables its sandbox; unrestricted execution is not acceptable for unknown Python code.

## 3. Architecture

```text
Task registry (source.py, user-facing task.md, public tests, sealed verification tests)
       |
       v
Custom AutoDebug BenchmarkAdapter  ----->  Supported substrate (OpenCode; later Codex)
       |                                         |
       | task_prompt(), task_files()              | materialize harness + execute solver
       | execute(), trajectory(), deliverables    |
       +----------------------+------------------+
                              |
                              v
                    Upstream Harness² core
             reference execution / propose / probe / compose
                              |
                              v
                candidate final outputs + selection
                              |
                              v
             adopted harness + per-domain experience library
                              |
                              v
                 independent sealed test evaluation
                              |
                              v
                  inspectable run artifacts/report
```

There are **two distinct test-related contracts**. The agent may inspect public tests when debugging. Sealed verification tests are never copied into the agent, proposer, selection, or experience workspace; they run independently after execution for evaluation. The absence of ground-truth answers during harness adaptation is a fundamental characteristic of the released method.

### Core responsibilities

**Task registry:** stable task identifiers, domain classification, explicit user request, source files, public tests, and a separately stored sealed verification suite. Task data never contains production secrets.

**Benchmark adapter:** translates task definitions into Harness² interface calls and returns genuine execution artifacts. It does not choose the winning harness or edit experience records directly.

**Substrate:** provides the editable `SurfaceSpec`; the model-backed phase will launch a supported coding runtime. A fake, one-method 'substrate' will not be called a full production agent executor.

**Task execution:** independent run directory per run ID, deterministic task seed, limited workspace, captured stdout/stderr/trajectory, and timeout/failure handling. Later phases require OS-level isolation rather than `subprocess` alone.

**Evaluation:** sealed test results and regression checks are used *after* candidate execution for independent reporting, never leaked to the model-backed selection context. A produced artifact is not automatically a correct fix.

**Run store:** durable namespaced records, source snapshot/hash, harness fingerprint, execution trace, final output, and errors; upstream owns its own namespace/summary rules.

## 4. Verified upstream integration contracts

These contracts were inspected from the upstream GitHub source on 2026-11-05. The file blob SHAs are provided to detect upstream changes, **not** a single repository commit pin. At Phase 2 start, resolve and pin one repository commit and verify the interfaces against that commit before installing.

### 4.1 `harness2.core.spec.BenchmarkAdapter`

Source: https://github.com/google-research/harness2/blob/main/harness2/core/spec.py  
Inspected file blob SHA: `e58d14852490b2d4ae3aa6da1c1c796e3e961b48`.

The adapter exposes `spec: BenchSpec` and `substrate: SubstrateLike`, and these methods:

| Method | Verified contract | Our implementation responsibility |
|---|---|---|
| `tasks(split="all") -> list[str]` | stable task IDs | Return deterministic, split-scoped fixture IDs |
| `domain_of(task_id) -> str` | domain grouping | e.g. `collections`, `arithmetic` |
| `task_prompt(task_id) -> str` | agent-facing task, no grading secrets | Describe observed failure and required behavior |
| `task_files(task_id) -> Path | None` | source materials | Return allowed workspace inputs only |
| `execute(task_id, harness_dir, run_id, *, timeout=None) -> Path` | one rollout, idempotent by run ID; `None` means base | Stage snapshot, execute, capture artifacts, return run dir |
| `delivered(run_dir) -> bool` | whether task produced a deliverable | Validate expected patch/source artifact presence |
| `trajectory(run_dir, *, obs_trunc) -> str` | shared `[ACTION]`, `[OBSERVATION]`, `[ERROR]` grammar | Render truthful tool/execution transcript |
| `deliverable_files(run_dir) -> dict[str,str]` | readable files, optionally supplied | Expose agent-authored patch/source artifacts |
| `deliverable_text(run_dir) -> str` | readable task result | Expose patch/explanation, never grading results |
| `base_harness() -> Path` | original editable harness directory | Return a fully valid surface tree |
| `validate_tree(tree: dict[str,str]) -> None` | raise `ValueError` for domain-specific invalid edits | Require invariant files/valid configurations |
| `score(run_dir, task_id) -> dict | None` | external judge path; `None` denotes judge failure | Independently evaluate without leaking tests |

### 4.2 `BenchSpec`, `BenchPrompts`, `ChannelSpec`

`BenchSpec` requires `name`, `runs_root`, `install_mode`, `prompts`, `channels`. Both `proposer` and `selector` channels are required. Optional fields include `leak_globs`, `allow_subagents`, `reserved_scripts`, `proposer_deliverables`, `state_deliverable`, and `obs_trunc`. `obs_trunc` must be >= 10,000. The observed `INSTALL_MODES` include `workspace_agents_md`, `home_dir_jinja`, `workspace_config`, `codex_root`. `ChannelSpec` restricts the available channel kinds to `claude_cli` or `opencode`, with provider-qualified model naming for OpenCode.

`RunView` has `label`, `run_id`, `run_dir`, `ok`, `delivered`, `cost_usd`, `wall_s`, and `error`. Crucially, the method's run view does not carry the grading score.

### 4.3 `SurfaceSpec` and the harness tree

Source: https://github.com/google-research/harness2/blob/main/harness2/core/tree.py

The editable harness is `dict[str,str]` of relative path -> content. `SurfaceSpec` owns always-on files, allowed skill/script/subagent/plugin paths, caps and validators. `tree.read_tree`, `tree.write_tree`, `tree.validate`, `tree.is_allowed` and `tree.normalize_rel` enforce surface-aware file management. The source rejects absolute/parent-escaping relative paths. Our adapter must write and validate **surface-compatible** files, not assume arbitrary `harness/skills/...` paths always work under both OpenCode and Codex.

For Phase 2 use the same `OpencodeSubstrate().surface()` convention as the official demo, including its required always-on files and valid `scripts/<name>.py` path. The demo's `OpencodeSubstrate` supplies a surface schema; its deterministic adapter executes Python directly and **does not** establish that model-backed OpenCode execution has been integrated.

### 4.4 The scheduler and recursion modes

Source: https://github.com/google-research/harness2/blob/main/harness2/core/schedule.py  
Inspected blob SHA: `293767e9e3c1d6bd81fd59a66988c9025bf3c2d8`.

Verified `run_domain(domain, task_ids, k, *, adapter, prop, runs_root, library_root, modes=("agg","seq"), seed=None, tag="", selector_prop=None, pool_policy="finals") -> dict`. The scheduler owns sequential task processing and the per-domain library. It calls `run_task`, maintains library histories, and returns task-level status counts. Never replace this with a custom loop.

Parallel recursion (`agg`) proposes `k` invariant plus `k` domain candidates and composes `k` finals from the shared evidence. Sequential recursion (`seq`) carries updates across `k` steps. The implementation budget is `4k` execution rollouts and `3k` improvement stages, plus selection/reflection. Start with `k=1` and one task.

### 4.5 `Proposer`, selection, and experience

Source: https://github.com/google-research/harness2/blob/main/harness2/demo.py  
Inspected blob SHA: `befb05a4c5d5d5a8e8dd16143ea0759ca1fc3ff6`.

The official demo subclasses `Proposer`; its deterministic `call(mission, context_dir, label, **kwargs) -> Reply` modifies `context/harness` on proposal stages, returns a `Reply` with an edited workspace, chooses anonymized candidates on `select.*` stages, and emits `<experience>` text on `experience.*` stages. **This scripted demo proposer is permitted for an interface smoke test only**, never for claims about autonomous debugging.

`selection.py` builds an anonymized pool of final outputs, not a hidden-test scored ranking. `library.py` stores the adopted full harness tree and `EXPERIENCE.md` per domain with an `INDEX.md`. Library experience is conditional on valid structured cue/lesson/evidence fields; do not assert every run necessarily yields an experience entry.

### 4.6 Source traceability

| Upstream module | Role | Inspected blob SHA |
|---|---|---|
| `core/spec.py` | Adapter contract | `e58d14852490b2d4ae3aa6da1c1c796e3e961b48` |
| `core/schedule.py` | Task/domain coordination | `293767e9e3c1d6bd81fd59a66988c9025bf3c2d8` |
| `core/recursion.py` | Propose/probe/compose | `0afe2140db2d5d1df4597a86832526d4ad680e90` |
| `core/selection.py` | Anonymized selection | `2cf04f50e35fd82d7abaea279a83b4a7eb4c2193` |
| `core/library.py` | Experience persistence | `39e50684b4044e483a3c16a447958044d4b5e6de` |
| `demo.py` | Deterministic working pattern | `befb05a4c5d5d5a8e8dd16143ea0759ca1fc3ff6` |
| `cli/demo.py` | Demo entry point | `2d957dba34890d76f5cf41cf5e31e4ebe79b6771` |

**Verification limit:** Source-level inspection completed. No upstream source was installed or executed as part of this phase, so runtime compatibility remains a Phase 2 gate.

## 5. Project structure — deliberately minimal

```text
autodebug-h2/
├── README.md
├── pyproject.toml                  # added Phase 2
├── docs/
│   ├── ARCHITECTURE.md             # this document
│   └── PHASE_02_ACCEPTANCE.md      # Phase 2 checklist
├── src/autodebug/
│   ├── __init__.py
│   ├── harness_adapter.py         # actual BenchmarkAdapter, Phase 2
│   ├── task_registry.py           # explicit tasks/splits, Phase 2
│   └── cli.py                     # Phase 2 integration command
├── tasks/
│   └── task_001/
│       ├── task.md
│       ├── buggy.py
│       └── test_public.py
├── sealed_tests/                   # OUTSIDE task_files and agent workspace
│   └── task_001/
│       └── test_hidden.py
├── tests/
│   ├── test_task_registry.py
│   └── test_adapter_contract.py
└── runs/                           # ignored generated artifacts
```

Avoid creating `agent.py`, `executor.py`, `evaluator.py`, or a plugin just to fill a template. Add these only after an observed interface/operational requirement. In the model-backed phase, separate a runtime launcher from the benchmark adapter only when it reduces real complexity.

## 6. Security and correctness requirements

A Python patch and a Harness² candidate script are both executable, untrusted code. Never execute either on a privileged workstation merely because they were authored by an LLM. Separate task source, sealed tests, harness candidates, execution outputs, and model credentials. Disallow direct access to sealed tests and external grading criteria in selection and proposer contexts. Phase 2 exercises only our controlled fixture and deterministic edits; even this should run in a disposable, unprivileged environment. Phase 3 requires stronger kernel/container/VM isolation with default-deny network, read-only task inputs, per-run writable directories, timeout, bounded resource usage, and no inherited provider secrets.

Source-only validation and `pytest` are not substitutes for sandboxing. Avoid the upstream Codex sandbox-disabled execution path for untrusted tasks until an independent isolation layer has been configured and verified.

All task executions need a stable `run_id`, path normalization, safe stdout/stderr capture, bounded output, and explicit failure statuses. Capture provenance for task snapshots and harness versions. Because the official experiment harness has its own resume behavior, avoid modifying fixture data in-place between runs or reusing run directories across materially different conditions.

## 7. Observability, cost, and scalability

For each rollout, retain timestamps, task ID, domain, execution status, elapsed time, harness fingerprint, artifact paths, and sanitized trace. For model-backed runs add model/version, token usage and reported cost where exposed. Initially store structured JSON and text artifacts locally. OpenTelemetry can be layered on later, not required to prove the Phase 2 contract.

To prevent runaway evaluation, set a single task, `k=1`, one domain and a short execution timeout. Work through observed correctness before introducing parallel worker scaling. Never interpret a model-backed experiment's ungraded final selection as a proven correctness score; score independently with sealed tests.

## 8. Architectural trade-offs

**Reuse upstream vs. fork:** Reuse the upstream core and implement the adapter. Fork only for a proven missing extension point. This keeps our project close to the published method but requires version pinning.

**Deterministic vs. LLM-backed Phase 2:** Deterministic demonstrates integration and failure handling with no credentials or nonreproducible model calls. It cannot demonstrate reasoning quality; that is a later phase.

**OpenCode vs. Codex:** Start with the OpenCode-defined surface because the official deterministic demo uses it. For the first model-backed run, confirm OpenCode provider configuration. Codex needs specific endpoint/bridge setup and has an upstream sandbox caveat.

**Public vs. sealed tests:** Public tests help the solver debug. Hidden tests reduce reward leakage but must be truly isolated from agent artifacts, not merely omitted from task instructions.

**Always-on instructions vs. scripts/skills:** Prefer targeted reusable procedures and deterministic helpers over ever-growing prompts, but validate every proposed artifact against `SurfaceSpec`.

## 9. Phase 1 completion criteria

Design is accepted when the adapter signature is source-verified; the difference between task code edits and harness edits is explicit; the upstream core and local responsibilities are separated; the source paths and version assumptions are recorded; the isolation boundary and sealed-test policy are defined; and Phase 2 has a small executable acceptance target. **These design gates are met here.** Runtime gates are intentionally not claimed.

## 10. Phase 2 contract and stop conditions

Phase 2 begins by checking out a fixed upstream commit, installing it into an isolated Python 3.12 environment, and running `harness2-demo --output runs/upstream-smoke --k 1`. Do not proceed if this fails. Then implement exactly one custom task and one adapter, using the demo's deterministic proposer pattern and `run_domain` with `modes=("agg",)` and `k=1`. No cloud model calls, no database, no UI, no multi-agent orchestration.

**Required evidence:**

1. The official demo succeeds in the pinned environment and its summary exists.
2. `isinstance(adapter, BenchmarkAdapter)` is true or an equivalent explicit interface inspection verifies every required member.
3. The adapter's base harness is valid on the selected `SurfaceSpec`.
4. The custom task runs once with the base harness and yields a truthful trajectory and deliverable.
5. Harness² itself performs candidate proposal, probing, composition, and selection. Evidence is visible in upstream run directories.
6. Errors propagate with actionable messages; no hidden-test leaks or uncontrolled host execution occur.
7. At least one adopted harness is inspectable; experience entries are verified conditionally, not assumed.
8. Tests pass in the pinned environment and the exact commands, package versions, and commit are captured in the Phase 2 report.

**Stop if** upstream APIs differ from these source-verified contracts, the demo cannot run, the agent/proposer workspace can reach sealed answers, or a proposed subprocess would require unsafe host execution. Resolve the blocker before expanding scope.

## 11. Primary references

- https://github.com/google-research/harness2
- https://github.com/google-research/harness2/blob/main/README.md
- https://github.com/google-research/harness2/blob/main/harness2/core/spec.py
- https://github.com/google-research/harness2/blob/main/harness2/core/schedule.py
- https://github.com/google-research/harness2/blob/main/harness2/core/recursion.py
- https://github.com/google-research/harness2/blob/main/harness2/core/tree.py
- https://github.com/google-research/harness2/blob/main/harness2/core/selection.py
- https://github.com/google-research/harness2/blob/main/harness2/core/library.py
- https://github.com/google-research/harness2/blob/main/harness2/demo.py
- https://github.com/google-research/harness2/blob/main/docs/SETUP.md
- https://github.com/google-research/harness2/blob/main/docs/EXPERIMENTS.md
