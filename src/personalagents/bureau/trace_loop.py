"""A traceroot Loop that reads Bureau's own traces on a schedule and records findings as Signals.

``bureau improve --loop run`` creates the Loop (or updates its instructions) from the versioned prompt in
``prompts/trace_audit_loop.md`` and queues a run. ``bureau improve --run`` already reads open Signals
back next to a run's failures. The Loop only records findings: it never changes caps, approvals or
verification.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from .bill_eval import REPO_ROOT

LOOP_NAME = "bureau-trust-audit"
PROMPT = Path(__file__).parent / "prompts" / "trace_audit_loop.md"
# Daily, just before the 17:00 PT submission, over the last six hours of runs: each Loop run spends model budget.
SCHEDULE = {"kind": "daily", "hour": 16, "timezone": "America/Los_Angeles"}
LOOKBACK_HOURS = 6


def _cli(run: Callable, *args: str, group: str = "loops", project: str | None = None) -> dict:
    if group == "loops":
        # Loops refuse the project API key and need `traceroot login`. Keep the key out of reach: the CLI reads
        # it from the environment and from ./.env.
        env = {k: v for k, v in os.environ.items() if k != "TRACEROOT_API_KEY"}
        cmd, cwd = ["traceroot", "--json", "--project", str(project), group, *args], Path(tempfile.gettempdir())
    else:
        env, cmd, cwd = dict(os.environ), ["traceroot", "--json", group, *args], REPO_ROOT
    proc = run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        # stderr carries the CLI's error code and message, never the key.
        hint = " Creating a Loop needs `traceroot login` first." if group == "loops" and proc.returncode == 3 else ""
        raise RuntimeError(f"traceroot {group} {args[0]} failed (exit {proc.returncode}): {proc.stderr[-300:]}{hint}")
    return json.loads(proc.stdout or "{}")


def project_id(run: Callable) -> str:
    """Read the project from the newest trace, with the project API key (a Loop command cannot)."""
    rows = _cli(run, "list", "--since", "24h", "--limit", "1", group="traces").get("data") or []
    if not rows or not rows[0].get("project_id"):
        raise RuntimeError("no recent trace to read the traceroot project from. Run Beehive Bureau once first")
    return rows[0]["project_id"]


def _id(body: dict) -> str:
    inner = body.get("loop") or body.get("data") or body
    return inner["id"]


def ensure_loop(*, run: Callable = subprocess.run, queue: bool = True) -> dict:
    """Create the Loop once, keep its instructions in step with the repo, and optionally queue a run."""
    project = project_id(run)
    pid = ["--project-id", project]
    settings = ["--instructions", PROMPT.read_text(), "--schedule", json.dumps(SCHEDULE)]
    settings += ["--lookback-hours", str(LOOKBACK_HOURS), *pid]
    listed = _cli(run, "list", "--search", LOOP_NAME, "--limit", "200", project=project).get("data", [])
    found = next((lp for lp in listed if lp.get("name") == LOOP_NAME), None)
    if found:
        loop_id = found["id"]
        _cli(run, "update", loop_id, *settings, project=project)
    else:
        loop_id = _id(_cli(run, "create", "--name", LOOP_NAME, *settings, project=project))
    if queue:
        _cli(run, "run", loop_id, *pid, project=project)
    return {"loop_id": loop_id, "created": found is None, "queued": queue}
