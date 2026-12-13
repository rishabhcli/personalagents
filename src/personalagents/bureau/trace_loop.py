"""A traceroot Loop that reads Bureau's own traces on a schedule and records findings as Signals.

``bureau improve --loop run`` creates the Loop (or updates its instructions) from the versioned prompt in
``prompts/trace_audit_loop.md`` and queues a run. ``bureau improve --run`` already reads open Signals
back next to a run's failures. The Loop only records findings: it never changes caps, approvals or
verification.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from .bill_eval import REPO_ROOT

LOOP_NAME = "bureau-trust-audit"
PROMPT = Path(__file__).parent / "prompts" / "trace_audit_loop.md"
# Daily, just before the 17:00 PT submission, over the last six hours of runs: each Loop run spends model budget.
SCHEDULE = {"kind": "daily", "hour": 16, "timezone": "America/Los_Angeles"}
LOOKBACK_HOURS = 6


def _cli(run: Callable, *args: str, group: str = "loops") -> dict:
    cmd = ["traceroot", "--json", group, *args]
    proc = run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        # stderr carries the CLI's error code and message, never the key.
        raise RuntimeError(f"traceroot {group} {args[0]} failed (exit {proc.returncode}): {proc.stderr[-300:]}")
    return json.loads(proc.stdout or "{}")


def project_id(run: Callable) -> str:
    """An API key carries no project, so read it from the newest trace that key can see."""
    rows = _cli(run, "list", "--since", "24h", "--limit", "1", group="traces").get("data") or []
    if not rows or not rows[0].get("project_id"):
        raise RuntimeError("no recent trace to read the traceroot project from. Run Bureau once first")
    return rows[0]["project_id"]


def _id(body: dict) -> str:
    inner = body.get("data", body)
    return inner["id"] if isinstance(inner, dict) else body["id"]


def ensure_loop(*, run: Callable = subprocess.run, queue: bool = True) -> dict:
    """Create the Loop once, keep its instructions in step with the repo, and optionally queue a run."""
    pid = ["--project-id", project_id(run)]
    settings = ["--instructions", PROMPT.read_text(), "--schedule", json.dumps(SCHEDULE)]
    settings += ["--lookback-hours", str(LOOKBACK_HOURS), *pid]
    found = next((lp for lp in _cli(run, "list").get("data", []) if lp.get("name") == LOOP_NAME), None)
    if found:
        loop_id = found["id"]
        _cli(run, "update", loop_id, *settings)
    else:
        loop_id = _id(_cli(run, "create", "--name", LOOP_NAME, *settings))
    if queue:
        _cli(run, "run", loop_id, *pid)
    return {"loop_id": loop_id, "created": found is None, "queued": queue}
