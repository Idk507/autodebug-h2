# Nebius + Harness² Experiment Report

Date: 2026-12-02 (Asia/Calcutta)

## Provider and role routing

The configured model was `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`. A standalone
OpenAI SDK Chat Completions smoke request and two live debugging solves succeeded
earlier in this session. The solver and Harness² improver use distinct clients and
prompts. The improver implements the pinned Harness² `Proposer.call()` / `Reply`
contract over Nebius Chat Completions and can write only allowed harness files.
The debugging solver edits only a temporary `buggy.py`; its public tests execute
in the Docker runner. The distinct selector/reflection proposer is passed through
Harness²'s `selector_prop` argument. Pinned `run_domain`, recursion, selection,
reflection, and `Library` remain the owners of those semantics.

This route does not launch OpenCode and does not call a Responses API. The
`ChannelSpec.kind="opencode"` value is required by the pinned Harness² spec; the
custom proposer sends requests directly to Chat Completions. Its role audit records
token counts and leaves USD cost unknown. Harness²'s numeric cost ledger is not a
provider-billing report for this route.

## Verified solver results

The two public fixtures were solved in separate live Nebius calls. In each case the
model read the public files, wrote a candidate, and ran the public tests in Docker.

| Fixture | Result | Evidence |
|---|---|---|
| `task_001` | 2/2 public tests passed | `runs/phase4-live/solver/task_001/patch.diff`, `trajectory.json` |
| `task_002` | 2/2 public tests passed | `runs/phase6-live/solver/task_002/patch.diff`, `trajectory.json` |

The original fixture files were not modified. These are public-fixture results,
not hidden-test or benchmark-wide accuracy claims.

## Isolation

Built `autodebug-h2-test-runner:py312` from
`docker/solver-runner/Dockerfile`. Docker reported a 106-byte build context after
`.dockerignore` excluded everything except the Dockerfile, so `.env` was not sent
to the build daemon. A direct isolated run against the original `task_001` passed
`test_normal` and failed `test_empty` with the expected `ZeroDivisionError`.

The runner uses a no-network container, read-only task mount and root filesystem,
non-root UID, dropped capabilities, no-new-privileges, and memory/CPU/PID limits.
This is defense in depth, not a hardened multi-tenant sandbox. Hidden tests are
not included in the task workspace; a separate hidden-test evaluator is not part
of the current implementation.

## Harness² domain runs

The two-task `k=1` domain run completed both fixtures with zero stage fallbacks:

- Summaries: `runs/phase6-transfer-clean/harness2-nebius/h2-runs/autodebug-nebius-oc-agg1/task_001/summary.json` and the corresponding `task_002/summary.json`.
- Both task records reported `status: ok`; each selected one delivered solver output.
- `library_entries_before.agg` was `0` for both tasks. Reflection returned `NO_ENTRY` for task 1 because all candidate harnesses and trajectories were identical; task 2 therefore had no earlier experience entry to retrieve.

A separate `k=2` run exercised the actual selector and reflection roles with two
solver candidates. It completed with zero stage fallbacks, selected one of two
outputs, and reflection returned `NO_ENTRY` because the candidates and harnesses
were identical. See
`runs/phase6-selector-clean/harness2-nebius/h2-runs/autodebug-nebius-oc-agg2/task_001/summary.json`
and `runs/phase6-selector-clean/harness2-nebius/role-audit/selector-reflection/`.

This validates the multi-task Harness² adapter, role routing, recursion, selector,
reflection, and library plumbing. It does **not** demonstrate successful
experience transfer: the two included bugs are simple, the base harness solved
each, and the model correctly declined to store an unsupported lesson.

## Latest provider check

The final attempt to repeat the two-task Harness² run failed at the proposer role,
and the separate secret-safe smoke command returned HTTP 401. The current
`.env` is therefore rejected by Nebius at this time. Earlier successful calls
prove that the implementation worked with a valid key; they do not establish the
current credential is still valid. The final local test suite passed after the
adapter and audit changes, but the latest source revision could not be rechecked
against Nebius because of this 401.

## Verification commands

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m compileall -q src
docker build -t autodebug-h2-test-runner:py312 -f docker/solver-runner/Dockerfile .
```

Final local result: `24 passed`; compileall and Docker image build succeeded.
