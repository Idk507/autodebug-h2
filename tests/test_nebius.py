"""Mocked and secret-redaction checks for the Nebius SDK integration."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from autodebug import nebius
from autodebug.main import main


def test_settings_load_primary_model_alias_and_hide_key(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "NEBIUS_API_KEY=test-secret\n"
        "NEBIUS_BASE_URL=https://tokenfactory.test/v1\n"
        "NEBIUS_MODEL_PRIMARY=vendor/test-model\n",
        encoding="utf-8",
    )

    settings = nebius.NebiusSettings.load(env_file, environ={}, prefer_file=True)

    assert settings.model == "vendor/test-model"
    assert settings.base_url == "https://tokenfactory.test/v1"
    assert "test-secret" not in repr(settings)


def test_process_environment_overrides_dotenv_by_default(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "NEBIUS_API_KEY=file-key\nNEBIUS_MODEL=file-model\n",
        encoding="utf-8",
    )

    settings = nebius.NebiusSettings.load(
        env_file,
        environ={"NEBIUS_API_KEY": "process-key", "NEBIUS_MODEL": "process-model"},
    )

    assert settings.api_key == "process-key"
    assert settings.model == "process-model"
    assert settings.base_url == nebius.DEFAULT_BASE_URL


def test_openai_sdk_chat_completion_request_is_configured(monkeypatch) -> None:
    calls = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            calls.append(("client", kwargs))
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self.create_completion)
            )

        @staticmethod
        def create_completion(**kwargs):
            calls.append(("completion", kwargs))
            return SimpleNamespace(
                model="vendor/test-model",
                usage=SimpleNamespace(prompt_tokens=4, completion_tokens=2),
            )

    monkeypatch.setattr(nebius, "OpenAI", FakeOpenAI)
    settings = nebius.NebiusSettings(
        api_key="test-secret",
        base_url="https://tokenfactory.test/v1",
        model="vendor/test-model",
    )

    result = nebius.run_smoke(settings)

    assert calls[0] == (
        "client",
        {
            "api_key": "test-secret",
            "base_url": "https://tokenfactory.test/v1",
            "timeout": 45,
            "max_retries": 0,
        },
    )
    assert calls[1][1]["model"] == "vendor/test-model"
    assert calls[1][1]["messages"] == [{"role": "user", "content": "Reply with exactly: ok"}]
    assert result.prompt_tokens == 4
    assert result.completion_tokens == 2


def test_smoke_cli_uses_explicit_env_file_and_never_prints_key(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    secret = "must-not-appear-in-output"
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"NEBIUS_API_KEY={secret}\n"
        "NEBIUS_BASE_URL=https://tokenfactory.test/v1\n"
        "NEBIUS_MODEL_PRIMARY=vendor/test-model\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        nebius,
        "run_smoke",
        lambda settings: nebius.SmokeResult(settings.model, settings.model, 4, 2),
    )

    assert main(["nebius-smoke", "--env-file", str(env_file)]) == 0
    output = capsys.readouterr().out
    record = json.loads(output)
    assert record["status"] == "success"
    assert record["configured_model"] == "vendor/test-model"
    assert secret not in output
