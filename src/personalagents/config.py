"""Load keys from the repo's .env (never commit it) and expose typed settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env", override=False)


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, default)
    return value or None


@dataclass(frozen=True)
class Settings:
    notte_api_key: str | None = _env("NOTTE_API_KEY")
    traceroot_api_key: str | None = _env("TRACEROOT_API_KEY")
    traceroot_host_url: str = _env("TRACEROOT_HOST_URL", "https://app.traceroot.ai")  # type: ignore[assignment]
    smol_api_key: str | None = _env("SMOL_API_KEY")
    smol_base_url: str = _env("SMOL_BASE_URL", "https://api.smolmachines.com")  # type: ignore[assignment]
    photon_api_key: str | None = _env("PHOTON_API_KEY")
    photon_project_id: str | None = _env("PHOTON_PROJECT_ID")
    photon_org_id: str | None = _env("PHOTON_ORG_ID")
    photon_base_url: str = _env("PHOTON_BASE_URL", "https://api.photon.codes")  # type: ignore[assignment]
    photon_api_version: str = "2026-07-01"
    primitive_api_key: str | None = _env("PRIMITIVE_API_KEY")
    primitive_base_url: str = _env("PRIMITIVE_BASE_URL", "https://api.primitive.dev")  # type: ignore[assignment]
    openai_api_key: str | None = _env("OPENAI_API_KEY")
    model: str = _env("MODEL", "gpt-6.3-astra")  # type: ignore[assignment]
    # AWS Bedrock: OpenAI-compatible Mantle endpoint (chat/completions only), billed to AWS credits.
    # Use: OpenAI(base_url=bedrock_base_url, api_key=bedrock_api_key), model=bedrock_model.
    # OpenAI GPT-6.x on Bedrock is denied for this account (support case 179718613300807);
    # bedrock_model_astra works once that clears.
    bedrock_api_key: str | None = _env("BEDROCK_API_KEY")
    bedrock_base_url: str = _env("BEDROCK_BASE_URL", "https://bedrock-mantle.us-east-2.api.aws/v1")  # type: ignore[assignment]
    bedrock_model: str = _env("BEDROCK_MODEL", "moonshotai.kimi-k2.5")  # type: ignore[assignment]
    bedrock_model_alt: str = _env("BEDROCK_MODEL_ALT", "openai.gpt-oss-120b")  # type: ignore[assignment]
    bedrock_model_code: str = _env("BEDROCK_MODEL_CODE", "qwen.qwen3-coder-480b-a35b-instruct")  # type: ignore[assignment]
    bedrock_model_large: str = _env("BEDROCK_MODEL_LARGE", "mistral.mistral-large-3-675b-instruct")  # type: ignore[assignment]
    bedrock_model_fast: str = _env("BEDROCK_MODEL_FAST", "nvidia.nemotron-super-3-120b")  # type: ignore[assignment]
    bedrock_model_astra: str = _env("BEDROCK_MODEL_ASTRA", "openai.gpt-6.3-astra")  # type: ignore[assignment]


settings = Settings()
