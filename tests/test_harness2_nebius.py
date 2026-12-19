from pathlib import Path
from types import SimpleNamespace

import pytest

from autodebug.harness2_nebius import DebuggingBenchmarkAdapter, create_nebius_proposers
from autodebug.nebius import NebiusSettings


def _settings():
    return NebiusSettings("test-secret", "https://tokenfactory.test/v1", "vendor/test-model")


def test_adapter_maps_two_public_tasks_to_one_harness2_domain(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    adapter = DebuggingBenchmarkAdapter(root, tmp_path, _settings())

    assert adapter.tasks() == ["task_001", "task_002"]
    assert adapter.domain_of("task_001") == adapter.domain_of("task_002") == "python-debugging"
    assert "empty inputs" in adapter.task_prompt("task_001")
    assert "debits and credits" in adapter.task_prompt("task_002")
    files = adapter.task_files("task_001")
    assert sorted(path.name for path in files.iterdir()) == ["buggy.py", "test_buggy.py"]
    another = adapter.task_files("task_001")
    assert another != files
    assert (files / "buggy.py").read_bytes() == (another / "buggy.py").read_bytes()


def test_proposer_routes_chat_completion_and_harvests_harness(tmp_path: Path) -> None:
    class Client:
        def __init__(self):
            self.requests = []
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **kwargs):
            self.requests.append(kwargs)
            message = SimpleNamespace(content="Harness evidence inspected.", tool_calls=[])
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        def close(self):
            pass

    client = Client()
    def factory(settings):
        assert settings.model == "vendor/test-model"
        return client

    first, second = create_nebius_proposers(_settings(), tmp_path / "audit", client_factory=factory)
    assert first is not second
    context = tmp_path / "context"
    harness = context / "harness"
    harness.mkdir(parents=True)
    (harness / "systemprompt.md").write_text("prompt", encoding="utf-8")
    from harness2.substrate.opencode import OPENCODE_SURFACE
    for relative, body in OPENCODE_SURFACE.stubs:
        placeholder = harness / relative
        placeholder.parent.mkdir(parents=True, exist_ok=True)
        placeholder.write_text(body, encoding="utf-8")
    reply = first.call("Inspect and improve the harness.", context, "refine.agg1", harvest="context/harness")

    assert reply.ok is True
    assert reply.channel == "nebius_chat_completions"
    assert reply.workspace is not None
    assert (reply.workspace / "systemprompt.md").read_text(encoding="utf-8") == "prompt"
    assert not any((reply.workspace / relative).exists() for relative, _ in OPENCODE_SURFACE.stubs)
    assert client.requests[0]["model"] == "vendor/test-model"
    assert first.spec == second.spec
    other_context = tmp_path / "other-context"
    (other_context / "harness").mkdir(parents=True)
    (other_context / "harness" / "systemprompt.md").write_text("different", encoding="utf-8")
    first.call("Same mission", other_context, "repeat.label")
    first.call("Same mission", context, "repeat.label")
    assert len(list((tmp_path / "audit" / "improver").glob("repeat.label-*.meta.json"))) == 2


def test_harness_tools_reject_task_source_and_path_traversal(tmp_path: Path) -> None:
    first, _ = create_nebius_proposers(_settings(), tmp_path / "audit")
    from harness2.core import tree as harness_tree
    from harness2.substrate.opencode import OPENCODE_SURFACE

    context = tmp_path / "ctx"
    context.mkdir()
    tool = type(first)._tool
    assert tool(context, {"path": "../../.env"}, "read_context_file", harness_tree, OPENCODE_SURFACE)["ok"] is False
    assert tool(context, {"path": "tasks/task_001/buggy.py", "content": "x"},
                "write_harness_file", harness_tree, OPENCODE_SURFACE)["ok"] is False
    result = tool(context, {"path": "scripts/helper.py", "content": "print('ok')"},
                  "write_harness_file", harness_tree, OPENCODE_SURFACE)
    assert result["ok"] is True
    assert (context / "harness" / "scripts" / "helper.py").is_file()
