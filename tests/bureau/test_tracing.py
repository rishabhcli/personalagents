import json
import subprocess
import threading
import time

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from personalagents.bureau.settings import BureauSettings
from personalagents.bureau.tracing import Tracer, redact


def _tracer(max_spans=5000):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return Tracer(True, max_spans, otel_tracer=provider.get_tracer("t")), exporter


def _drive(t):
    t.start_run("r1", "cut subscriptions")
    t.agent("a1", "lead", "bureau-a1")
    t.llm("a1", "gpt-6.3-astra", {"prompt_tokens": 3}, 0.5)
    t.tool("a1", "sql", "select 1", True)
    t.decision("a1", "reserve", "cap", "ok")
    t.end_agent("a1")
    t.flush()


def test_disabled_without_key_is_noop():
    t = Tracer(False)
    _drive(t)
    assert not t.enabled and t._count == 0
    t2 = Tracer.from_settings(BureauSettings(traceroot_api_key=None))
    _drive(t2)
    assert not t2.enabled


def test_redact_strips_secrets():
    attrs = {
        "api_key": "sk-1",
        "Authorization_Token": "t",
        "ok": "fine",
        "traceroot.span.metadata": json.dumps({"password": "p", "nested": [{"Cookie": "c", "x": 1}], "y": "keep"}),
        "d": {"a": {"SESSION_COOKIE": "c", "b": 2}},
    }
    out = redact(attrs)
    assert out["api_key"] == out["Authorization_Token"] == "[redacted]"
    assert out["ok"] == "fine"
    meta = json.loads(out["traceroot.span.metadata"])
    assert meta == {"password": "[redacted]", "nested": [{"Cookie": "[redacted]", "x": 1}], "y": "keep"}
    assert out["d"] == {"a": {"SESSION_COOKIE": "[redacted]", "b": 2}}
    assert "sk-1" not in json.dumps(out)


def test_span_shape_one_trace_with_parents():
    t, exp = _tracer()
    _drive(t)
    spans = {s.name: s for s in exp.get_finished_spans()}
    assert len(spans) == 5
    run, agent = spans["run r1"], spans["lead a1"]
    assert agent.parent.span_id == run.context.span_id
    assert spans["llm gpt-6.3-astra"].parent.span_id == agent.context.span_id
    assert len({s.context.trace_id for s in spans.values()}) == 1
    llm = spans["llm gpt-6.3-astra"]
    assert llm.end_time - llm.start_time >= 4e8  # back-dated by latency


def test_span_cap():
    t, exp = _tracer(max_spans=4)
    t.start_run("r1", "o")
    t.agent("a1", "lead", None)
    for i in range(10):
        t.tool("a1", "sql", str(i), True)
    t.end_agent("a1")
    t.flush()
    assert len(exp.get_finished_spans()) == 4
    assert t.dropped == 8


def test_thread_safe_and_never_raises():
    t, exp = _tracer()
    t.start_run("r1", "o")
    threads = [
        threading.Thread(target=lambda i=i: (t.agent(f"a{i}", "helper", None), t.tool(f"a{i}", "x", "", False)))
        for i in range(20)
    ]
    [th.start() for th in threads]
    [th.join() for th in threads]
    t.llm("missing", "m", None, None)
    t._tracer = None  # break internals: calls must swallow errors
    t.tool("a1", "x", "", True)
    t.end_agent("a1")
    t.flush()


@pytest.mark.slow
def test_live_spans_land_in_traceroot():
    s = BureauSettings.from_env()
    if not s.traceroot_api_key:
        pytest.skip("no TRACEROOT_API_KEY")
    t = Tracer.from_settings(s)
    marker = f"bureau-trace-test-{int(time.time())}"
    t.start_run(marker, "live tracing test")
    t.agent("a1", "lead", "vm")
    t.tool("a1", "sql", "select 1", True)
    t.end_agent("a1")
    t.flush()
    for _ in range(6):
        time.sleep(5)
        out = subprocess.run(
            ["traceroot", "traces", "list", "--since", "10m", "--json", "--api-key", s.traceroot_api_key],
            capture_output=True,
            text=True,
        ).stdout
        if marker in out:
            return
    pytest.fail("trace not found in traceroot")


def test_openai_integration_is_opt_in(monkeypatch):
    import traceroot

    calls = []

    class _Client:
        enabled = True

    monkeypatch.setattr(traceroot, "initialize", lambda **kw: calls.append(kw) or _Client())
    monkeypatch.delenv("BUREAU_TRACE_OPENAI", raising=False)
    Tracer.from_settings(BureauSettings(traceroot_api_key="x"))
    assert calls[-1]["integrations"] is None
    monkeypatch.setenv("BUREAU_TRACE_OPENAI", "1")
    Tracer.from_settings(BureauSettings(traceroot_api_key="x"))
    assert len(calls[-1]["integrations"]) == 1
