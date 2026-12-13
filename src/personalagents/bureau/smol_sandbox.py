"""One smol microVM per agent; the host gateway is the only way out of any VM.

How an agent is contained (the submission's "How is your agent contained?"):

- Each agent's whole loop (``vm_agent.py``, stdlib only) runs in its own microVM, 1 vCPU and 128 MB, as the
  unprivileged user ``bureau`` (uid 1000), from ``/opt/bureau/vm_agent.py``, which root owns.
- Egress: ``allow_cidrs=["192.0.2.1/32"]``, a TEST-NET address that routes nowhere, and ``allow_hosts=[]``, so no
  name resolves. The VMM refuses everything else and logs each refusal in the VM's ``egress-denials.log``;
  ``kill`` copies that log to ``runs/<run>/egress/<agent>.log`` before it deletes the VM.
- The VMM hands every admitted flow to :class:`Interceptor` on ``127.0.0.1:8791`` together with the VM's own
  random 32-byte token, which the guest never sees. Only ``192.0.2.1:<gateway port>`` is spliced, to the gateway on
  ``127.0.0.1``; any other destination is reset and logged in that agent's egress log.
- Identity is stamped outside the VM: the interceptor records each spliced flow's upstream source port, and the
  gateway's auth calls :meth:`SmolSandbox.identity_for_port` to check that a request's bearer token belongs to the
  VM it came from. No key enters a VM; a VM holds only its own gateway token.

Spikes S1 and S1b (``runs/spikes/``) verified every mechanism used here on smolmachines 1.40.5.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import functools
import hashlib
import logging
import secrets
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from smol import ConnectOptions, EgressInterceptor, ExecOptions, Machine, MachineConfig, ResourceSpec

from personalagents.bureau import vm_agent
from personalagents.bureau.settings import BureauSettings

log = logging.getLogger(__name__)

IMAGE = "python:3.12-slim"
SENTINEL_IP = "192.0.2.1"  # TEST-NET-1: the only address a guest may dial; it leads nowhere but the interceptor
AGENT_PATH = "/opt/bureau/vm_agent.py"
AGENT_USER = "bureau"  # uid 1000, created in the warm base: the agent never runs as root
WORKSPACE = "/workspace"  # each VM's own ext4 disk, handed to AGENT_USER in the base
BRANCH_CHUNK = 25  # branch_batch is all-or-nothing, so bursts are branched in chunks (S1)
BOOT_THREADS = 16  # S1b rebound 50 children with 16 threads, 0.48 s p50 each
DELETE_PARALLEL = 8  # S1: 32-way parallel deletes raced in the engine
REAP_GRACE_S = 3.0  # a VM is probed for a live agent only this long after its agent started
EGRESS_CACHE = Path.home() / "Library" / "Caches" / "smolvm" / "vms"
LOCAL = ConnectOptions(target="local")  # never the cloud, even if SMOL_CLOUD_TOKEN is set

MAGIC = b"SMOLICPT\x01"  # interceptor preamble magic + protocol version 1
PREAMBLE_LEN = 48  # magic 8, version 1, token 32, family 1, port 2, IPv4 4
PREAMBLE_TIMEOUT_S = 5.0
ALLOW, DENY = b"\x00", b"\x01"  # any byte but 0x00 resets the guest's flow
MAX_DENIAL_LINES = 1000  # per agent, kept for its egress log

_BASE_SETUP = (
    f"useradd --uid 1000 --user-group --no-create-home --home-dir {WORKSPACE} --shell /usr/sbin/nologin {AGENT_USER}"
    f" && chown {AGENT_USER}:{AGENT_USER} {WORKSPACE} && sync"
)
_AGENT_RUNNING = "grep -qs 'vm_agen[t]' /proc/[0-9]*/cmdline"  # the [t] keeps the probe from matching itself
_delete_slots = threading.BoundedSemaphore(DELETE_PARALLEL)


class SandboxError(RuntimeError):
    """A smol sandbox operation failed."""


class SandboxFull(SandboxError):
    """spawn() would exceed settings.max_vms."""


def guest_resources() -> ResourceSpec:
    """1 vCPU and 128 MB (S1), with egress to the sentinel only.

    ``allow_hosts=[]`` turns DNS off for every name, and each lookup is refused and logged. With ``allow_cidrs``
    alone the guest resolves any name through the host's resolver (checked 13 Dec), a DNS exfiltration channel.
    """
    return ResourceSpec(cpus=1, memory_mb=128, allow_cidrs=[f"{SENTINEL_IP}/32"], allow_hosts=[])


def egress_log_path(vm_name: str) -> Path:
    """Where smolvm keeps a VM's refusal log; it is deleted with the VM (formula verified in S1)."""
    return EGRESS_CACHE / hashlib.sha256(vm_name.encode()).hexdigest()[:16] / "egress-denials.log"


async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while data := await src.read(65536):
            dst.write(data)
            await dst.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        with contextlib.suppress(OSError, RuntimeError):
            if not dst.is_closing() and dst.can_write_eof():
                dst.write_eof()


class Interceptor:
    """Host side of smol's ``EgressInterceptor``: an asyncio TCP service on its own thread.

    Wire contract (smolmachines 1.40.5, read off the wire in spike S1b): for each guest flow its allowlist admits,
    the VMM connects here and sends ``b"SMOLICPT" | 0x01 | token (32 raw bytes) | family 0x04 | port (2 bytes,
    big-endian) | IPv4 (4 bytes)``. We answer ``0x00`` and then splice raw bytes both ways, or any other byte to
    reset the guest's flow. The guest's ``connect()`` succeeds before the verdict, so a deny looks like a reset.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 8791) -> None:
        self.host, self.port = host, port  # port 0 picks a free port at start()
        self._routes: dict[bytes, tuple[str, int]] = {}  # token -> (agent_id, gateway port)
        self._ports: dict[int, tuple[str]] = {}  # upstream source port -> (agent_id,), while the flow lives
        self._denials: dict[str, list[str]] = {}
        self._tasks: set[asyncio.Task] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"

    def register(self, token: bytes, agent_id: str, gateway_port: int) -> None:
        """Splice this token's flows to ``192.0.2.1:gateway_port`` on to the gateway at ``127.0.0.1:gateway_port``."""
        self._routes[token] = (agent_id, gateway_port)

    def unregister(self, token: bytes) -> None:
        self._routes.pop(token, None)

    def identity_for_port(self, port: int) -> str | None:
        """The agent whose spliced flow reaches the gateway from this source port, if any."""
        entry = self._ports.get(port)
        return entry[0] if entry else None

    def pop_denials(self, agent_id: str) -> list[str]:
        return self._denials.pop(agent_id, [])

    def _deny(self, agent_id: str, what: str) -> None:
        lines = self._denials.setdefault(agent_id, [])
        if len(lines) < MAX_DENIAL_LINES:
            lines.append(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}]: interceptor denied {what}")

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        upstream: asyncio.StreamWriter | None = None
        port = flow = None
        try:
            head = await asyncio.wait_for(reader.readexactly(PREAMBLE_LEN), PREAMBLE_TIMEOUT_S)
            route = self._routes.get(head[9:41]) if head[:9] == MAGIC else None
            dst_ip, dst_port = socket.inet_ntop(socket.AF_INET, head[44:48]), int.from_bytes(head[42:44], "big")
            if route is None or head[41] != 4 or (dst_ip, dst_port) != (SENTINEL_IP, route[1]):
                if route is not None:
                    self._deny(route[0], f"connect to {dst_ip}:{dst_port} (only the gateway is spliced)")
                writer.write(DENY)
                return
            try:
                up_reader, upstream = await asyncio.open_connection("127.0.0.1", route[1])
            except OSError:  # gateway down: the guest sees a reset, and vm_agent retries with backoff
                writer.write(DENY)
                return
            port, flow = upstream.get_extra_info("sockname")[1], (route[0],)
            self._ports[port] = flow
            writer.write(ALLOW)
            await writer.drain()
            await asyncio.gather(_pipe(reader, upstream), _pipe(up_reader, writer))
        except (asyncio.IncompleteReadError, TimeoutError, ConnectionError, OSError):
            pass
        finally:
            # Forget the port while our socket still holds it, so a later flow on the same port is never mislabelled.
            if port is not None and self._ports.get(port) is flow:
                del self._ports[port]
            for w in (writer, upstream):
                if w is not None:
                    w.close()
            if task is not None:
                self._tasks.discard(task)

    def start(self) -> None:
        """Listen on its own thread and event loop. Raises OSError when the port is taken."""
        if self._thread is not None:
            return
        ready, errors = threading.Event(), []

        def serve() -> None:
            loop = asyncio.new_event_loop()
            try:
                self._server = loop.run_until_complete(
                    asyncio.start_server(self._handle, self.host, self.port, backlog=1024)
                )
            except OSError as e:
                errors.append(e)
                loop.close()
                ready.set()
                return
            self.port = self._server.sockets[0].getsockname()[1]
            self._loop = loop
            ready.set()
            try:
                loop.run_forever()
            finally:
                loop.close()

        thread = threading.Thread(target=serve, name="bureau-interceptor", daemon=True)
        thread.start()
        if not ready.wait(10):
            raise SandboxError("interceptor did not start")
        if errors:
            raise errors[0]
        self._thread = thread

    async def _close(self) -> None:
        assert self._server is not None
        self._server.close()
        tasks = list(self._tasks)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._server.wait_closed(), 2)

    def stop(self) -> None:
        """Close the listener and every spliced flow, then stop the thread."""
        loop, thread = self._loop, self._thread
        self._loop = self._thread = None
        if loop is None or thread is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._close(), loop).result(10)
        except Exception:  # noqa: BLE001 - stopping is best effort
            log.warning("interceptor did not close cleanly", exc_info=True)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(10)


def _delete(name: str) -> None:
    """Delete one VM, at most DELETE_PARALLEL at once per process, retrying the engine's transient races."""
    err: Exception | None = None
    with _delete_slots:
        for attempt in range(4):
            try:
                Machine.delete_by_name(name, LOCAL)  # succeeds when the VM is already gone
                return
            except Exception as e:  # noqa: BLE001 - parallel deletes race and may name another VM
                err = e
                time.sleep(0.4 * (attempt + 1))
    raise SandboxError(f"could not delete VM {name}: {err}")


def _agent_running(machine: Machine) -> bool | None:
    """Whether vm_agent still runs in the VM; None when the probe itself failed."""
    try:
        r = machine.exec(["sh", "-c", _AGENT_RUNNING], ExecOptions(timeout=10))
    except Exception:  # noqa: BLE001 - a VM that cannot answer is not reaped on a guess
        return None
    return {0: True, 1: False}.get(r.exit_code)


@dataclass
class _VM:
    agent_id: str
    name: str
    machine: Machine
    token: bytes  # interceptor token; never leaves the host
    started_at: float


@dataclass
class _SpawnRequest:
    agent_id: str
    token: str  # the agent's gateway bearer token (BUREAU_AGENT_TOKEN)
    gateway_port: int
    future: asyncio.Future[str]


class SmolSandbox:
    """One smol microVM per agent. Satisfies the Sandbox protocol: ``spawn``, ``kill``, ``alive``, ``shutdown``.

    ``start()`` (run by the first ``spawn`` if not called) starts the interceptor, deletes VMs that a crashed run
    left behind (VMs are detached, so they outlive their controller) and builds the warm base once.
    ``spawn`` calls that arrive together are branched in one ``branch_batch``, so ``asyncio.gather`` them for bursts.
    Each child is rebooted bound to the interceptor with its own token, and ``vm_agent.py`` starts in the background
    as ``bureau``. A reaper deletes the VMs of agents that exited, so ``alive()`` falls as agents retire, as host
    processes do. Give :meth:`identity_for_port` to the gateway.
    """

    def __init__(
        self,
        settings: BureauSettings,
        run_dir: str | Path,
        *,
        prefix: str = "bureau-",
        interceptor_port: int = 8791,
        reap_interval_s: float | None = 5.0,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self.run_dir = Path(run_dir)
        self.prefix = prefix
        self.reap_interval_s = reap_interval_s
        self.now = now
        self._base_name = f"{prefix}base"
        self._icpt = Interceptor("127.0.0.1", interceptor_port)
        self._pool = ThreadPoolExecutor(BOOT_THREADS, thread_name_prefix="bureau-smol")
        self._start_lock = asyncio.Lock()
        self._base: Machine | None = None
        self._vms: dict[str, _VM] = {}
        self._booting: set[str] = set()
        self._killing: dict[str, asyncio.Future[None]] = {}
        self._queue: deque[_SpawnRequest] = deque()
        self._tasks: set[asyncio.Task] = set()  # the branch batcher and boots in flight
        self._batcher: asyncio.Task | None = None
        self._reaper: asyncio.Task | None = None
        self._started = False
        self._closed = False

    # ------------------------------------------------------------------ Sandbox protocol

    async def start(self) -> None:
        """Start the interceptor, sweep VMs an earlier run left, and build the warm base. Idempotent."""
        async with self._start_lock:
            if self._started:
                return
            if self._closed:
                raise SandboxError("SmolSandbox was shut down")
            try:
                self._icpt.start()  # binding first makes a second concurrent run fail here, before it sweeps
            except OSError as e:
                raise SandboxError(f"interceptor cannot listen on {self._icpt.address} ({e}); is a run active?") from e
            atexit.register(self._atexit)
            try:
                stale = await self._run(self._sweep)
                if stale:
                    log.warning("deleted %d VMs left by an earlier run: %s", len(stale), stale)
                self._base = await self._run(self._build_base)
            except BaseException:
                await self._run(self._sweep)
                self._icpt.stop()
                atexit.unregister(self._atexit)
                raise
            self._started = True
            if self.reap_interval_s:
                self._reaper = asyncio.create_task(self._reap_loop())

    async def spawn(self, agent_id: str, token: str, gateway_url: str) -> str:
        """Boot a VM running ``vm_agent.py`` for this agent and return the VM's name (store it in ``agents.vm``).

        ``token`` is the agent's gateway bearer token. ``gateway_url`` is where the gateway listens on the host;
        only its port is used, since the guest dials ``http://192.0.2.1:<port>`` and the interceptor splices that to
        ``127.0.0.1:<port>``.
        """
        if self._closed:
            raise SandboxError("SmolSandbox was shut down")
        if agent_id in self._vms or agent_id in self._booting or agent_id in self._killing:
            raise SandboxError(f"agent {agent_id} already has a VM")
        if self.alive() >= self.settings.max_vms:
            raise SandboxFull(
                f"cannot spawn {agent_id}: {self.alive()} VMs alive, settings.max_vms={self.settings.max_vms} "
                "(S1: the hypervisor refuses VMs past ~128)"
            )
        self._booting.add(agent_id)  # holds the slot, so concurrent spawns respect max_vms
        try:
            await self.start()
            if self._closed:
                raise SandboxError("SmolSandbox was shut down")
            future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            self._queue.append(_SpawnRequest(agent_id, token, self._gateway_port(gateway_url), future))
            if self._batcher is None or self._batcher.done():
                self._batcher = self._track(self._branch_queued())
        except BaseException:
            self._booting.discard(agent_id)
            raise
        return await future

    async def kill(self, agent_id: str) -> None:
        """Copy the VM's egress log to ``runs/<run>/egress/<agent>.log``, then delete the VM. Idempotent."""
        pending = self._killing.get(agent_id)
        if pending is None:
            vm = self._vms.pop(agent_id, None)
            if vm is None:
                return
            self._icpt.unregister(vm.token)  # no new flows from this VM
            pending = asyncio.ensure_future(self._run(self._teardown, vm))
            self._killing[agent_id] = pending
            pending.add_done_callback(lambda _: self._killing.pop(agent_id, None))
        await asyncio.shield(pending)

    def alive(self) -> int:
        """Agents with a VM, counting spawns in flight."""
        return len(self._vms) + len(self._booting)

    def identity_for_port(self, port: int) -> str | None:
        """The agent whose VM opened the gateway connection with this source port (``request.client.port``)."""
        return self._icpt.identity_for_port(port)

    async def shutdown(self) -> None:
        """Delete every VM, copying each agent's egress log first, then the base; stop the interceptor."""
        if self._closed:
            return
        self._closed = True
        if not self._started:
            return
        if self._reaper is not None:
            self._reaper.cancel()
            await asyncio.gather(self._reaper, return_exceptions=True)
        while self._tasks:  # queued and booting spawns land first, so their VMs are known
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
        await asyncio.gather(*(self.kill(a) for a in list(self._vms)), return_exceptions=True)
        await asyncio.gather(*list(self._killing.values()), return_exceptions=True)
        try:
            left = [n for n in await self._run(self._sweep) if n != self._base_name]
            if left:
                log.warning("shutdown swept VMs that kill() did not delete: %s", left)
        finally:
            self._icpt.stop()
            atexit.unregister(self._atexit)
            self._pool.shutdown(wait=False)

    # ------------------------------------------------------------------ spawning

    def _vm_name(self, agent_id: str) -> str:
        return f"{self.prefix}{agent_id}"

    def _gateway_port(self, gateway_url: str) -> int:
        try:
            port = urlsplit(gateway_url).port
        except ValueError:
            port = None
        return port or self.settings.gateway_port

    def _build_base(self) -> Machine:
        config = MachineConfig(
            name=self._base_name, image=IMAGE, branchable=True, detach=True, resources=guest_resources()
        )
        base = Machine.create(config, LOCAL)
        base.write_file(AGENT_PATH, Path(vm_agent.__file__).read_bytes(), 0o644)
        r = base.exec(["sh", "-c", _BASE_SETUP], ExecOptions(timeout=60))
        if r.exit_code != 0:
            raise SandboxError(f"warm base setup failed: {(r.stderr or r.stdout).strip()[:300]}")
        return base

    async def _branch_queued(self) -> None:
        """Branch every queued spawn from the warm base, up to BRANCH_CHUNK per branch_batch call."""
        assert self._base is not None
        while self._queue:
            chunk = [self._queue.popleft() for _ in range(min(BRANCH_CHUNK, len(self._queue)))]
            names = [self._vm_name(r.agent_id) for r in chunk]
            try:
                kids = await self._run(functools.partial(self._base.branch_batch, names=names))
            except Exception as e:  # noqa: BLE001 - the batch rolled back; fail these spawns, keep serving others
                for r in chunk:
                    self._fail(r, SandboxError(f"branch_batch failed for {names}: {e}"))
                continue
            by_name = {k.name: k for k in kids}
            for r in chunk:
                kid = by_name.get(self._vm_name(r.agent_id))
                if kid is None:
                    self._fail(r, SandboxError(f"branch_batch returned no VM for {r.agent_id}"))
                else:
                    self._track(self._boot(r, kid))

    async def _boot(self, req: _SpawnRequest, kid: Machine) -> None:
        token = secrets.token_bytes(32)
        self._icpt.register(token, req.agent_id, req.gateway_port)
        env = {
            "BUREAU_GATEWAY_URL": f"http://{SENTINEL_IP}:{req.gateway_port}",
            "BUREAU_AGENT_TOKEN": req.token,
            "BUREAU_WORKSPACE": WORKSPACE,
        }
        try:
            await self._run(self._boot_sync, kid, token.hex(), env)
        except Exception as e:  # noqa: BLE001
            self._icpt.unregister(token)
            with contextlib.suppress(SandboxError):
                await self._run(_delete, kid.name)
            self._fail(req, SandboxError(f"booting {kid.name} failed: {type(e).__name__}: {str(e)[:200]}"))
            return
        self._vms[req.agent_id] = _VM(req.agent_id, kid.name, kid, token, self.now())
        self._booting.discard(req.agent_id)
        if not req.future.done():
            req.future.set_result(kid.name)

    def _boot_sync(self, kid: Machine, token_hex: str, env: dict[str, str]) -> None:
        # The SDK refuses branchable + interceptor at create, so each child is cold-booted bound to its own token.
        kid.stop()
        kid.start(EgressInterceptor(self._icpt.address, token_hex))
        kid.exec(["python3", AGENT_PATH], ExecOptions(env=env, background=True, user=AGENT_USER))

    def _fail(self, req: _SpawnRequest, error: Exception) -> None:
        self._booting.discard(req.agent_id)
        if not req.future.done():
            req.future.set_exception(error)

    # ------------------------------------------------------------------ teardown

    def _teardown(self, vm: _VM) -> None:
        try:
            self._save_egress(vm.agent_id, vm.name)
        except OSError:
            log.warning("could not copy the egress log of %s", vm.name, exc_info=True)
        try:
            _delete(vm.name)
        except SandboxError:
            log.warning("could not delete %s; shutdown will sweep it", vm.name, exc_info=True)

    def _save_egress(self, agent_id: str, vm_name: str) -> Path:
        src = egress_log_path(vm_name)
        if not src.parent.exists():
            log.warning("no smolvm cache dir for %s at %s: its refusals were not copied", vm_name, src.parent)
        text = src.read_text(errors="replace") if src.exists() else ""  # the file appears at the first refusal
        text += "".join(f"{line}\n" for line in self._icpt.pop_denials(agent_id))
        dest = self.run_dir / "egress" / f"{agent_id}.log"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
        return dest

    def _sweep(self, parallel: bool = True) -> list[str]:
        """Delete every VM with our prefix, branches before the base; re-list and retry. Returns what it found."""
        found: list[str] | None = None
        for _ in range(3):
            left = [m.name for m in Machine.list(LOCAL) if m.name.startswith(self.prefix)]
            found = left if found is None else found
            if not left:
                break
            for group in ([n for n in left if n != self._base_name], [n for n in left if n == self._base_name]):
                if parallel and len(group) > 1:
                    with ThreadPoolExecutor(DELETE_PARALLEL) as ex:
                        list(ex.map(self._try_delete, group))
                else:
                    for name in group:
                        self._try_delete(name)
        return found or []

    @staticmethod
    def _try_delete(name: str) -> None:
        try:
            _delete(name)
        except SandboxError as e:
            log.warning("%s", e)

    def _atexit(self) -> None:
        """Last resort when shutdown() never ran: the VMs are detached, so nothing else would delete them."""
        if self._closed:
            return
        self._closed = True
        for vm in list(self._vms.values()):
            with contextlib.suppress(Exception):
                self._save_egress(vm.agent_id, vm.name)
        with contextlib.suppress(Exception):
            self._sweep(parallel=False)  # no new threads during interpreter shutdown
        self._icpt.stop()

    # ------------------------------------------------------------------ reaper

    async def _reap_loop(self) -> None:
        """Delete the VMs of agents whose vm_agent exited, so alive() falls as agents retire."""
        assert self.reap_interval_s
        while True:
            await asyncio.sleep(self.reap_interval_s)
            try:
                cutoff = self.now() - REAP_GRACE_S
                vms = [v for v in self._vms.values() if v.started_at <= cutoff]
                running = await asyncio.gather(*(self._run(_agent_running, v.machine) for v in vms))
                exited = [v.agent_id for v, r in zip(vms, running, strict=True) if r is False]
                exited = [a for a in exited if a in self._vms]
                if exited:
                    log.info("agents exited, deleting their VMs: %s", exited)
                    await asyncio.gather(*(self.kill(a) for a in exited))
            except Exception:  # noqa: BLE001 - the reaper must outlive one bad sweep
                log.warning("reaper sweep failed", exc_info=True)

    # ------------------------------------------------------------------ helpers

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        """Run a blocking smol SDK call on the sandbox's thread pool."""
        return await asyncio.get_running_loop().run_in_executor(self._pool, functools.partial(fn, *args))

    def _track(self, coro: Any) -> asyncio.Task:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task
