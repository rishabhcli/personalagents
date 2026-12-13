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


settings = Settings()
