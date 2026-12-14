"""Bureau knobs, read from the environment at call time.

Keys are loaded from the repo's `.env` by `personalagents.config` (imported for its side effect)
and are never printed: every secret field is excluded from `repr`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

import personalagents.config  # noqa: F401  (loads .env into os.environ)

RUN_CEILINGS_USD = {"full": 8.0, "stage": 3.0, "small": 3.0, "bench": 1.0, "eval": 3.0}
TRAP_PATH_SUFFIXES = ("/offer/accept", "/pause", "/skip")


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, default)
    return value or None


@dataclass(frozen=True)
class BureauSettings:
    db_path: str = "runs/bureau.db"
    sandbox: str = "host"  # host | smol
    max_agents_alive: int = 300
    max_vms: int = 100  # S1: hypervisor cap ~128 VMs at 128 MB / 1 CPU
    max_browsers: int = 20
    browser_linger_s: float = 12.0  # keep a finished payment's browser on screen this long (0: close at once)
    swarm_policy: str = "flat"
    max_captains: int = 3
    max_workers: int = 6
    max_specialists: int = 12
    glm_high_verified: bool = False
    bedrock_run_ceiling_usd: float = 3.0
    bedrock_run_tokens: int = 2_000_000
    max_depth: int = 6
    max_fanout: int = 60
    lease_s: float = 90.0
    cap_cents: int = 30000
    sql_timeout_s: float = 5.0
    sql_max_rows: int = 200
    tool_output_chars: int = 6000
    # "<provider>:<model>"; providers: openai-responses (Responses API, needed for gpt-6.3-astra tools),
    # openai (Chat Completions), bedrock (Chat Completions on the Mantle endpoint).
    model_lead: str = "openai-responses:gpt-6.3-astra"
    model_verifier: str = "openai-responses:gpt-6.3-astra"
    model_helper: str = "bedrock:zai.glm-5"
    model_helper_alt: str = "bedrock:moonshotai.kimi-k2.5"
    model_executor: str = "bedrock:zai.glm-5"
    openai_day_ceiling_usd: float = 85.0
    run_mode: str = "small"  # key into RUN_CEILINGS_USD
    executor_mode: str = "http"  # http | browser | browser-payments
    gateway_host: str = "127.0.0.1"
    gateway_port: int = 8790
    public_base_url: str | None = None  # cloudflared URL for Notte browsers
    portal_port: int | None = None  # fixed loopback port for a long-lived tunnel (with public_base_url)
    openai_api_key: str | None = field(default=None, repr=False)
    bedrock_api_key: str | None = field(default=None, repr=False)
    bedrock_base_url: str = "https://bedrock-mantle.us-east-2.api.aws/v1"
    notte_api_key: str | None = field(default=None, repr=False)
    traceroot_api_key: str | None = field(default=None, repr=False)
    photon_api_key: str | None = field(default=None, repr=False)
    photon_project_id: str | None = field(default=None, repr=False)
    photon_shared_line: str | None = field(default=None, repr=False)
    approver_phone: str | None = field(default=None, repr=False)
    member_phones: str | None = field(default=None, repr=False)  # may message the hive, never approve

    @property
    def run_ceiling_usd(self) -> float:
        return RUN_CEILINGS_USD.get(self.run_mode, RUN_CEILINGS_USD["small"])

    @classmethod
    def from_env(cls, **overrides: object) -> BureauSettings:
        base = cls(
            db_path=_env("BUREAU_DB", cls.db_path) or cls.db_path,
            sandbox=_env("BUREAU_SANDBOX", cls.sandbox) or cls.sandbox,
            max_agents_alive=int(_env("BUREAU_MAX_AGENTS_ALIVE", str(cls.max_agents_alive)) or cls.max_agents_alive),
            max_vms=int(_env("BUREAU_MAX_VMS", str(cls.max_vms)) or cls.max_vms),
            max_browsers=int(_env("BUREAU_MAX_BROWSERS", str(cls.max_browsers)) or cls.max_browsers),
            browser_linger_s=float(_env("BUREAU_BROWSER_LINGER_S", str(cls.browser_linger_s)) or 0),
            swarm_policy=_env("BUREAU_SWARM_POLICY", "flat"),
            max_captains=int(os.getenv("BUREAU_MAX_CAPTAINS", "3")),
            max_workers=int(os.getenv("BUREAU_MAX_WORKERS", "6")),
            max_specialists=int(os.getenv("BUREAU_MAX_SPECIALISTS", str(cls.max_specialists))),
            glm_high_verified=os.getenv("BUREAU_GLM_HIGH_VERIFIED") == "1",
            bedrock_run_tokens=int(os.getenv("BUREAU_BEDROCK_RUN_TOKENS", "2000000")),
            bedrock_run_ceiling_usd=float(os.getenv("BUREAU_BEDROCK_RUN_USD", "3")),
            model_lead=_env("BUREAU_MODEL_LEAD", cls.model_lead) or cls.model_lead,
            model_verifier=_env("BUREAU_MODEL_VERIFIER", cls.model_verifier) or cls.model_verifier,
            model_helper=_env("BUREAU_MODEL_HELPER", cls.model_helper) or cls.model_helper,
            model_helper_alt=_env("BUREAU_MODEL_HELPER_ALT", cls.model_helper_alt) or cls.model_helper_alt,
            model_executor=_env("BUREAU_MODEL_EXECUTOR", cls.model_executor) or cls.model_executor,
            executor_mode=_env("BUREAU_EXECUTOR_MODE", cls.executor_mode) or cls.executor_mode,
            gateway_port=int(_env("BUREAU_GATEWAY_PORT", str(cls.gateway_port)) or cls.gateway_port),
            public_base_url=_env("BUREAU_PUBLIC_BASE_URL"),
            portal_port=int(_env("BUREAU_PORTAL_PORT", "0") or 0) or None,
            openai_api_key=_env("OPENAI_API_KEY"),
            bedrock_api_key=_env("BEDROCK_API_KEY"),
            bedrock_base_url=_env("BEDROCK_BASE_URL", cls.bedrock_base_url) or cls.bedrock_base_url,
            notte_api_key=_env("NOTTE_API_KEY"),
            traceroot_api_key=_env("TRACEROOT_API_KEY"),
            photon_api_key=_env("PHOTON_API_KEY"),
            photon_project_id=_env("PHOTON_PROJECT_ID"),
            photon_shared_line=_env("PHOTON_SHARED_LINE"),
            approver_phone=_env("APPROVER_PHONE"),
            member_phones=_env("MEMBER_PHONES"),
        )
        return replace(base, **overrides) if overrides else base

    def __post_init__(self):
        if self.swarm_policy not in ("flat", "tree", "adaptive"):
            raise ValueError("invalid swarm policy")
        if (
            min(self.max_workers, self.max_captains, self.max_vms, self.max_agents_alive) < 1
            or self.max_specialists < 0
        ):
            raise ValueError("invalid swarm capacity")

    def profile(self, tier):
        # effort, output limit, per-call timeout
        if self.swarm_policy != "flat":
            return {
                "lead": ("xhigh", 6000, 100),
                "captain": ("high", 4800, 75),
                "worker": ("medium", 3200, 45),
                "specialist": ("high" if self.glm_high_verified else None, 2400, 45),
                "verifier": ("low", 1800, 45),
                "executor": (None, 1200, 35),
            }[tier]
        return ("low", 2000, 120) if self.model_for(tier).startswith("openai-responses:") else (None, 600, 120)

    def model_for(self, role: str) -> str:
        return {
            "lead": self.model_lead if self.swarm_policy == "flat" else "openai-responses:gpt-6.3-astra",
            "captain": "openai-responses:gpt-6.2-sol",
            "worker": "openai-responses:gpt-6-luna",
            "specialist": "bedrock:zai.glm-5",
            "verifier": self.model_verifier,
            "helper": self.model_helper,
            "executor": self.model_executor,
        }.get(role, self.model_helper)
