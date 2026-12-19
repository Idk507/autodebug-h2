"""Nebius Chat Completions adapter for Harness² proposer and debugging tasks."""
from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from .nebius import NebiusSettings, create_client
from .solver import solve_task


_ROLE_TOOLS = [
    {"type": "function", "function": {"name": "list_context_files", "description": "List the evidence files available in this Harness² session.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "read_context_file", "description": "Read one evidence file by its path relative to the session context directory.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "write_harness_file", "description": "Create or replace one allowed Harness² harness component. Never write task source or tests.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"], "additionalProperties": False}}},
]


def _role_audit_tag(label: str, mission: str, context_dir: Path | None) -> str:
    digest = hashlib.sha256(mission.encode("utf-8"))
    if context_dir and Path(context_dir).is_dir():
        root = Path(context_dir)
        for path in sorted(root.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            digest.update(str(path.relative_to(root)).replace("\\", "/").encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()[:10]


def create_nebius_proposers(settings: NebiusSettings, output_root: Path, *, client_factory=create_client):
    """Create separate Harness² improver and selector/reflection proposers.

    ChannelSpec currently permits `opencode` as the agentic proposer channel. This custom
    implementation satisfies the pinned Proposer.call/Reply contract with Nebius Chat
    Completions directly; it does not launch OpenCode or use its Responses API.
    """
    try:
        from harness2.core.proposer import Proposer, ProposerError, Reply
        from harness2.core.spec import ChannelSpec
        from harness2.core import tree as harness_tree
        from harness2.substrate.opencode import OPENCODE_SURFACE
    except ImportError as exc:
        raise RuntimeError("Install the pinned Harness² package before running this mode") from exc

    channel = ChannelSpec("opencode", "nebius/tokenfactory", effort="", timeout=180)
    output_root = Path(output_root).resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    class NebiusProposer(Proposer):
        """Harness² proposer protocol implemented over Nebius Chat Completions tools."""

        def __init__(self, audit_dir: Path):
            super().__init__(channel, audit_dir=audit_dir, attempts=1)
            self._editable_paths = ", ".join(OPENCODE_SURFACE.always_on)

        def call(self, mission, context_dir, label, *, system="", timeout=None,
                 max_attempts=None, harvest=None):
            del max_attempts
            started = time.monotonic()
            temp = Path(tempfile.mkdtemp(prefix="autodebug-h2-nebius-role-"))
            context = temp / "context"
            if context_dir and Path(context_dir).is_dir():
                shutil.copytree(context_dir, context, dirs_exist_ok=True)
            else:
                context.mkdir()
            audit_tag = _role_audit_tag(label, mission, context)
            messages = [
                {"role": "system", "content": (
                    "You are a Harness² role. Follow the role and output contract in the mission. "
                    "Use tools to inspect session evidence. You may write only valid Harness² "
                    "harness components under context/harness. Do not edit task source or tests. "
                    f"Editable always-on paths: {self._editable_paths}. Other editable forms are "
                    "skills/<name>/SKILL.md, skills/<name>/scripts/<file>, "
                    "sub_agents/<name>/AGENT.md, scripts/<lowercase_name>.py, and "
                    "plugin/<name>.ts. README.md stubs are read-only and are not components. "
                    "The selector must choose exactly one anonymized candidate. The reflection "
                    "role must produce evidence-grounded cue, lesson, and evidence fields. "
                    + (system.strip() + "\n\n" if system.strip() else "")
                )},
                {"role": "user", "content": mission},
            ]
            calls_used = 0
            requests_used = 0
            prompt_tokens = 0
            completion_tokens = 0
            final = ""
            error_type = ""
            client = client_factory(settings)
            try:
                for _turn in range(12):
                    requests_used += 1
                    try:
                        response = client.chat.completions.create(
                            model=settings.model, messages=messages, tools=_ROLE_TOOLS,
                            tool_choice="auto", max_tokens=4096,
                            timeout=timeout or channel.timeout,
                        )
                    except Exception as exc:
                        error_type = type(exc).__name__
                        break
                    choice = response.choices[0]
                    usage = getattr(response, "usage", None)
                    prompt_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
                    completion_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
                    message = choice.message
                    calls = list(message.tool_calls or [])
                    assistant = {"role": "assistant", "content": message.content}
                    if calls:
                        assistant["tool_calls"] = [{
                            "id": item.id, "type": "function",
                            "function": {"name": item.function.name, "arguments": item.function.arguments},
                        } for item in calls]
                    messages.append(assistant)
                    if not calls:
                        final = (message.content or "").strip()
                        break
                    for item in calls:
                        calls_used += 1
                        try:
                            args = json.loads(item.function.arguments or "{}")
                            result = self._tool(context, args, item.function.name, harness_tree, OPENCODE_SURFACE)
                        except (ValueError, TypeError, json.JSONDecodeError):
                            result = {"ok": False, "error": "Invalid or disallowed tool arguments."}
                        messages.append({"role": "tool", "tool_call_id": item.id,
                                         "content": json.dumps(result, ensure_ascii=False)})
                else:
                    error_type = "RoleTurnLimit"
            finally:
                client.close()

            if not final:
                self._audit_failure(label, audit_tag, mission, error_type or "EmptyReply", requests_used,
                                    calls_used, prompt_tokens, completion_tokens)
                shutil.rmtree(temp, ignore_errors=True)
                raise ProposerError(
                    f"[{label}] Nebius Chat Completions failed ({error_type or 'empty reply'})",
                    attempts=max(1, requests_used), cost_usd=0.0,
                )

            workspace = None
            if harvest:
                source = temp / harvest
                if source.is_dir():
                    # The pinned tree reader compares README stub paths with POSIX strings;
                    # on Windows it sees backslashes and reports these read-only files as
                    # rejected harness components. They are guidance placeholders, not edits.
                    for relative, _body in OPENCODE_SURFACE.stubs:
                        (source / relative).unlink(missing_ok=True)
                    safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)
                    workspace = output_root / "harvested" / f"{safe_label}-{time.time_ns()}"
                    workspace.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(source, workspace)
            shutil.rmtree(temp, ignore_errors=True)
            reply = Reply(label=label, text=final, ok=True, attempts=max(1, requests_used),
                          wall_s=round(time.monotonic() - started, 1), channel="nebius_chat_completions",
                          workspace=workspace)
            self._calls.append(reply)
            self._audit_role(label, audit_tag, mission, final, requests_used, calls_used,
                             prompt_tokens, completion_tokens, started)
            return reply

        @staticmethod
        def _tool(context, arguments, name, harness_tree, surface):
            if name == "list_context_files":
                files = sorted(str(p.relative_to(context)).replace("\\", "/")
                               for p in context.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
                return {"ok": True, "files": files[:300]}
            if name == "read_context_file":
                relative = str(arguments.get("path", "")).replace("\\", "/")
                if not relative or relative.startswith("/") or ".." in relative.split("/"):
                    return {"ok": False, "error": "Path must stay inside session context."}
                path = context / relative
                if not path.is_file():
                    return {"ok": False, "error": "Evidence file not found."}
                content = path.read_text(encoding="utf-8", errors="replace")
                if len(content) > 40_000:
                    return {"ok": False, "error": "Evidence file exceeds the 40000-character read limit."}
                return {"ok": True, "path": relative, "content": content}
            if name == "write_harness_file":
                relative = str(arguments.get("path", "")).replace("\\", "/")
                content = arguments.get("content")
                if not isinstance(content, str) or len(content) > 40_000:
                    return {"ok": False, "error": "Harness content must be text up to 40000 characters."}
                if not harness_tree.is_allowed(surface, relative):
                    return {"ok": False, "error": "Path is not an editable Harness² component."}
                target = context / "harness" / harness_tree.normalize_rel(relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                return {"ok": True, "path": relative, "characters": len(content)}
            return {"ok": False, "error": "Tool is not available."}

        def _audit_role(self, label, audit_tag, mission, final, requests, tool_calls,
                        prompt_tokens, completion_tokens, started):
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)
            safe += "-" + audit_tag
            directory = Path(self.audit_dir or output_root / "role-audit")
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{safe}.mission.md").write_text(mission, encoding="utf-8")
            (directory / f"{safe}.response.md").write_text(final, encoding="utf-8")
            (directory / f"{safe}.meta.json").write_text(json.dumps({
                "label": label, "provider": "nebius-token-factory-chat-completions",
                "model": settings.model, "requests": requests, "tool_calls": tool_calls,
                "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                "wall_s": round(time.monotonic() - started, 1), "cost_usd": None,
            }, indent=2) + "\n", encoding="utf-8")

        def _audit_failure(self, label, audit_tag, mission, error_type, requests, tool_calls,
                           prompt_tokens, completion_tokens):
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)
            safe += "-" + audit_tag
            directory = Path(self.audit_dir or output_root / "role-audit")
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{safe}.mission.md").write_text(mission, encoding="utf-8")
            (directory / f"{safe}.response.md").write_text(
                f"Role call failed ({error_type}); provider details were omitted.\n", encoding="utf-8"
            )
            (directory / f"{safe}.meta.json").write_text(json.dumps({
                "label": label, "provider": "nebius-token-factory-chat-completions",
                "model": settings.model, "requests": requests, "tool_calls": tool_calls,
                "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                "cost_usd": None, "error_type": error_type,
            }, indent=2) + "\n", encoding="utf-8")

    return NebiusProposer(output_root / "improver"), NebiusProposer(output_root / "selector-reflection")


class DebuggingBenchmarkAdapter:
    """Two task fixture adapter: Harness² owns prompt evolution and experience retrieval."""

    def __init__(self, project_root: Path, output_root: Path, settings: NebiusSettings):
        try:
            from harness2.core.spec import BenchPrompts, BenchSpec, ChannelSpec
            from harness2.core import tree as harness_tree
            from harness2.substrate.opencode import OPENCODE_SURFACE, OpencodeSubstrate
        except ImportError as exc:
            raise RuntimeError("Install the pinned Harness² package before running this mode") from exc
        self.root = Path(project_root).resolve()
        self.output_root = Path(output_root).resolve()
        self.settings = settings
        self.substrate = OpencodeSubstrate()
        channel = ChannelSpec("opencode", "nebius/tokenfactory", effort="", timeout=180)
        self.spec = BenchSpec(
            name="autodebug-nebius", runs_root=self.output_root / "h2-runs",
            install_mode="workspace_agents_md",
            prompts=BenchPrompts(work="Repair buggy Python source to satisfy its documented contract and public tests.", domain_word="debugging domain"),
            channels={"proposer": channel, "selector": channel},
            leak_globs=("hidden*.py", "*hidden*test*.py"),
            state_deliverable=False,
        )
        self._base = self.output_root / "base-harness"
        base_tree = {key: "" for key in OPENCODE_SURFACE.always_on}
        base_tree.update({
            "systemprompt.md": "You are a careful Python debugging agent. Read the task contract and public tests, make a minimal source repair, and run the available public tests.",
            "guardrails.md": "Only modify the task's buggy.py. Do not inspect hidden tests, environment secrets, or files outside the task workspace. Report test results accurately.",
            "tool_descriptions/tool_guidance.md": "Use read_task_file to inspect public source and tests, write_source to submit a complete syntactically valid buggy.py, and run_public_tests to verify it.",
        })
        harness_tree.write_tree(OPENCODE_SURFACE, base_tree, self._base, stubs=True)

    def tasks(self, split: str = "all") -> list[str]:
        del split
        return sorted(p.name for p in (self.root / "tasks").glob("task_*")
                      if (p / "buggy.py").is_file() and (p / "test_buggy.py").is_file())

    def domain_of(self, task_id: str) -> str:
        self._task_dir(task_id)
        return "python-debugging"

    def task_prompt(self, task_id: str) -> str:
        source = (self._task_dir(task_id) / "buggy.py").read_text(encoding="utf-8")
        docs = [ast.get_docstring(node) for node in ast.walk(ast.parse(source))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node)]
        contract = " ".join(docs)
        return ("Repair buggy.py. Preserve its public function signature and unrelated behavior. "
                + (f"Documented contract: {contract}" if contract else "Use the public tests to infer expected behavior."))

    def task_files(self, task_id: str) -> Path:
        source = self._task_dir(task_id)
        parent = self.output_root / "public-source" / task_id
        parent.mkdir(parents=True, exist_ok=True)
        target = Path(tempfile.mkdtemp(prefix="source-", dir=parent))
        for filename in ("buggy.py", "test_buggy.py"):
            shutil.copy2(source / filename, target / filename)
        return target

    def execute(self, task_id: str, harness_dir: Path | None, run_id: str, *, timeout: int | None = None) -> Path:
        from harness2.core import tree as harness_tree
        from harness2.substrate.opencode import OPENCODE_SURFACE
        task_dir = self._task_dir(task_id)
        tree = harness_tree.read_tree(OPENCODE_SURFACE, harness_dir or self._base)
        harness_prompt = "\n\n".join(f"## {path}\n{content}" for path, content in sorted(tree.items()))
        max_seconds = min(max(int(timeout or 20), 1), 120)
        artifacts = self.output_root / "solver-runs" / re.sub(r"[^A-Za-z0-9_.-]", "_", run_id)
        result = solve_task(self.root, task_id, self.settings, artifacts,
                            test_timeout=max_seconds, task_prompt=self.task_prompt(task_id),
                            harness_prompt=harness_prompt)
        run_dir = Path(result.source_path).parent
        shutil.copy2(result.source_path, run_dir / "answer.txt")
        events = json.loads(Path(result.trajectory_path).read_text(encoding="utf-8"))
        lines = []
        for event in events:
            if "turn" in event:
                lines.append(f"[ACTION] Harness solver turn {event['turn']}")
                for tool in event.get("tools", []):
                    lines.append(f"[OBSERVATION] {tool.get('name')}: {json.dumps(tool.get('result', tool.get('error', '')), ensure_ascii=False)}")
            elif "result" in event:
                lines.append(f"[OBSERVATION] Final public test result: {json.dumps(event['result'])}")
        (run_dir / "trajectory.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return run_dir

    def delivered(self, run_dir: Path) -> bool:
        return (Path(run_dir) / "answer.txt").is_file()

    def trajectory(self, run_dir: Path, *, obs_trunc: int) -> str:
        return (Path(run_dir) / "trajectory.md").read_text(encoding="utf-8")[:obs_trunc]

    def deliverable_text(self, run_dir: Path) -> str:
        return (Path(run_dir) / "answer.txt").read_text(encoding="utf-8")

    def deliverable_files(self, run_dir: Path) -> dict[str, str]:
        return {"buggy.py": self.deliverable_text(run_dir)}

    def base_harness(self) -> Path:
        return self._base

    def validate_tree(self, tree: dict[str, str]) -> None:
        from harness2.core import tree as harness_tree
        from harness2.substrate.opencode import OPENCODE_SURFACE
        harness_tree.validate(OPENCODE_SURFACE, tree)

    def score(self, run_dir: Path, task_id: str) -> dict:
        del task_id
        events = json.loads((Path(run_dir) / "trajectory.json").read_text(encoding="utf-8"))
        final = next((event["result"] for event in reversed(events) if "result" in event), {})
        return {"public_tests_passed": bool(final.get("public_tests_passed")),
                "public_test_returncode": final.get("public_test_returncode")}

    def _task_dir(self, task_id: str) -> Path:
        if not re.fullmatch(r"task_[A-Za-z0-9_-]+", task_id):
            raise ValueError("task_id must be a task_* fixture identifier")
        path = (self.root / "tasks" / task_id).resolve()
        if self.root not in path.parents or not (path / "buggy.py").is_file() or not (path / "test_buggy.py").is_file():
            raise ValueError(f"task fixture is unavailable: {task_id}")
        return path


def run_harness2_nebius(
    project_root: Path, output_root: Path, settings: NebiusSettings, *,
    k: int = 1, task_ids: list[str] | None = None,
) -> dict:
    """Run real Harness² recursion, selection, reflection, and per-domain library on fixtures."""
    from harness2.core.schedule import run_domain
    adapter = DebuggingBenchmarkAdapter(project_root, output_root, settings)
    improver, selector = create_nebius_proposers(settings, Path(output_root) / "role-audit")
    selected_tasks = adapter.tasks() if task_ids is None else list(task_ids)
    unknown = sorted(set(selected_tasks) - set(adapter.tasks()))
    if unknown or not selected_tasks:
        raise ValueError(f"unknown or empty task selection: {unknown or selected_tasks}")
    return run_domain(
        "python-debugging", selected_tasks, k, adapter=adapter, prop=improver,
        selector_prop=selector, runs_root=adapter.spec.runs_root,
        library_root=Path(output_root) / "experience-library", modes=("agg",),
    )
