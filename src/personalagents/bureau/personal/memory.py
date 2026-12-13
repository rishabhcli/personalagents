"""Aside's local, read-only memory interface. No browser, history, or filesystem tools."""

import asyncio
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath

from . import PersonalError, run_local

_SENSITIVE = re.compile(
    r"(?i)\b(?:password|passcode|passphrase|otp|totp|api[ _-]?key|bearer|(?:access|refresh)[ _-]?token|"
    r"session[ _-]?(?:id|cookie)|secret|private[ _-]?key|recovery[ _-]?(?:code|phrase)|authorization)\b"
    r"|(?:gh[pousr]_|github_pat_|sk-|xox[baprs]-)[a-zA-Z0-9_-]{8,}|[A-Za-z0-9+=]{48,}"
)


def clean(text: str, limit: int = 600) -> str:
    """Drop obvious credential-bearing lines. This is extra hygiene, not the privacy boundary."""
    lines = [line for line in text.splitlines() if not _SENSITIVE.search(line)]
    plain = " ".join(" ".join(lines).split())
    return "".join(ch for ch in plain if not unicodedata.category(ch).startswith("C"))[:limit]


@dataclass(frozen=True, repr=False)
class Note:
    path: str
    line: int
    text: str


def inventory() -> dict[str, str]:
    rows = json.loads(run_local(["aside", "memory", "list", "--json"]))
    paths = {}
    for row in rows:
        path = row["path"]
        rel = PurePosixPath(path)
        if (
            not rel.is_absolute()
            and ".." not in rel.parts
            and str(rel) == path
            and rel.suffix == ".md"
            and PurePosixPath(row["absolutePath"]).is_relative_to("/")
            and PurePosixPath(row["absolutePath"]).parts[-len(rel.parts) :] == rel.parts
        ):
            paths[row["absolutePath"]] = path
    if not paths:
        raise PersonalError("Aside returned no Markdown. Check its local Memory settings.")
    return paths


async def _retrieve(session, paths: dict[str, str], queries: list[str]) -> list[Note]:
    async def call(tool, args):
        result = await session.call_tool(tool, args)
        if result.is_error or len(result.content) != 1 or result.content[0].type != "text":
            raise PersonalError("Aside could not read memory.")
        return result.content[0].text

    matches = await call("memory_search", {"queries": queries, "max_results": 8})
    notes = []
    seen = set()
    # Aside MCP currently returns numbered path#Lline headers, followed by untrusted excerpts.
    for absolute, number in re.findall(r"(?m)^\d+\. (.+\.md)#L(\d{1,8})$", matches):
        path = paths.get(absolute)
        line = int(number)
        if not path or path in seen or line < 1 or _SENSITIVE.search(path):
            continue
        raw = await call("memory_read", {"path": path, "offset": line, "limit": 6})
        text = clean(re.sub(r"\n\[Lines \d+-\d+ of \d+\..*?\]\s*$", "", raw))
        if text:
            seen.add(path)
            notes.append(Note(path, line, text))
        if len(notes) == (5 if len(queries) == 1 else 24):
            break
    return notes


async def _search(queries: list[str]) -> list[Note]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    paths = inventory()
    params = StdioServerParameters(command="aside", args=["mcp", "--memory"])
    with open(os.devnull, "w") as errors:
        async with (
            asyncio.timeout(30),
            stdio_client(params, errlog=errors) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            return await _retrieve(session, paths, queries)


def search(queries: list[str]) -> list[Note]:
    try:
        notes = asyncio.run(_search(queries))
    except Exception:
        raise PersonalError("Aside memory unavailable. Check Aside and its local Memory connection.") from None
    if not notes:
        raise PersonalError("No usable Aside Markdown matched. Try a more specific topic.")
    return notes
