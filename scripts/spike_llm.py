"""S2 spike: one AsyncOpenAI client (Chat Completions + function tools) for OpenAI and AWS Bedrock (Mantle).

For each model it measures: tool-call round trip with 2 function tools (role=tool replies), parallel tool
calls, p50 latency and usage on a ~5k-token prompt, rate-limit headers, prompt caching, and (Bedrock helpers
only) a 25/50-way concurrency burst. It also captures error shapes (denied model, bad request, bad key) so
the swarm client can fail over.

    uv run python scripts/spike_llm.py                    # every phase, then the report
    uv run python scripts/spike_llm.py --phase tools      # one phase; results merge into runs/spikes/S2-llm.json
    uv run python scripts/spike_llm.py --phase report     # rebuild runs/spikes/S2-llm.md from the JSON

Phases: compat, tools, latency, burst, errors, report. Keys come from personalagents.config.settings and
never reach the output: scrub() strips them from anything written. Retries are off (max_retries=0) so raw
429s are visible. OpenAI spend is metered and hard-capped (OPENAI_BUDGET_USD).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import statistics
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import openai
from openai import AsyncOpenAI

from personalagents.config import REPO_ROOT
from personalagents.config import settings as S

OUT_DIR = REPO_ROOT / "runs" / "spikes"
JSON_PATH = OUT_DIR / "S2-llm.json"
MD_PATH = OUT_DIR / "S2-llm.md"

# USD per 1M tokens: (input, cached input, output, cache write). Bedrock returns no pricing: usage only.
# Cache writes (usage.prompt_tokens_details.cache_write_tokens) bill at 1.25x input for the 30-minute TTL.
PRICES: dict[str, tuple[float, float, float, float]] = {
    "gpt-6.3-astra": (8.00, 0.40, 40.00, 10.00),  # brief + developers.openai.com/api/docs/models/gpt-6.3-astra
    "gpt-6-luna": (0.10, 0.01, 0.50, 0.125),  # developers.openai.com/api/docs/models/gpt-6-luna
}
OPENAI_BUDGET_USD = 0.28  # hard cap for this whole spike (brief: under $0.30)
CHEAP_OPENAI = "gpt-6-luna"  # cheapest tool-capable OpenAI chat model in models.list() per the pricing docs

# The brief names zai.glm-5 and deepseek.v3.2 as the helpers; settings.bedrock_model (BEDROCK_MODEL) is the
# configured default, measured too so the team can compare.
HELPERS = ["zai.glm-5", "deepseek.v3.2"]
BEDROCK_DEFAULT = S.bedrock_model
TARGETS: list[tuple[str, str]] = [
    ("openai", S.model),
    ("openai", CHEAP_OPENAI),
    *[("bedrock", m) for m in HELPERS],
    *([("bedrock", BEDROCK_DEFAULT)] if BEDROCK_DEFAULT not in HELPERS else []),
]
BURST_MODELS = [*HELPERS, *([BEDROCK_DEFAULT] if BEDROCK_DEFAULT not in HELPERS else [])]

SPEND = {"usd": 0.0}
HEADERS_SEEN: dict[str, list[dict[str, str]]] = {}  # model -> rate-limit-ish headers per call, in order
HEADER_NAMES: dict[str, set[str]] = {}  # model -> every response header name seen

# --------------------------------------------------------------------------------------------------- clients


def make_client(provider: str, *, api_key: str | None = None) -> AsyncOpenAI:
    """The one client shape the swarm uses: OpenAI, or Bedrock Mantle by switching base_url and key."""
    if provider == "openai":
        return AsyncOpenAI(api_key=api_key or S.openai_api_key, max_retries=0, timeout=120)
    return AsyncOpenAI(api_key=api_key or S.bedrock_api_key, base_url=S.bedrock_base_url, max_retries=0, timeout=120)


def tok_kw(provider: str, n: int) -> dict[str, int]:
    # OpenAI reasoning models reject max_tokens; the compat phase checks whether Bedrock takes either name.
    return {"max_completion_tokens": n} if provider == "openai" else {"max_tokens": n}


_SECRETS = [s for s in (S.openai_api_key, S.bedrock_api_key) if s]


def scrub(text: Any) -> str:
    """Remove key values, AWS account ids and ARNs from anything that may be written to disk."""
    out = str(text)
    for s in _SECRETS:
        out = out.replace(s, "<redacted-key>")
    out = re.sub(r"arn:aws[\w:/\-.*]*", "<arn>", out)
    return re.sub(r"\b\d{12}\b", "<acct>", out)


RL_PAT = re.compile(r"ratelimit|rate-limit|retry-after|throttl|quota|limit|x-amzn-errortype|processing-ms", re.I)


def rl_headers(headers: Any) -> dict[str, str]:
    return {k.lower(): scrub(v) for k, v in headers.items() if RL_PAT.search(k)}


def record_headers(model: str, headers: Any) -> None:
    HEADER_NAMES.setdefault(model, set()).update(k.lower() for k in headers.keys())
    HEADERS_SEEN.setdefault(model, []).append(rl_headers(headers))


def usage_dict(u: Any) -> dict[str, Any] | None:
    if u is None:
        return None
    d = u.model_dump(exclude_none=True)
    ptd = u.prompt_tokens_details
    ctd = u.completion_tokens_details
    d["_cached"] = (ptd.cached_tokens or 0) if ptd else None
    d["_cache_write"] = (ptd.cache_write_tokens or 0) if ptd else None
    d["_reasoning"] = (ctd.reasoning_tokens or 0) if ctd else None
    return d


def cost_usd(model: str, u: Any) -> float | None:
    p = PRICES.get(model)
    if not p or u is None:
        return None
    ptd = u.prompt_tokens_details
    cached = (ptd.cached_tokens or 0) if ptd else 0
    written = (ptd.cache_write_tokens or 0) if ptd else 0
    ordinary = u.prompt_tokens - cached - written
    return (ordinary * p[0] + cached * p[1] + written * p[3] + u.completion_tokens * p[2]) / 1e6


MODEL_KW: dict[str, dict[str, Any]] = {}  # per-model params learned from 400s (merged into every call)
GOTCHAS: dict[str, list[str]] = {}


async def call(client: AsyncOpenAI, provider: str, model: str, **kw: Any) -> dict[str, Any]:
    """One chat.completions call through with_raw_response so headers come back with the parsed body."""
    if provider == "openai" and SPEND["usd"] > OPENAI_BUDGET_USD:
        raise RuntimeError(f"OpenAI budget guard: spent ${SPEND['usd']:.4f} > ${OPENAI_BUDGET_USD}")
    kw = {**MODEL_KW.get(model, {}), **kw}
    t0 = time.perf_counter()
    try:
        raw = await client.chat.completions.with_raw_response.create(model=model, **kw)
    except openai.BadRequestError as e:
        # gpt-6.x on /v1/chat/completions: "Function tools with reasoning_effort are not supported ... set
        # reasoning_effort to 'none'". Learn it once per model, then retry.
        if "reasoning_effort to 'none'" in str(e) and kw.get("reasoning_effort") != "none" and kw.get("tools"):
            try:
                out = await call(client, provider, model, **{**kw, "reasoning_effort": "none"})
            except openai.BadRequestError as e2:  # e.g. gpt-6.3-astra: 'none' unsupported -> CC + tools impossible
                GOTCHAS.setdefault(model, []).append(
                    f"Chat Completions + function tools impossible: {scrub(e)[:170]} THEN {scrub(e2)[:170]}"
                )
                raise
            MODEL_KW.setdefault(model, {})["reasoning_effort"] = "none"
            GOTCHAS.setdefault(model, []).append(scrub(str(e))[:300])
            return out
        raise
    dt = time.perf_counter() - t0
    resp = raw.parse()
    record_headers(model, raw.headers)
    c = cost_usd(model, resp.usage)
    if c is not None:
        SPEND["usd"] += c
    return {"latency_s": dt, "resp": resp, "headers": raw.headers, "status": raw.status_code, "cost_usd": c}


def err_shape(e: BaseException) -> dict[str, Any]:
    d: dict[str, Any] = {"class": type(e).__name__, "mro": [c.__name__ for c in type(e).__mro__[1:4]]}
    if isinstance(e, openai.APIStatusError):
        d["status"] = e.status_code
        d["http_status"] = e.response.status_code  # second way: straight from the HTTP response
        d["code"], d["type"], d["param"] = e.code, e.type, e.param
        d["body"] = scrub(json.dumps(e.body)[:400]) if e.body is not None else None
        d["headers"] = rl_headers(e.response.headers)
        d["request_id"] = bool(e.request_id)
    else:
        d["message"] = scrub(str(e))[:300]
    return d


# --------------------------------------------------------------------------------------------------- tools

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "sql",
            "description": "Run one read-only SQL SELECT against the user's bills database. Returns rows as JSON.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "A single SELECT statement."}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "publish",
            "description": "Publish a result set to the lead agent.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "description": "What the rows are, e.g. 'unpaid_bills'."},
                    "rows": {"type": "array", "items": {"type": "object"}, "description": "Rows to publish."},
                },
                "required": ["kind", "rows"],
                "additionalProperties": False,
            },
        },
    },
]
SCHEMAS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}
PY_TYPES = {"string": str, "array": list, "object": dict, "number": (int, float), "integer": int, "boolean": bool}


def validate(args: Any, schema: dict[str, Any]) -> list[str]:
    """Tiny JSON-schema check (required, no extras, top-level types, array item types)."""
    if not isinstance(args, dict):
        return [f"args is {type(args).__name__}, not object"]
    props = schema.get("properties", {})
    errs = [f"missing {r}" for r in schema.get("required", []) if r not in args]
    for k, v in args.items():
        if k not in props:
            errs.append(f"unexpected {k}")
            continue
        t = props[k]["type"]
        if not isinstance(v, PY_TYPES[t]):
            errs.append(f"{k}: want {t}, got {type(v).__name__}")
        elif t == "array" and (it := props[k].get("items", {}).get("type")):
            errs += [f"{k}[{i}]: want {it}" for i, x in enumerate(v) if not isinstance(x, PY_TYPES[it])]
    return errs


MAGIC_TOTAL = 4817.23  # only the sql tool result contains this; the final answer must repeat it


def fake_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "sql":
        q = str(args.get("query", "")).lower()
        if "count" in q:
            return {"rows": [{"count": 12}]}
        return {"rows": [{"total_due": MAGIC_TOTAL, "unpaid_bills": 5}]}
    if name == "publish":
        return {"ok": True, "published": len(args.get("rows") or [])}
    return {"error": f"unknown tool {name}"}


SYSTEM = "You are a helper agent in a bill-paying swarm. Use the tools; never invent data. Be brief."
RT_USER = (
    "What is the total amount due across all unpaid bills? Query the database with the sql tool, "
    "then reply with one short sentence stating the total in dollars."
)
PAR_USER = (
    "In this single turn, make BOTH of these tool calls in parallel (two tool calls in one message): "
    '1) sql with query "SELECT COUNT(*) FROM bills"; 2) publish with kind "heartbeat" and rows '
    '[{"agent": "helper-17"}]. After you receive both results, reply exactly: bills=<count>'
)


async def agent_loop(
    client: AsyncOpenAI, provider: str, model: str, user: str, *, parallel: bool | None, max_turns: int = 4
) -> dict[str, Any]:
    msgs: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    turns: list[dict[str, Any]] = []
    out: dict[str, Any] = {"turns": turns}
    for _ in range(max_turns):
        kw: dict[str, Any] = {"messages": msgs, "tools": TOOLS, "tool_choice": "auto", **tok_kw(provider, 2000)}
        if parallel is not None:
            kw["parallel_tool_calls"] = parallel
        try:
            r = await call(client, provider, model, **kw)
        except openai.BadRequestError as e:
            if "parallel_tool_calls" in kw and not out.get("parallel_param_rejected"):
                out["parallel_param_rejected"] = err_shape(e)
                parallel = None
                continue
            out["error"] = err_shape(e)
            break
        except Exception as e:  # noqa: BLE001 - spike: record every failure shape
            out["error"] = err_shape(e)
            break
        resp = r["resp"]
        ch = resp.choices[0]
        m = ch.message
        tcs = m.tool_calls or []
        turn: dict[str, Any] = {
            "finish_reason": ch.finish_reason,
            "n_tool_calls": len(tcs),
            "content": scrub((m.content or "")[:300]),
            "latency_s": round(r["latency_s"], 2),
            "usage": usage_dict(resp.usage),
            "cost_usd": r["cost_usd"],
            "message_extra_fields": sorted((m.model_extra or {}).keys()),
            "calls": [],
        }
        for tc in tcs:
            fn = getattr(tc, "function", None)
            rec: dict[str, Any] = {"id_present": bool(tc.id), "type": tc.type, "name": getattr(fn, "name", None)}
            raw_args = getattr(fn, "arguments", "")
            rec["raw_args"] = scrub(raw_args[:300])
            try:
                args = json.loads(raw_args)
                rec["json_ok"] = True
                rec["schema_errors"] = validate(args, SCHEMAS.get(rec["name"], {"properties": {}}))
            except Exception as e:  # noqa: BLE001
                args = {}
                rec["json_ok"], rec["json_error"] = False, str(e)[:120]
            rec["result"] = fake_tool(rec["name"] or "", args if isinstance(args, dict) else {})
            turn["calls"].append(rec)
        turns.append(turn)
        if not tcs:
            break
        tool_calls = [
            {"id": tc.id, "type": "function", "function": {"name": c["name"], "arguments": tc.function.arguments}}
            for tc, c in zip(tcs, turn["calls"], strict=True)
        ]
        msgs.append({"role": "assistant", "content": m.content, "tool_calls": tool_calls})
        for tc, c in zip(tcs, turn["calls"], strict=True):
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(c["result"])})
    return out


def judge_roundtrip(out: dict[str, Any]) -> dict[str, Any]:
    t = out["turns"]
    first = t[0] if t else {}
    calls = first.get("calls", [])
    final = t[-1] if t else {}
    txt = (final.get("content") or "").replace(",", "")
    return {
        "tool_call_ok": bool(calls) and all(c.get("json_ok") and not c.get("schema_errors") for c in calls),
        "tool_result_accepted": len(t) >= 2 and "error" not in out,
        "answered_with_tool_data": not final.get("calls") and f"{MAGIC_TOTAL}" in txt,
        "n_turns": len(t),
    }


def judge_parallel(out: dict[str, Any]) -> dict[str, Any]:
    t = out["turns"]
    first = t[0] if t else {}
    names = sorted(c.get("name") or "" for c in first.get("calls", []))
    final = t[-1] if t else {}
    return {
        "parallel_in_one_turn": len(names) >= 2,
        "first_turn_tools": names,
        "all_args_valid": all(c.get("json_ok") and not c.get("schema_errors") for c in first.get("calls", [])),
        "answered": not final.get("calls") and "12" in (final.get("content") or ""),
        "n_turns": len(t),
        "param_rejected": bool(out.get("parallel_param_rejected")),
    }


async def phase_tools() -> dict[str, Any]:
    res: dict[str, Any] = {}

    async def one(provider: str, model: str) -> None:
        c = make_client(provider)
        rt = await agent_loop(c, provider, model, RT_USER, parallel=None)
        par = await agent_loop(c, provider, model, PAR_USER, parallel=True)
        res[model] = {
            "provider": provider,
            "roundtrip": {**judge_roundtrip(rt), "detail": rt},
            "parallel": {**judge_parallel(par), "detail": par},
        }

    await asyncio.gather(*(one(p, m) for p, m in TARGETS))
    return res


# --------------------------------------------------------------------------------------------------- responses

RTOOLS = [
    {
        "type": "function",
        "name": f["name"],
        "description": f["description"],
        "parameters": f["parameters"],
        "strict": False,
    }
    for f in (t["function"] for t in TOOLS)
]


def resp_cost(model: str, u: Any) -> float | None:
    p = PRICES.get(model)
    if not p or u is None:
        return None
    cached = u.input_tokens_details.cached_tokens or 0
    written = u.input_tokens_details.cache_write_tokens or 0
    ordinary = u.input_tokens - cached - written
    return (ordinary * p[0] + cached * p[1] + written * p[3] + u.output_tokens * p[2]) / 1e6


VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"verdict": {"type": "string", "enum": ["pass", "fail"]}, "reason": {"type": "string"}},
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}


async def phase_verifier() -> dict[str, Any]:
    """Verifier on astra that stays on Chat Completions: no tools, strict json_schema output instead."""
    c = make_client("openai")
    msgs = [
        {"role": "system", "content": "You verify a helper agent's claim against the tool evidence. Be strict."},
        {
            "role": "user",
            "content": f'Claim: unpaid total is $4,817.23. Evidence: sql -> {{"total_due": {MAGIC_TOTAL}}}',
        },
    ]
    fmt = {"type": "json_schema", "json_schema": {"name": "verdict", "strict": True, "schema": VERDICT_SCHEMA}}
    try:
        r = await call(
            c, "openai", S.model, messages=msgs, response_format=fmt, reasoning_effort="low", max_completion_tokens=400
        )
        parsed = json.loads(r["resp"].choices[0].message.content or "")
        errs = validate(parsed, VERDICT_SCHEMA) + ([] if parsed.get("verdict") in ("pass", "fail") else ["enum"])
        return {
            "ok": True,
            "verdict": parsed,
            "schema_errors": errs,
            "latency_s": round(r["latency_s"], 2),
            "usage": usage_dict(r["resp"].usage),
            "cost_usd": r["cost_usd"],
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, **err_shape(e)}


async def responses_loop(
    client: AsyncOpenAI, model: str, user: str, *, parallel: bool | None, effort: str = "low", max_turns: int = 4
) -> dict[str, Any]:
    """The same agent loop on /v1/responses: function_call items out, function_call_output items back."""
    turns: list[dict[str, Any]] = []
    out: dict[str, Any] = {"turns": turns, "reasoning_effort": effort}
    inp: list[dict[str, Any]] = [{"role": "user", "content": user}]
    prev: str | None = None
    for _ in range(max_turns):
        if SPEND["usd"] > OPENAI_BUDGET_USD:
            out["error"] = {"class": "BudgetGuard", "message": f"spent ${SPEND['usd']:.4f}"}
            break
        kw: dict[str, Any] = {
            "model": model,
            "instructions": SYSTEM,
            "input": inp,
            "tools": RTOOLS,
            "reasoning": {"effort": effort},
            "max_output_tokens": 2000,
        }
        if prev:
            kw["previous_response_id"] = prev
        if parallel is not None:
            kw["parallel_tool_calls"] = parallel
        t0 = time.perf_counter()
        try:
            raw = await client.responses.with_raw_response.create(**kw)
        except Exception as e:  # noqa: BLE001
            out["error"] = err_shape(e)
            break
        dt = time.perf_counter() - t0
        r = raw.parse()
        record_headers(model, raw.headers)
        u = r.usage
        c = resp_cost(model, u)
        SPEND["usd"] += c or 0
        fcs = [o for o in r.output if o.type == "function_call"]
        turn: dict[str, Any] = {
            "finish_reason": r.status,
            "n_tool_calls": len(fcs),
            "content": scrub((r.output_text or "")[:300]),
            "latency_s": round(dt, 2),
            "usage": {
                "prompt_tokens": u.input_tokens,
                "completion_tokens": u.output_tokens,
                "_cached": u.input_tokens_details.cached_tokens,
                "_cache_write": u.input_tokens_details.cache_write_tokens,
                "_reasoning": u.output_tokens_details.reasoning_tokens,
            },
            "cost_usd": c,
            "message_extra_fields": [o.type for o in r.output],
            "calls": [],
        }
        for fc in fcs:
            rec: dict[str, Any] = {
                "id_present": bool(fc.call_id),
                "type": fc.type,
                "name": fc.name,
                "raw_args": scrub(fc.arguments[:300]),
            }
            try:
                args = json.loads(fc.arguments)
                rec["json_ok"], rec["schema_errors"] = True, validate(args, SCHEMAS.get(fc.name, {"properties": {}}))
            except Exception as e:  # noqa: BLE001
                args = {}
                rec["json_ok"], rec["json_error"] = False, str(e)[:120]
            rec["result"] = fake_tool(fc.name, args if isinstance(args, dict) else {})
            turn["calls"].append(rec)
        turns.append(turn)
        if not fcs:
            break
        prev = r.id
        inp = [
            {"type": "function_call_output", "call_id": fc.call_id, "output": json.dumps(rec["result"])}
            for fc, rec in zip(fcs, turn["calls"], strict=True)
        ]
    return out


async def phase_responses() -> dict[str, Any]:
    """gpt-6.3-astra rejects function tools on Chat Completions; confirm that, then run the loop on Responses."""
    c = make_client("openai")
    res: dict[str, Any] = {}
    try:  # second way: an explicit supported effort still fails with tools on CC
        await call(
            c,
            "openai",
            S.model,
            messages=[{"role": "user", "content": RT_USER}],
            tools=TOOLS,
            reasoning_effort="low",
            max_completion_tokens=200,
        )
        res["cc_tools_effort_low"] = {"ok": True}
    except Exception as e:  # noqa: BLE001
        res["cc_tools_effort_low"] = {"ok": False, **err_shape(e)}
    rt = await responses_loop(c, S.model, RT_USER, parallel=None)
    par = await responses_loop(c, S.model, PAR_USER, parallel=True)
    res[S.model] = {
        "roundtrip": {**judge_roundtrip(rt), "detail": rt},
        "parallel": {**judge_parallel(par), "detail": par},
    }
    return res


# --------------------------------------------------------------------------------------------------- compat


async def phase_compat() -> dict[str, Any]:
    """Which Chat Completions parameters the Bedrock helpers accept (the swarm wants one call shape)."""
    base = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Count the rows in the bills table."}]
    checks: dict[str, dict[str, Any]] = {
        "max_tokens": {"max_tokens": 600},
        "max_completion_tokens": {"max_completion_tokens": 600},
        "tool_choice_required": {"max_tokens": 600, "tool_choice": "required"},
        "tool_choice_named": {"max_tokens": 600, "tool_choice": {"type": "function", "function": {"name": "sql"}}},
        "parallel_tool_calls": {"max_tokens": 600, "parallel_tool_calls": True},
        "reasoning_effort_low": {"max_tokens": 600, "reasoning_effort": "low"},
    }
    res: dict[str, Any] = {}
    c = make_client("bedrock")

    async def one(model: str, name: str, kw: dict[str, Any]) -> None:
        try:
            r = await call(c, "bedrock", model, messages=base, tools=TOOLS, **kw)
            m = r["resp"].choices[0].message
            tcs = m.tool_calls or []
            out = {
                "ok": True,
                "finish_reason": r["resp"].choices[0].finish_reason,
                "tool_calls": [tc.function.name for tc in tcs],
                "latency_s": round(r["latency_s"], 2),
                "usage": usage_dict(r["resp"].usage),
                "message_extra_fields": sorted((m.model_extra or {}).keys()),
            }
        except Exception as e:  # noqa: BLE001
            out = {"ok": False, **err_shape(e)}
        res.setdefault(model, {})[name] = out

    await asyncio.gather(*(one(m, n, kw) for m in BURST_MODELS for n, kw in checks.items()))
    return res


# --------------------------------------------------------------------------------------------------- latency

MERCHANTS = [
    "PG&E UTILITY",
    "COMCAST CABLE",
    "NETFLIX.COM",
    "SAFEWAY #1123",
    "UBER *TRIP",
    "AMZN MKTP US",
    "SHELL OIL 5741",
    "SPOTIFY USA",
    "VERIZON WRLS",
    "TRADER JOE'S",
    "CITY WATER DEPT",
    "LYFT *RIDE",
]


def page_dump(n_rows: int, seed: int = 7) -> str:
    rng = random.Random(seed)
    lines = [
        "<page url='https://billing.example-utility.test/account/summary' title='Account summary'>",
        "ACCOUNT SUMMARY - Customer 88-1031-7744 - Paperless billing ON - Autopay OFF",
        "Recent activity (most recent first). Columns: date | description | type | amount | reference",
    ]
    for i in range(n_rows):
        d = f"2026-{rng.randint(6, 12):02d}-{rng.randint(1, 28):02d}"
        kind = rng.choice(["ACH DEBIT", "CARD", "REFUND", "FEE", "PAYMENT"])
        amt = rng.uniform(3, 400) * (-1 if kind != "REFUND" else 1)
        lines.append(f"{d} | {rng.choice(MERCHANTS)} | {kind} | {amt:,.2f} | ref {rng.getrandbits(32):08x}")
        if i == n_rows // 2:
            lines.append("CURRENT STATEMENT: AMOUNT DUE $1,234.56 - due 2026-12-28 - pay by card or bank")
    lines += ["Footer: Terms | Privacy | Contact support | (c) 2026 Example Utility", "</page>"]
    return "\n".join(lines)


PAGE_ROWS = 167  # 180 rows measured 5,383 prompt tokens on gpt-6-luna; 167 lands near 5,000
QUESTION = "\n\nQuestion: what is the current statement's amount due? Reply with only the amount, like $12.34."


def est_tokens(*parts: str) -> int:
    return round(sum(len(p) for p in parts) / 4)  # crude chars/4 estimate, for a second-way check on usage


async def phase_latency(n_calls: int = 5) -> dict[str, Any]:
    nonce = uuid.uuid4().hex[:12]  # fresh prefix per run: call 1 is a cold cache, calls 2..n repeat it exactly
    system = f"[run {nonce}] {SYSTEM} Answer questions about the page dump the user pastes."
    page = page_dump(PAGE_ROWS)
    est = est_tokens(system, json.dumps(TOOLS), page, QUESTION)
    res: dict[str, Any] = {"_nonce": nonce, "_est_prompt_tokens_chars_div4": est}

    async def one(provider: str, model: str) -> None:
        c = make_client(provider)
        calls: list[dict[str, Any]] = []
        for i in range(n_calls):
            kw: dict[str, Any] = {
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": page + QUESTION}],
                "tools": TOOLS,
                **tok_kw(provider, 1500),
            }
            if provider == "openai":
                kw["prompt_cache_key"] = f"s2-{nonce}"
            if model == S.model:  # astra can't take function tools on CC (see responses phase): verifier-style call
                kw.pop("tools")
                kw["reasoning_effort"] = "low"
            try:
                r = await call(c, provider, model, **kw)
            except Exception as e:  # noqa: BLE001
                calls.append({"i": i, "error": err_shape(e)})
                break
            resp = r["resp"]
            ans = scrub((resp.choices[0].message.content or "").strip()[:80])
            hdr = rl_headers(r["headers"])
            calls.append(
                {
                    "i": i,
                    "latency_s": round(r["latency_s"], 3),
                    "server_ms": hdr.get("openai-processing-ms"),
                    "usage": usage_dict(resp.usage),
                    "cost_usd": r["cost_usd"],
                    "answer": ans,
                    "answer_ok": "1234.56" in ans.replace(",", ""),
                    "finish_reason": resp.choices[0].finish_reason,
                    "rl": {k: v for k, v in hdr.items() if "ratelimit" in k},
                }
            )
        lats = [x["latency_s"] for x in calls if "latency_s" in x]
        res[model] = {
            "provider": provider,
            "calls": calls,
            "p50_s": round(statistics.median(lats), 2) if lats else None,
            "p50_warm_s": round(statistics.median(lats[1:]), 2) if len(lats) > 1 else None,
            "cold_s": lats[0] if lats else None,
        }

    await asyncio.gather(*(one(p, m) for p, m in TARGETS))
    return res


# --------------------------------------------------------------------------------------------------- burst


def pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, max(0, round(q * (len(xs) - 1))))], 2)


async def burst(model: str, n: int) -> dict[str, Any]:
    c = make_client("bedrock")

    async def one(i: int) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            raw = await c.chat.completions.with_raw_response.create(
                model=model,
                messages=[
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"Helper {i}: call the sql tool with query 'SELECT {i}' and stop."},
                ],
                tools=TOOLS,
                tool_choice="auto",
                max_tokens=600,
            )
            dt = time.perf_counter() - t0
            resp = raw.parse()
            record_headers(model, raw.headers)
            tcs = resp.choices[0].message.tool_calls or []
            try:  # ok = a tool call whose args parse as JSON and pass the schema
                ok = bool(tcs) and all(not validate(json.loads(tc.function.arguments), SCHEMAS["sql"]) for tc in tcs)
            except (json.JSONDecodeError, AttributeError):
                ok = False
            return {"status": raw.status_code, "ok": ok, "latency_s": dt, "usage": usage_dict(resp.usage)}
        except openai.APIStatusError as e:
            return {"status": e.status_code, "ok": False, "latency_s": time.perf_counter() - t0, "err": err_shape(e)}
        except Exception as e:  # noqa: BLE001 - timeouts, connection errors, bad JSON args
            return {"status": None, "ok": False, "latency_s": time.perf_counter() - t0, "err": err_shape(e)}

    t0 = time.perf_counter()
    rs = await asyncio.gather(*(one(i) for i in range(n)))
    wall = time.perf_counter() - t0
    statuses: dict[str, int] = {}
    for r in rs:
        statuses[str(r["status"])] = statuses.get(str(r["status"]), 0) + 1
    throttles = [r for r in rs if r["status"] == 429 or "throttl" in json.dumps(r.get("err", "")).lower()]
    errors = [r for r in rs if r["status"] != 200 and r not in throttles]
    lat_ok = [r["latency_s"] for r in rs if r["ok"]]
    return {
        "n": n,
        "ok_tool_call": sum(r["ok"] for r in rs),
        "http_200": statuses.get("200", 0),
        "http_200_no_tool_call": sum(1 for r in rs if r["status"] == 200 and not r["ok"]),
        "throttled_429": len(throttles),
        "errors": len(errors),
        "statuses": statuses,
        "error_samples": [r["err"] for r in (throttles + errors)[:3]],
        "p50_s": pct(lat_ok, 0.5),
        "p95_s": pct(lat_ok, 0.95),
        "max_s": pct(lat_ok, 1.0),
        "wall_s": round(wall, 2),
        "prompt_tokens_each": statistics.median([r["usage"]["prompt_tokens"] for r in rs if r.get("usage")] or [0]),
        "completion_tokens_p50": statistics.median(
            [r["usage"]["completion_tokens"] for r in rs if r.get("usage")] or [0]
        ),
    }


async def phase_burst() -> dict[str, Any]:
    res: dict[str, Any] = {}
    for m in BURST_MODELS:  # one model at a time so bursts don't overlap
        b25 = await burst(m, 25)
        res[m] = {"25": b25}
        if b25["throttled_429"] == 0 and b25["errors"] == 0:
            res[m]["50"] = await burst(m, 50)
        else:
            res[m]["50"] = "skipped: 25 was not clean"
    return res


# --------------------------------------------------------------------------------------------------- errors


async def phase_errors() -> dict[str, Any]:
    ping = [{"role": "user", "content": "Say ok."}]
    orphan = [{"role": "user", "content": "hi"}, {"role": "tool", "tool_call_id": "call_missing", "content": "{}"}]
    cases: dict[str, tuple[str, str, dict[str, Any], str | None]] = {
        "bedrock_denied_astra": ("bedrock", S.bedrock_model_astra, {"messages": ping, "max_tokens": 16}, None),
        "bedrock_listed_gpt-5.6-sol": ("bedrock", "openai.gpt-5.6-sol", {"messages": ping, "max_tokens": 16}, None),
        "bedrock_unknown_model": ("bedrock", "zai.glm-99", {"messages": ping, "max_tokens": 16}, None),
        "bedrock_orphan_tool_msg": ("bedrock", HELPERS[0], {"messages": orphan, "max_tokens": 16}, None),
        "bedrock_negative_max_tokens": ("bedrock", HELPERS[0], {"messages": ping, "max_tokens": -5}, None),
        "bedrock_bad_key": ("bedrock", HELPERS[0], {"messages": ping, "max_tokens": 16}, "not-a-real-key"),
        "openai_unknown_model": ("openai", "gpt-0-nonexistent", {"messages": ping, "max_completion_tokens": 16}, None),
        "openai_orphan_tool_msg": ("openai", CHEAP_OPENAI, {"messages": orphan, "max_completion_tokens": 16}, None),
    }
    res: dict[str, Any] = {}

    async def one(name: str, provider: str, model: str, kw: dict[str, Any], key: str | None) -> None:
        c = make_client(provider, api_key=key)
        try:
            r = await call(c, provider, model, **kw)
            m = r["resp"].choices[0].message
            res[name] = {
                "model": model,
                "ok": True,
                "content": scrub((m.content or "")[:60]),
                "usage": usage_dict(r["resp"].usage),
            }
        except Exception as e:  # noqa: BLE001
            res[name] = {"model": model, "ok": False, **err_shape(e)}

    await asyncio.gather(*(one(n, *case) for n, case in cases.items()))
    return res


# --------------------------------------------------------------------------------------------------- report


def load() -> dict[str, Any]:
    return json.loads(JSON_PATH.read_text()) if JSON_PATH.exists() else {}


def save(data: dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    JSON_PATH.write_text(scrub(json.dumps(data, indent=2, default=str)))


def fmt_usage(u: dict[str, Any] | None) -> str:
    if not u:
        return "-"
    s = f"{u['prompt_tokens']} in / {u['completion_tokens']} out"
    if u.get("_cached") is not None:
        s += f" / {u['_cached']} cached"
    if u.get("_reasoning"):
        s += f" / {u['_reasoning']} reasoning"
    return s


def report(data: dict[str, Any]) -> str:
    tools, lat, burst_, errs, compat = (data.get(k, {}) for k in ("tools", "latency", "burst", "errors", "compat"))
    hdrs = data.get("headers", {})
    L = [f"# S2 spike: LLM providers for the swarm ({data.get('generated_at', '?')})", ""]
    L += ["Generated by `scripts/spike_llm.py`; raw numbers in `runs/spikes/S2-llm.json`.", ""]
    L += [
        "| model | tool calls OK? | parallel tools? | p50 latency ~5k prompt (cold / warm) | usage on ~5k prompt "
        "(call 1 -> call 5) | 429s at 25 / 50 | rate-limit headers |",
        "|---|---|---|---|---|---|---|",
    ]
    for _, m in TARGETS:
        t = tools.get(m, {})
        rt, par = t.get("roundtrip", {}), t.get("parallel", {})
        rt_keys = ("tool_call_ok", "tool_result_accepted", "answered_with_tool_data")
        rt_s = "yes" if all(rt.get(k) for k in rt_keys) else f"NO {json.dumps({k: rt.get(k) for k in rt_keys})}"
        par_s = (
            "yes"
            if par.get("parallel_in_one_turn") and par.get("answered")
            else f"no ({par.get('first_turn_tools')}, answered={par.get('answered')})"
        )
        if par.get("param_rejected"):
            par_s += " (param rejected)"
        rr = data.get("responses", {}).get(m)
        if rr:  # astra: Chat Completions + tools fails, so show the /v1/responses result alongside
            rt_s = "CC: **no** (400, see gotchas); /v1/responses: " + (
                "yes" if all(rr["roundtrip"].get(k) for k in rt_keys) else "NO"
            )
            par_s = "CC: no; /v1/responses: " + (
                "yes" if rr["parallel"].get("parallel_in_one_turn") and rr["parallel"].get("answered") else "NO"
            )
        lm = lat.get(m, {})
        cs = [c for c in lm.get("calls", []) if "usage" in c]
        cold = lm.get("cold_s") and round(lm["cold_s"], 2)
        lat_s = f"{lm.get('p50_s')}s ({cold} / {lm.get('p50_warm_s')})" if cs else "-"
        use_s = f"{fmt_usage(cs[0]['usage'])} -> {fmt_usage(cs[-1]['usage'])}" if cs else "-"
        b = burst_.get(m)
        b_s = "n/a (not probed)"
        if b:
            b25 = b["25"]
            b50 = b["50"]
            b_s = f"{b25['throttled_429']} (+{b25['errors']} err)"
            b_s += f" / {b50['throttled_429']} (+{b50['errors']} err)" if isinstance(b50, dict) else " / skipped"
        h = hdrs.get(m, {})
        h_s = ", ".join(f"{k}={v}" for k, v in h.get("first", {}).items() if "ratelimit" in k) or "none"
        L.append(f"| `{m}` | {rt_s} | {par_s} | {lat_s} | {use_s} | {b_s} | {h_s} |")
    L += ["", f"OpenAI spend across all spike runs (metered from usage): ${data.get('openai_spend_usd', 0):.4f}", ""]
    L += ["## Per-model params learned from 400s", ""]
    for m, kw in data.get("model_kw", {}).items():
        L.append(f"- `{m}` needs `{kw}`: {data.get('gotchas', {}).get(m)}")
    L.append("")

    L += ["## Latency and caching per call", ""]
    est = lat.get("_est_prompt_tokens_chars_div4")
    L += [f"Prompt estimate (chars/4): {est} tokens. Fresh prefix nonce per run, so call 0 is a cold cache.", ""]
    L += ["| model | call | latency s | server ms | usage | cost $ | answer ok |", "|---|---|---|---|---|---|---|"]
    for _, m in TARGETS:
        for c in lat.get(m, {}).get("calls", []):
            if "error" in c:
                L.append(f"| `{m}` | {c['i']} | error | | {c['error']} | | |")
                continue
            cost = f"{c['cost_usd']:.5f}" if c.get("cost_usd") is not None else "-"
            L.append(
                f"| `{m}` | {c['i']} | {c['latency_s']} | {c.get('server_ms') or '-'} | {fmt_usage(c['usage'])}"
                f" | {cost} | {c['answer_ok']} ({c['answer']}) |"
            )

    L += ["", "## Concurrency bursts (Bedrock, max_retries=0)", ""]
    L += [
        "| model | n | ok tool call | 200 no tool call | 429 | other err | p50 s | p95 s | max s | wall s |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for m, b in burst_.items():
        for n in ("25", "50"):
            x = b.get(n)
            if isinstance(x, dict):
                L.append(
                    f"| `{m}` | {n} | {x['ok_tool_call']} | {x['http_200_no_tool_call']} | {x['throttled_429']} "
                    f"| {x['errors']} | {x['p50_s']} | {x['p95_s']} | {x['max_s']} | {x['wall_s']} |"
                )
            else:
                L.append(f"| `{m}` | {n} | {x} | | | | | | | |")
        for n in ("25", "50"):
            x = b.get(n)
            if isinstance(x, dict) and x["error_samples"]:
                L.append(f"\n{m} @{n} error samples: `{json.dumps(x['error_samples'])[:600]}`\n")

    v = data.get("verifier")
    if v:
        L += ["", f"## `{S.model}` as a verifier on Chat Completions (no tools, strict json_schema)", ""]
        if v.get("ok"):
            L.append(
                f"OK: `{json.dumps(v['verdict'])}` schema_errors={v['schema_errors']} {v['latency_s']}s "
                f"usage=({fmt_usage(v['usage'])}) cost=${v['cost_usd']:.5f}"
            )
        else:
            L.append(f"FAILED: `{json.dumps(v)[:400]}`")
    L += ["", "## Bedrock parameter compatibility", "", "| model | check | ok | detail |", "|---|---|---|---|"]
    for m, checks in compat.items():
        for n, r in checks.items():
            if r.get("ok"):
                detail = f"finish={r.get('finish_reason')} tools={r.get('tool_calls')}"
                detail += f" usage=({fmt_usage(r.get('usage'))}) extra={r.get('message_extra_fields')}"
            else:
                detail = f"{r.get('class')} {r.get('status')}: {str(r.get('body'))[:160]}"
            L.append(f"| `{m}` | {n} | {r.get('ok')} | {detail} |")

    L += ["", "## Error shapes", "", "| case | model | result |", "|---|---|---|"]
    for n, r in errs.items():
        if r.get("ok"):
            L.append(f"| {n} | `{r['model']}` | OK (no error): {r.get('content')!r} |")
        else:
            L.append(
                f"| {n} | `{r['model']}` | `{r.get('class')}` status={r.get('status')} code={r.get('code')} "
                f"type={r.get('type')} body={str(r.get('body'))[:200]} headers={r.get('headers')} |"
            )

    L += ["", "## Response headers", ""]
    for m, h in hdrs.items():
        L.append(f"- `{m}` rate-limit-ish headers on first call: `{h.get('first')}`")
        if h.get("delta"):
            L.append(f"  - remaining-* across sequential calls: `{h['delta']}`")
        L.append(f"  - all header names: {', '.join(sorted(h.get('names', [])))}")

    L += ["", "## Tool-call transcripts", ""]
    resp_ = data.get("responses", {})
    if resp_.get("cc_tools_effort_low"):
        L.append(f"- `{S.model}` CC + tools + reasoning_effort=low: `{json.dumps(resp_['cc_tools_effort_low'])[:400]}`")
    for m, t in [(S.model + " (/v1/responses)", resp_.get(S.model, {})), *[(m, tools.get(m, {})) for _, m in TARGETS]]:
        for kind in ("roundtrip", "parallel"):
            d = t.get(kind, {}).get("detail", {})
            for i, turn in enumerate(d.get("turns", [])):
                calls = [{k: c.get(k) for k in ("name", "raw_args", "json_ok", "schema_errors")} for c in turn["calls"]]
                L.append(
                    f"- `{m}` {kind} turn {i}: finish={turn['finish_reason']} calls={json.dumps(calls)} "
                    f"content={turn['content']!r} usage=({fmt_usage(turn['usage'])}) "
                    f"extra_fields={turn['message_extra_fields']} {turn['latency_s']}s"
                )
            if d.get("error"):
                L.append(f"- `{m}` {kind} ERROR: {json.dumps(d['error'])[:400]}")
            if d.get("parallel_param_rejected"):
                L.append(f"- `{m}` parallel_tool_calls rejected: {json.dumps(d['parallel_param_rejected'])[:300]}")
    return scrub("\n".join(L) + "\n")


def summarize_headers() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for m, seq in HEADERS_SEEN.items():
        rem = [{k: v for k, v in h.items() if "remaining" in k} for h in seq[:5]]
        out[m] = {
            "first": seq[0] if seq else {},
            "delta": rem if any(rem) else None,
            "names": sorted(HEADER_NAMES.get(m, set())),
        }
    return out


PHASES = {
    "compat": phase_compat,
    "tools": phase_tools,
    "responses": phase_responses,
    "verifier": phase_verifier,
    "latency": phase_latency,
    "burst": phase_burst,
    "errors": phase_errors,
}


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phase", action="append", choices=[*PHASES, "report"], help="repeatable; default: all")
    a = ap.parse_args()
    missing = [n for n, v in (("OPENAI_API_KEY", S.openai_api_key), ("BEDROCK_API_KEY", S.bedrock_api_key)) if not v]
    if missing:
        raise SystemExit(f"missing: {', '.join(missing)}")
    data = load()
    SPEND["usd"] = data.get("openai_spend_usd", 0.0)  # the budget guard covers every run of the spike
    MODEL_KW.update(data.get("model_kw", {}))
    for m, g in data.get("gotchas", {}).items():
        GOTCHAS.setdefault(m, []).extend(g)
    for name in a.phase or [*PHASES, "report"]:
        if name == "report":
            continue
        print(f"== {name}", flush=True)
        t0 = time.perf_counter()
        data[name] = await PHASES[name]()
        print(f"   done in {time.perf_counter() - t0:.1f}s; OpenAI spend so far ${SPEND['usd']:.4f}", flush=True)
        data.setdefault("headers", {}).update(summarize_headers())
        data["openai_spend_usd"] = SPEND["usd"]
        data["model_kw"] = MODEL_KW
        data["gotchas"] = {m: sorted(set(g)) for m, g in GOTCHAS.items()}
        data["generated_at"] = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        save(data)
    MD_PATH.write_text(report(data))
    print(f"wrote {MD_PATH.relative_to(REPO_ROOT)} and {JSON_PATH.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
