"""LLM router tests: httpx.MockTransport fakes every provider, no network."""

from __future__ import annotations

import json

import httpx
import pytest
from openai import AsyncOpenAI

from personalagents.bureau.llm import BudgetExceeded, LLMRouter, compute_cost
from personalagents.bureau.settings import BureauSettings

TOOLS = [
    {
        "type": "function",
        "function": {"name": "lookup", "description": "d", "parameters": {"type": "object", "properties": {}}},
    }
]
USAGE_COLUMNS = {
    "agent_id", "role", "provider", "model", "tokens_in", "tokens_cached", "tokens_out",
    "cost_usd", "latency_ms", "created_at",
}  # fmt: skip


@pytest.fixture
def anyio_backend():
    return "asyncio"


def cc_body(content=None, tool_calls=None, prompt=10, completion=5, cached=0):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {
        "id": "c1", "object": "chat.completion", "created": 1, "model": "m",
        "choices": [{"index": 0, "finish_reason": "stop", "message": msg}],
        "usage": {
            "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion,
            "prompt_tokens_details": {"cached_tokens": cached},
        },
    }  # fmt: skip


def resp_body(output, inp=10, out=5, cached=0):
    return {
        "id": "r1", "object": "response", "created_at": 1, "model": "gpt-6.3-astra", "status": "completed",
        "output": output, "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "usage": {
            "input_tokens": inp, "output_tokens": out, "total_tokens": inp + out,
            "input_tokens_details": {"cached_tokens": cached},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    }  # fmt: skip


def make_router(handler, spent=None, **settings_kw):
    rows: list[dict] = []
    spent = spent or {}
    settings = BureauSettings(openai_api_key="k", bedrock_api_key="k", **settings_kw)

    def factory(_provider: str) -> AsyncOpenAI:
        return AsyncOpenAI(api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    router = LLMRouter(settings, rows.append, lambda scope: spent.get(scope, 0.0), client_factory=factory)
    return router, rows


@pytest.mark.anyio
async def test_tool_call_roundtrip_shape():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        tc = [{"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": '{"q": 1}'}}]
        return httpx.Response(200, json=cc_body(tool_calls=tc))

    router, rows = make_router(handler)
    msg = await router.chat("a1", "helper", [{"role": "user", "content": "hi"}], TOOLS)
    assert msg == {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": '{"q": 1}'}}],
    }
    assert seen["body"]["model"] == "zai.glm-5"
    assert seen["body"]["tool_choice"] == "auto"
    assert seen["body"]["parallel_tool_calls"] is True
    assert seen["body"]["max_completion_tokens"] == 600
    assert len(rows) == 1 and set(rows[0]) == USAGE_COLUMNS
    assert rows[0]["provider"] == "bedrock" and rows[0]["tokens_in"] == 10


@pytest.mark.anyio
async def test_invalid_tool_args_marked_and_dsml_stripped():
    def handler(request):
        tc = [{"id": "c", "type": "function", "function": {"name": "lookup", "arguments": '{"q": '}}]
        return httpx.Response(200, json=cc_body(content="ok <｜DSML｜function_calls>junk", tool_calls=tc))

    router, _ = make_router(handler)
    msg = await router.chat("a1", "helper", [{"role": "user", "content": "hi"}], TOOLS)
    assert "invalid" not in msg["tool_calls"][0]
    assert msg["_invalid_tool_call_ids"] == ["c"]
    assert msg["content"] == "ok"


@pytest.mark.anyio
async def test_failover_to_alt_model_on_error():
    models = []

    def handler(request):
        model = json.loads(request.content)["model"]
        models.append(model)
        if model == "zai.glm-5":
            return httpx.Response(404, json={"error": {"message": "nope", "type": "not_found_error"}})
        return httpx.Response(200, json=cc_body(content="from kimi"))

    router, rows = make_router(handler)
    msg = await router.chat("a1", "executor", [{"role": "user", "content": "hi"}], TOOLS)
    assert msg["content"] == "from kimi"
    assert models == ["zai.glm-5", "moonshotai.kimi-k2.5"]
    assert [r["model"] for r in rows] == ["moonshotai.kimi-k2.5"]


@pytest.mark.anyio
async def test_invalid_api_key_does_not_fail_over():
    import openai

    def handler(request):
        return httpx.Response(401, json={"error": {"message": "bad", "code": "invalid_api_key"}})

    router, rows = make_router(handler)
    with pytest.raises(openai.AuthenticationError):
        await router.chat("a1", "helper", [{"role": "user", "content": "hi"}], TOOLS)
    assert rows == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("spent", "kw"),
    [({"openai_day": 85.0}, {}), ({"openai_run": 3.0}, {"run_mode": "small"})],
)
async def test_budget_exceeded_raises_before_call(spent, kw):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=cc_body(content="x"))

    router, rows = make_router(handler, spent=spent, **kw)
    with pytest.raises(BudgetExceeded):
        await router.chat("a1", "lead", [{"role": "user", "content": "hi"}], TOOLS)
    assert calls == [] and rows == []


def test_cost_ledger_for_astra():
    assert compute_cost("gpt-6.3-astra", 1_000_000, 0, 100_000) == pytest.approx(12.0)
    assert compute_cost("zai.glm-5", 1_000_000, 0, 100_000) == pytest.approx(1.32)


@pytest.mark.anyio
async def test_astra_call_writes_cost_row():
    def handler(request):
        return httpx.Response(200, json=resp_body([], inp=1_000_000, out=100_000))

    router, rows = make_router(handler)
    await router.chat("a1", "lead", [{"role": "user", "content": "hi"}], [])
    assert rows[0]["cost_usd"] == pytest.approx(12.0)
    assert rows[0]["provider"] == "openai-responses" and rows[0]["model"] == "gpt-6.3-astra"


@pytest.mark.anyio
async def test_verifier_downgrades_when_hot():
    models = []

    def handler(request):
        models.append(json.loads(request.content)["model"])
        return httpx.Response(200, json=cc_body(content="v"))

    # run ceiling for "small" is 3.0; 70% = 2.1
    router, _ = make_router(handler, spent={"openai_run": 2.5})
    await router.chat("a1", "verifier", [{"role": "user", "content": "hi"}], [])
    assert models == ["zai.glm-5"]

    def cool(request):
        return httpx.Response(200, json=resp_body([]))

    router, rows = make_router(cool, spent={"openai_run": 1.0})
    await router.chat("a1", "verifier", [{"role": "user", "content": "hi"}], [])
    assert rows[0]["model"] == "gpt-6.3-astra"


@pytest.mark.anyio
async def test_responses_translation_roundtrip():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json=resp_body(
                [
                    {
                        "type": "function_call",
                        "id": "fc_1",
                        "call_id": "call_9",
                        "name": "lookup",
                        "arguments": '{"q": 2}',
                        "status": "completed",
                    }
                ]  # fmt: skip
            ),
        )

    router, _ = make_router(handler)
    history = [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "find it"},
        {
            "role": "assistant",
            "content": "looking",
            "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "result"},
    ]
    msg = await router.chat("a1", "lead", history, TOOLS)
    body = seen["body"]
    assert seen["path"].endswith("/responses")
    assert body["instructions"] == "be brief"
    assert body["input"] == [
        {"role": "user", "content": "find it"},
        {"role": "assistant", "content": "looking"},
        {"type": "function_call", "call_id": "call_1", "name": "lookup", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "call_1", "output": "result"},
    ]
    assert "previous_response_id" not in body
    assert body["tools"][0]["name"] == "lookup" and body["prompt_cache_key"] == "bureau-lead"
    assert msg["tool_calls"] == [
        {"id": "call_9", "type": "function", "function": {"name": "lookup", "arguments": '{"q": 2}'}}
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["429", "500", "connect", "timeout"])
async def test_failover_on_transient_errors(failure):
    models = []

    def handler(request):
        model = json.loads(request.content)["model"]
        models.append(model)
        if model != "zai.glm-5":
            return httpx.Response(200, json=cc_body(content="from kimi"))
        if failure == "connect":
            raise httpx.ConnectError("down", request=request)
        if failure == "timeout":  # what the 8 s client timeout surfaces as
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(int(failure), json={"error": {"message": "x"}})

    router, rows = make_router(handler)
    msg = await router.chat("a1", "helper", [{"role": "user", "content": "hi"}], TOOLS)
    assert msg["content"] == "from kimi"
    assert models == ["zai.glm-5", "moonshotai.kimi-k2.5"]
    assert rows[0]["model"] == "moonshotai.kimi-k2.5"


@pytest.mark.anyio
async def test_primary_helper_call_uses_8s_timeout():
    seen = {}

    def handler(request):
        seen[json.loads(request.content)["model"]] = request.extensions["timeout"]
        return httpx.Response(200, json=cc_body(content="ok"))

    router, _ = make_router(handler)
    await router.chat("a1", "helper", [{"role": "user", "content": "hi"}], [])
    assert seen["zai.glm-5"]["read"] == 8.0


@pytest.mark.anyio
async def test_returned_message_fed_back_has_no_extra_keys():
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            tc = [{"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": '{"q": '}}]
            return httpx.Response(200, json=cc_body(tool_calls=tc))
        return httpx.Response(200, json=cc_body(content="done"))

    router, _ = make_router(handler)
    history = [{"role": "user", "content": "hi"}]
    first = await router.chat("a1", "helper", history, TOOLS)
    history.append(first)  # callers append the message untouched
    history.append({"role": "tool", "tool_call_id": "c1", "content": "bad args", "extra": 1})
    last = await router.chat("a1", "helper", history, TOOLS)
    assert last == {"role": "assistant", "content": "done"}
    sent = bodies[1]["messages"]
    assert sent[1] == {
        "role": "assistant",
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": '{"q": '}}],
    }
    assert set(sent[1]) <= {"role", "content", "tool_calls"}
    assert set(sent[2]) == {"role", "tool_call_id", "content"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "tier,model,effort",
    [
        ("lead", "gpt-6.3-astra", "xhigh"),
        ("captain", "gpt-6.2-sol", "high"),
        ("worker", "gpt-6-luna", "medium"),
        ("specialist", "zai.glm-5", "high"),
    ],
)
async def test_tree_profile_requests(tier, model, effort):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        return httpx.Response(200, json=cc_body("ok") if tier == "specialist" else resp_body([]))

    router, rows = make_router(handler, swarm_policy="adaptive", glm_high_verified=True)
    await router.chat("a1", tier, [{"role": "user", "content": "inspect"}], TOOLS)
    (req,) = calls
    assert req["model"] == model and req["tools"]
    assert req.get("reasoning_effort", req.get("reasoning", {}).get("effort")) == effort
    assert rows[0]["cost_usd"] > 0
    assert req.get("max_output_tokens", req.get("max_completion_tokens")) == router.settings.profile(tier)[1]


def test_concurrent_compute_holds(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from personalagents.bureau.compute import ComputeLedger

    s = BureauSettings(openai_day_ceiling_usd=3)
    ledgers = [ComputeLedger(tmp_path, str(i), s) for i in range(8)]

    def reserve(ledger):
        try:
            return ledger.reserve("openai-responses", 1.0, False)
        except BudgetExceeded:
            return None

    with ThreadPoolExecutor(8) as pool:
        holds = list(pool.map(reserve, ledgers))
    assert len([h for h in holds if h]) == 3
    with pytest.raises(BudgetExceeded):
        compute_cost("unknown", 1, 0, 1)
    ledger = ledgers[0]
    ticket = ledger.reserve("bedrock", 2.39, False)
    with pytest.raises(BudgetExceeded):
        ledger.reserve("bedrock", 0.1, False)
    ledger.reserve("bedrock", 0.5, True)
    ledger.settle(ticket, 0.01)
    assert ledger.reserve("bedrock", 1, False)


@pytest.mark.anyio
async def test_glm_available_without_explicit_high_effort():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=cc_body("ok"))

    router, _ = make_router(handler, swarm_policy="tree", glm_high_verified=False)
    await router.chat("a4", "specialist", [{"role": "user", "content": "inspect"}], TOOLS)
    assert calls[0]["model"] == "zai.glm-5" and "reasoning_effort" not in calls[0]
