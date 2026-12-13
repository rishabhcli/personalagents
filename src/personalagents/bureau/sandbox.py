"""Where agents run. `Sandbox` is the pinned protocol; `HostSandbox` runs each agent as a host subprocess.

Host mode is the dev path: the same stdlib `vm_agent.py` that runs inside a smol microVM runs here as
`python vm_agent.py`, with a scrubbed environment (no API key ever reaches an agent) and its own workspace
`runs/<run>/ws/<agent_id>`. The smol path lives in `smol_sandbox.py`.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Protocol, runtime_checkable

VM_AGENT = Path(__file__).with_name("vm_agent.py")
# The only parent variables an agent inherits; none of them is a secret.
PASS_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")


@runtime_checkable
class Sandbox(Protocol):
    async def spawn(self, agent_id: str, token: str, gateway_url: str) -> str: ...

    async def kill(self, agent_id: str) -> None: ...

    def alive(self) -> int: ...

    async def shutdown(self) -> None: ...


async def _wait(proc: subprocess.Popen, timeout_s: float) -> bool:
    """Poll without blocking the event loop; True once the process has exited."""
    end = time.monotonic() + timeout_s
    while proc.poll() is None:
        if time.monotonic() >= end:
            return False
        await asyncio.sleep(0.05)
    return True


class HostSandbox:
    """One `vm_agent.py` subprocess per agent (BUREAU_SANDBOX=host)."""

    def __init__(self, run_dir: str | Path, *, python: str = sys.executable, grace_s: float = 3.0):
        self.run_dir = Path(run_dir).resolve()
        self.python = python
        self.grace_s = grace_s
        self._procs: dict[str, subprocess.Popen] = {}

    def workspace(self, agent_id: str) -> Path:
        return self.run_dir / "ws" / agent_id

    async def spawn(self, agent_id: str, token: str, gateway_url: str) -> str:
        ws = self.workspace(agent_id)
        ws.mkdir(parents=True, exist_ok=True)
        logs = self.run_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
        env.update(
            BUREAU_GATEWAY_URL=gateway_url,
            BUREAU_AGENT_TOKEN=token,
            BUREAU_WORKSPACE=str(ws),
            PYTHONUNBUFFERED="1",
        )
        with open(logs / f"{agent_id}.log", "ab") as log:
            proc = subprocess.Popen(
                [self.python, str(VM_AGENT)],
                cwd=ws,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        self._procs[agent_id] = proc
        return f"host-{agent_id}-{proc.pid}"

    async def kill(self, agent_id: str) -> None:
        proc = self._procs.get(agent_id)
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        if not await _wait(proc, self.grace_s):
            proc.kill()
            await _wait(proc, self.grace_s)

    def alive(self) -> int:
        return sum(1 for p in self._procs.values() if p.poll() is None)

    def exit_code(self, agent_id: str) -> int | None:
        proc = self._procs.get(agent_id)
        return None if proc is None else proc.poll()

    async def shutdown(self) -> None:
        live = [p for p in self._procs.values() if p.poll() is None]
        for p in live:
            p.terminate()
        await asyncio.gather(*(_wait(p, self.grace_s) for p in live))
        for p in live:
            if p.poll() is None:
                p.kill()
        await asyncio.gather(*(_wait(p, self.grace_s) for p in live))
