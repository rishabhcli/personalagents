"""LLM router: every model call from every agent goes through `LLMRouter.chat`.

Providers (model strings are "<provider>:<model>", see settings.py):
  openai-responses  Responses API (gpt-6.3-astra only does function tools there); history is translated.
  openai            Chat Completions (reasoning_effort="none" when tools are sent).
  bedrock           Chat Completions on the Mantle endpoint.
Each call writes one `llm_usage` row through `ledger`. Budget ceilings are checked before the call.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import openai
from openai import AsyncOpenAI

from personalagents.bureau.settings import BureauSettings

from .compute import BudgetExceeded

# USD per 1M tokens: (input, cached input, output); cache writes are billed at CACHE_WRITE_PRICES.
PRICES: dict[str, tuple[float, float, float]] = {"gpt-6.3-astra": (8.00, 0.40, 40.00)}
CACHE_WRITE_PRICES: dict[str, float] = {"gpt-6.3-astra": 10.00}

SEMAPHORES = {"openai": 50, "bedrock": 64}
BEDROCK_TIMEOUT_S = 8.0
HOT_FRACTION = 0.70
_DSML = re.compile(r"<｜DSML｜.*", re.DOTALL)
_FAILOVER_ERRORS = (
    openai.AuthenticationError,
    openai.NotFoundError,
    openai.BadRequestError,
    openai.APITimeoutError,
    openai.PermissionDeniedError,
    openai.RateLimitError,
    openai.InternalServerError,
    openai.APIConnectionError,
)


PRICES.update(
    {
        "gpt-6.2-sol": (2.0, 0.1, 10.0),
        "gpt-6-luna": (0.1, 0.01, 0.5),
        "zai.glm-5": (1.0, 1.0, 3.2),
        "moonshotai.kimi-k2.5": (0.60, 0.60, 3.0),
    }
)
CACHE_WRITE_PRICES.update({"gpt-6.2-sol": 2.5, "gpt-6-luna": 0.125})


def split_model(spec: str) -> tuple[str, str]:
    provider, _, model = spec.partition(":")
    return provider, model


def compute_cost(model: str, tokens_in: int, tokens_cached: int, tokens_out: int, cache_write: int = 0) -> float:
    p = PRICES.get(model)
    if p is None:
        raise BudgetExceeded(f"unpriced route {model}")
    ordinary = max(tokens_in - tokens_cached - cache_write, 0)
    write = CACHE_WRITE_PRICES.get(model, p[0])
    return (ordinary * p[0] + tokens_cached * p[1] + cache_write * write + tokens_out * p[2]) / 1e6


# ------------------------------------------------------------------------------- Responses translation


def to_responses_input(messages: list[dict]) -> tuple[str | None, list[dict]]:
    """Chat Completions history -> (instructions, Responses input items)."""
    system: list[str] = []
    items: list[dict] = []
    for m in messages:
        role, content = m.get("role"), m.get("content")
        if role in ("system", "developer"):
            if content:
                system.append(content if isinstance(content, str) else json.dumps(content))
        elif role == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": content or ""})
        elif role == "assistant":
            if content:
                items.append({"role": "assistant", "content": content})
            for tc in m.get("tool_calls") or []:
                fn = tc["function"]
                items.append(
                    {"type": "function_call", "call_id": tc["id"], "name": fn["name"], "arguments": fn["arguments"]}
                )
        else:
            items.append({"role": role, "content": content or ""})
    return ("\n\n".join(system) or None), items


def to_responses_tools(tools: list[dict]) -> list[dict]:
    out = []
    for t in tools:
        f = t.get("function", t)
        out.append(
            {
                "type": "function",
                "name": f["name"],
                "description": f.get("description", ""),
                "parameters": f.get("parameters", {"type": "object", "properties": {}}),
                "strict": f.get("strict", False),
            }
        )
    return out


def from_responses_output(output: list[Any]) -> dict:
    """Responses output items -> Chat Completions assistant message."""
    texts: list[str] = []
    calls: list[dict] = []
    for item in output:
        kind = getattr(item, "type", None)
        if kind == "function_call":
            calls.append(
                {"id": item.call_id, "type": "function", "function": {"name": item.name, "arguments": item.arguments}}
            )
        elif kind == "message":
            for part in item.content or []:
                if getattr(part, "type", None) == "output_text":
                    texts.append(part.text)
    return {"role": "assistant", "content": "".join(texts) or None, "tool_calls": calls or None}


def _clean_message(msg: dict, validate_args: bool) -> dict:
    if msg.get("content"):
        msg["content"] = _DSML.sub("", msg["content"]).strip() or None
    if validate_args:
        for tc in msg.get("tool_calls") or []:
            try:
                json.loads(tc["function"]["arguments"] or "{}")
            except (ValueError, TypeError):
                # truncated JSON args (kimi). Reported at top level so history never carries it back to a provider
                # (callers pop "_invalid_tool_call_ids"; sanitize_history strips it anyway).
                msg.setdefault("_invalid_tool_call_ids", []).append(tc["id"])
    return msg


def sanitize_history(messages: list[dict]) -> list[dict]:
    """Keep only strict Chat Completions keys so a returned message can be appended to history as-is."""
    out: list[dict] = []
    for m in messages:
        role = m.get("role")
        clean: dict[str, Any] = {"role": role}
        if role == "tool":
            clean["tool_call_id"] = m["tool_call_id"]
        if m.get("content") is not None or not m.get("tool_calls"):
            clean["content"] = m.get("content") if m.get("content") is not None else ""
        if m.get("name"):
            clean["name"] = m["name"]
        if role == "assistant" and m.get("tool_calls"):
            clean["tool_calls"] = [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]},
                }
                for tc in m["tool_calls"]
            ]
        out.append(clean)
    return out


# ------------------------------------------------------------------------------------------- router


class LLMRouter:
    def __init__(
        self,
        settings: BureauSettings,
        ledger: Callable[[dict], None],
        spent_usd: Callable[[str], float],
        client_factory: Callable[[str], AsyncOpenAI] | None = None,
        compute=None,
        broker=None,
    ):
        self.settings = settings
        self.compute, self.broker = compute, broker
        self.last_route = {}
        self.ledger = ledger
        self.spent_usd = spent_usd
        self._factory = client_factory or self._default_client
        self._clients: dict[str, AsyncOpenAI] = {}
        self._sems: dict[str, asyncio.Semaphore] = {}

    def _default_client(self, provider: str) -> AsyncOpenAI:
        s = self.settings
        if provider == "bedrock":
            return AsyncOpenAI(api_key=s.bedrock_api_key, base_url=s.bedrock_base_url, max_retries=3, timeout=120)
        return AsyncOpenAI(api_key=s.openai_api_key, max_retries=3, timeout=120)

    def _client(self, provider: str) -> AsyncOpenAI:
        key = "bedrock" if provider == "bedrock" else "openai"
        if key not in self._clients:
            self._clients[key] = self._factory(key)
        return self._clients[key]

    def _sem(self, provider: str) -> asyncio.Semaphore:
        key = "bedrock" if provider == "bedrock" else "openai"
        if key not in self._sems:
            self._sems[key] = asyncio.Semaphore(SEMAPHORES[key])
        return self._sems[key]

    async def aclose(self):
        for client in self._clients.values():
            await client.close()

    # -- policy
    def _pick_model(self, role: str) -> str:
        spec = self.settings.model_for(role)
        if self.settings.swarm_policy == "flat" and role == "verifier" and split_model(spec)[0].startswith("openai"):
            if self.spent_usd("openai_run") > HOT_FRACTION * self.settings.run_ceiling_usd:
                return self.settings.model_helper
        return spec

    def _check_budget(self, provider: str) -> None:
        if not provider.startswith("openai"):
            return
        if self.spent_usd("openai_day") >= self.settings.openai_day_ceiling_usd:
            raise BudgetExceeded("OpenAI day ceiling reached")
        if self.spent_usd("openai_run") >= self.settings.run_ceiling_usd:
            raise BudgetExceeded(f"run ceiling reached for mode {self.settings.run_mode}")

    @staticmethod
    def _should_fail_over(e: Exception) -> bool:
        if not isinstance(e, _FAILOVER_ERRORS):
            return False
        return getattr(e, "code", None) != "invalid_api_key"  # a bad key stops everything

    # -- public
    async def chat(self, agent_id: str, role: str, messages: list[dict], tools: list[dict]) -> dict:
        spec = self._pick_model(role)
        provider, model = split_model(spec)
        self._check_budget(provider)
        can_fail_over = (
            self.settings.swarm_policy == "flat"
            and role in ("helper", "executor")
            and spec != self.settings.model_helper_alt
        )
        try:
            return await self._call(agent_id, role, provider, model, messages, tools, short_timeout=can_fail_over)
        except Exception as e:
            if not (can_fail_over and self._should_fail_over(e)):
                raise
        if self.broker:
            self.broker.emit(
                "route.fallback",
                agent_id,
                reason="provider_error",
                requested=spec,
                selected=self.settings.model_helper_alt,
            )
        provider, model = split_model(self.settings.model_helper_alt)
        self._check_budget(provider)
        return await self._call(agent_id, role, provider, model, messages, tools, short_timeout=False)

    async def _call(
        self,
        agent_id: str,
        role: str,
        provider: str,
        model: str,
        messages: list[dict],
        tools: list[dict],
        short_timeout: bool,
    ) -> dict:
        client = self._client(provider)
        if provider == "bedrock" and short_timeout:
            client = client.with_options(timeout=BEDROCK_TIMEOUT_S, max_retries=0)
        effort, limit, timeout = self.settings.profile(role)
        if self.settings.swarm_policy != "flat" or self.compute:
            client = client.with_options(
                timeout=BEDROCK_TIMEOUT_S if short_timeout and provider == "bedrock" else timeout, max_retries=0
            )
        async with self._sem(provider):
            if self.broker and self.broker.swarm:
                self.broker.swarm.check_live(agent_id)
            if self.compute:
                # Byte count plus framing deliberately overestimates text tokens.
                upper = len(json.dumps([messages, tools]).encode()) + 128 * (len(messages) + len(tools) + 1)
                if upper > 272000:
                    raise BudgetExceeded("compact the conversation before long-context pricing")
                maximum = compute_cost(model, upper, 0, limit, cache_write=upper)
                ticket = self.compute.reserve(provider, maximum, role in ("executor", "verifier"), upper + limit)
            t0 = time.perf_counter()
            if provider == "openai-responses":
                msg, usage = await self._responses(client, role, model, messages, tools)
            else:
                msg, usage = await self._completions(client, provider, role, model, messages, tools)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        tin, cached, tout, written = usage
        cost = compute_cost(model, tin, cached, tout, written)
        if self.compute and (tin or tout):
            self.compute.settle(ticket, cost, tin + tout)
        self.last_route[agent_id] = (provider + ":" + model, effort)
        self.ledger(
            {
                "agent_id": agent_id,
                "role": role,
                "provider": provider,
                "model": model,
                "tokens_in": tin,
                "tokens_cached": cached,
                "tokens_out": tout,
                "cost_usd": cost,
                **({"tier": role, "effort": effort} if self.broker else {}),
                "latency_ms": latency_ms,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
        msg = _clean_message(msg, validate_args=provider == "bedrock")
        if msg.get("tool_calls") is None:
            msg.pop("tool_calls", None)
        return msg

    async def _responses(
        self, client: AsyncOpenAI, role: str, model: str, messages: list[dict], tools: list[dict]
    ) -> tuple[dict, tuple[int, int, int, int]]:
        instructions, items = to_responses_input(sanitize_history(messages))
        kw: dict[str, Any] = {
            "model": model,
            "input": items,
            "reasoning": {"effort": self.settings.profile(role)[0] or "low"},
            "max_output_tokens": self.settings.profile(role)[1],
            "prompt_cache_key": f"bureau-{role}",
        }
        if instructions:
            kw["instructions"] = instructions
        if tools:
            kw["tools"] = to_responses_tools(tools)
            kw["parallel_tool_calls"] = True
        r = await client.responses.create(**kw)
        u = r.usage
        usage = (0, 0, 0, 0)
        if u is not None:
            d = u.input_tokens_details
            usage = (
                u.input_tokens,
                (d.cached_tokens or 0) if d else 0,
                u.output_tokens,
                (getattr(d, "cache_write_tokens", 0) or 0) if d else 0,
            )
        return from_responses_output(list(r.output)), usage

    async def _completions(
        self, client: AsyncOpenAI, provider: str, role: str, model: str, messages: list[dict], tools: list[dict]
    ) -> tuple[dict, tuple[int, int, int, int]]:
        kw: dict[str, Any] = {"model": model, "messages": sanitize_history(messages)}
        if tools:
            kw["tools"] = tools
        if provider == "bedrock":
            kw["max_completion_tokens"] = self.settings.profile(role)[1]
            if role == "specialist" and self.settings.glm_high_verified:
                kw["reasoning_effort"] = "high"
            if tools:
                kw["tool_choice"] = "auto"
                kw["parallel_tool_calls"] = True
        else:
            kw["prompt_cache_key"] = f"bureau-{role}"
            if self.compute:
                kw["max_completion_tokens"] = self.settings.profile(role)[1]
            if tools:
                kw["reasoning_effort"] = "none"
        r = await client.chat.completions.create(**kw)
        m = r.choices[0].message
        calls = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in (m.tool_calls or [])
            if tc.type == "function"
        ]
        msg = {"role": "assistant", "content": m.content or None, "tool_calls": calls or None}
        u = r.usage
        usage = (0, 0, 0, 0)
        if u is not None:
            d = u.prompt_tokens_details
            usage = (
                u.prompt_tokens,
                (d.cached_tokens or 0) if d else 0,
                u.completion_tokens,
                (getattr(d, "cache_write_tokens", 0) or 0) if d else 0,
            )
        return msg, usage
