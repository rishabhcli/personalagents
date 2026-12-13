"""One traceroot trace per Bureau run, written by the host gateway (it sees every model and tool call).

Shape: a `run` root span, one `agent` span per agent (child of the run), and short `llm` / `tool` / `span`
(decision) children under their agent. Parent spans live in dicts keyed by id because the calls arrive from
many coroutines and threads, so no ambient OTel context is used; parents are passed explicitly.

Rules: never raise into the caller, no-op when disabled, and a hard span cap (traceroot Pro bills usage).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any

from opentelemetry import trace
from traceroot.span_attributes import SpanAttributes

log = logging.getLogger(__name__)

_SECRET_KEY = re.compile(r"token|key|password|cookie", re.IGNORECASE)
_REDACTED = "[redacted]"


def _scrub(value: Any) -> Any:
    """Recursively replace values under secret-looking keys; JSON-encoded strings are decoded and re-encoded."""
    if isinstance(value, dict):
        return {k: (_REDACTED if _SECRET_KEY.search(str(k)) else _scrub(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    if isinstance(value, str) and value[:1] in "{[":
        try:
            return json.dumps(_scrub(json.loads(value)))
        except ValueError:
            return value
    return value


def redact(attrs: dict[str, Any]) -> dict[str, Any]:
    """traceroot `redact` hook: strip values of attributes whose key matches token|key|password|cookie."""
    return _scrub(attrs)


class Tracer:
    def __init__(
        self,
        enabled: bool,
        max_spans: int = 5000,
        *,
        api_key: str | None = None,
        otel_tracer: Any = None,
        instrument_openai: bool = False,
    ):
        self.max_spans = max_spans
        self.dropped = 0
        self._count = 0
        self._lock = threading.Lock()
        self._run: Any = None
        self._agents: dict[str, Any] = {}
        self._tracer: Any = None
        self._session_id: str | None = None
        self.enabled = False
        if not enabled:
            return
        try:
            if otel_tracer is None:
                import traceroot
                from traceroot import Integration

                client = traceroot.initialize(
                    api_key=api_key, integrations=[Integration.OPENAI] if instrument_openai else None, redact=redact
                )
                if not client.enabled:
                    return
                otel_tracer = trace.get_tracer("bureau")
            self._tracer = otel_tracer
            self.enabled = True
        except Exception:
            log.warning("tracing disabled: init failed", exc_info=True)

    @classmethod
    def from_settings(cls, settings: Any, max_spans: int = 5000) -> Tracer:
        key = getattr(settings, "traceroot_api_key", None)
        instrument = os.environ.get("BUREAU_TRACE_OPENAI") == "1"
        return cls(enabled=bool(key), max_spans=max_spans, api_key=key, instrument_openai=instrument)

    # -- internals ---------------------------------------------------------------------------------------------

    def _open(self, name: str, kind: str, parent: Any, meta: dict[str, Any], start_ns: int | None = None) -> Any:
        """Start a span (not made current) unless disabled or over the cap. Returns the span or None."""
        with self._lock:
            if self._count >= self.max_spans:
                self.dropped += 1
                return None
            self._count += 1
        ctx = trace.set_span_in_context(parent) if parent is not None else None
        span = self._tracer.start_span(name, context=ctx, start_time=start_ns)
        span.set_attribute(SpanAttributes.SPAN_TYPE, kind)
        if self._session_id:
            span.set_attribute(SpanAttributes.TRACE_SESSION_ID, self._session_id)
        span.set_attribute(SpanAttributes.SPAN_METADATA, json.dumps(meta, default=str))
        return span

    def _child(self, agent_id: str, name: str, kind: str, meta: dict[str, Any], **extra: Any) -> None:
        if not self.enabled:
            return
        try:
            with self._lock:
                parent = self._agents.get(agent_id) or self._run
            if parent is None:
                return
            latency = extra.pop("latency", None)
            end_ns = time.time_ns()
            start_ns = end_ns - int(latency * 1e9) if latency else end_ns
            span = self._open(name, kind, parent, meta, start_ns)
            if span is None:
                return
            for k, v in extra.items():
                span.set_attribute(k, v)
            span.end(end_time=end_ns)
        except Exception:
            log.debug("tracing error", exc_info=True)

    # -- public API (pinned) -----------------------------------------------------------------------------------

    def start_run(self, run_id: str, objective: str) -> None:
        if not self.enabled:
            return
        try:
            self._session_id = run_id
            span = self._open(f"run {run_id}", "agent", None, {"run_id": run_id, "objective": objective})
            with self._lock:
                self._run = span
        except Exception:
            log.debug("tracing error", exc_info=True)

    def agent(self, agent_id: str, role: str, vm: str | None) -> None:
        if not self.enabled:
            return
        try:
            with self._lock:
                parent = self._run
            span = self._open(f"{role} {agent_id}", "agent", parent, {"agent_id": agent_id, "role": role, "vm": vm})
            if span is not None:
                with self._lock:
                    self._agents[agent_id] = span
        except Exception:
            log.debug("tracing error", exc_info=True)

    def llm(self, agent_id: str, model: str, usage: dict[str, Any] | None, latency: float | None) -> None:
        """`latency` is seconds; the span is back-dated by it so the trace shows the real duration."""
        extra: dict[str, Any] = {SpanAttributes.LLM_MODEL: model, "latency": latency}
        if usage:
            extra[SpanAttributes.LLM_USAGE] = json.dumps(usage, default=str)
        self._child(agent_id, f"llm {model}", "llm", {"agent_id": agent_id, "model": model}, **extra)

    def tool(self, agent_id: str, name: str, args_summary: str, ok: bool) -> None:
        self._child(agent_id, f"tool {name}", "tool", {"agent_id": agent_id, "args": args_summary[:500], "ok": ok})

    def decision(self, agent_id: str, kind: str, rule: str, verdict: str) -> None:
        meta = {"agent_id": agent_id, "kind": kind, "rule": rule, "verdict": verdict}
        self._child(agent_id, f"decision {kind}: {verdict}", "span", meta)

    def end_agent(self, agent_id: str) -> None:
        if not self.enabled:
            return
        try:
            with self._lock:
                span = self._agents.pop(agent_id, None)
            if span is not None:
                span.end()
        except Exception:
            log.debug("tracing error", exc_info=True)

    def flush(self) -> None:
        """End any open agent and run spans, then push everything to traceroot."""
        if not self.enabled:
            return
        try:
            with self._lock:
                open_spans = list(self._agents.values()) + ([self._run] if self._run is not None else [])
                self._agents.clear()
                self._run = None
            for span in open_spans:
                span.end()
            import traceroot

            traceroot.flush()
        except Exception:
            log.debug("tracing error", exc_info=True)
