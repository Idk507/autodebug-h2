"""Secret-safe Nebius Token Factory settings and Chat Completions client."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values
from openai import OpenAI


DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1"


@dataclass(frozen=True)
class NebiusSettings:
    """Resolved provider settings; the API key is excluded from repr output."""

    api_key: str = field(repr=False)
    base_url: str
    model: str

    @classmethod
    def load(
        cls,
        env_file: Path | None = None,
        *,
        environ: Mapping[str, str] | None = None,
        prefer_file: bool = False,
    ) -> "NebiusSettings":
        """Read explicit dotenv settings, with process environment taking precedence.

        `NEBIUS_MODEL_PRIMARY` is accepted for the user's existing configuration;
        `NEBIUS_MODEL` remains the preferred name.
        """
        file_values = dotenv_values(Path(env_file)) if env_file is not None else {}
        process_values = os.environ if environ is None else environ
        values = dict(process_values)
        file_values = {key: value for key, value in file_values.items() if value is not None}
        if prefer_file:
            values.update(file_values)
        else:
            values.update(file_values)
            values.update(process_values)

        api_key = str(values.get("NEBIUS_API_KEY") or "").strip()
        model = str(values.get("NEBIUS_MODEL") or values.get("NEBIUS_MODEL_PRIMARY") or "").strip()
        base_url = str(values.get("NEBIUS_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
        missing = [
            name
            for name, value in (("NEBIUS_API_KEY", api_key), ("NEBIUS_MODEL", model))
            if not value
        ]
        if missing:
            raise ValueError("Missing required Nebius setting(s): " + ", ".join(missing))
        if not base_url.startswith(("https://", "http://")):
            raise ValueError("NEBIUS_BASE_URL must be an HTTP(S) URL")
        return cls(api_key=api_key, base_url=base_url, model=model)


@dataclass(frozen=True)
class SmokeResult:
    """Sanitized metadata from a successful smoke request; response text is omitted."""

    configured_model: str
    response_model: str
    prompt_tokens: int | None
    completion_tokens: int | None


def create_client(settings: NebiusSettings) -> OpenAI:
    """Create the OpenAI SDK client for Nebius Token Factory Chat Completions."""
    return OpenAI(
        api_key=settings.api_key,
        base_url=settings.base_url,
        timeout=45,
        max_retries=0,
    )


def run_smoke(settings: NebiusSettings) -> SmokeResult:
    """Send one minimal Chat Completions request and return non-secret metadata."""
    response = create_client(settings).chat.completions.create(
        model=settings.model,
        messages=[{"role": "user", "content": "Reply with exactly: ok"}],
        max_tokens=16,
    )
    usage = response.usage
    return SmokeResult(
        configured_model=settings.model,
        response_model=str(response.model),
        prompt_tokens=getattr(usage, "prompt_tokens", None),
        completion_tokens=getattr(usage, "completion_tokens", None),
    )
