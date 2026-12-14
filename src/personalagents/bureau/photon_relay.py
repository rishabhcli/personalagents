"""Private, per-run approval link. Only Bureau Live talks to Photon when it launches a child."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import socket
import time
from collections.abc import AsyncIterator

from .approval import PhotonChannel, parse_denial, parse_reply

log = logging.getLogger("bureau.relay")


class PhotonRelay:
    """Service side. One open prompt, bound to this child and the existing Photon conversation."""

    def __init__(self, photon: PhotonChannel):
        self.photon = photon
        self.pending: tuple[str, float, asyncio.StreamWriter] | None = None
        self._sent = asyncio.Event()

    async def reply(self, text: str, created_at: float | None) -> bool:
        prompt = self.pending
        if not prompt:
            return False
        code, opened, writer = prompt
        # Allow 5s for minor clock skew between Photon's server timestamp and the local Mac clock.
        if created_at is None or created_at < opened - 5.0 or writer.is_closing():
            return False
        if not (parse_reply(text, code) or parse_denial(text, code)):
            return False
        # A very fast answer can arrive while Photon is still returning the POST response.
        await self._sent.wait()
        if self.pending is not prompt:
            return False
        self.pending = None
        writer.write(json.dumps(text).encode() + b"\n")
        await writer.drain()
        return True

    @contextlib.asynccontextmanager
    async def link(self):
        parent, child = socket.socketpair()
        with child, parent:
            reader, writer = await asyncio.open_connection(sock=parent)
            task = asyncio.create_task(self._serve(reader, writer))
            try:
                yield child
            finally:
                self.pending = None
                self._sent.set()
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, OSError):
                    await task
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while line := await reader.readline():
            self.pending = None
            text = json.loads(line)
            match = re.fullmatch(r"Reply YES ([0-9]{4})(?: to approve all| or NO \1)\.", text.splitlines()[-1])
            if not match:
                log.warning("iMessage approval rejected: missing approval instruction")
                self._sent.set()
                writer.write(b"false\n")
                await writer.drain()
                continue
            self._sent.clear()
            self.pending = (match[1], time.time(), writer)
            try:
                async with asyncio.timeout(30):
                    await self.photon.send(text)
            except Exception as exc:
                log.warning("iMessage approval unavailable (%s). Use Mission Control.", type(exc).__name__)
                self.pending = None
                writer.write(b"false\n")
            else:
                writer.write(b"true\n")
            finally:
                self._sent.set()
            await writer.drain()


class RelayedPhotonChannel:
    """Child side. Requests go to the parent's socket, never to stdout or the dashboard."""

    name = "photon"

    def __init__(self, fd: int):
        self.sock = socket.socket(fileno=fd)
        self.sock.set_inheritable(False)

    async def start(self) -> None:
        self.reader, self.writer = await asyncio.open_connection(sock=self.sock)

    async def stop(self) -> None:
        self.writer.close()
        with contextlib.suppress(OSError):
            await self.writer.wait_closed()

    def drain(self) -> None:
        pass  # The service accepts only a matching reply created after this prompt opened.

    async def send(self, text: str) -> None:
        self.writer.write(json.dumps(text).encode() + b"\n")
        await self.writer.drain()
        if await asyncio.wait_for(self.reader.readline(), 35) != b"true\n":
            raise RuntimeError("iMessage prompt unavailable")

    async def replies(self) -> AsyncIterator[tuple[str, str]]:
        while line := await self.reader.readline():
            yield "photon", json.loads(line)
