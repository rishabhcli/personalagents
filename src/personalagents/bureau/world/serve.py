"""In-process Bayline world: `WorldClient` (httpx over ASGI), the path proxy for Notte browsers, `html_to_text`."""

from __future__ import annotations

import inspect
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx
import yaml

EXAMPLE_URL_RE = re.compile(r"https?://([a-z0-9-]+)\.example(?=/|\"|'|\s|<|\)|\]|,|$)", re.IGNORECASE)
ROOT_ATTR_RE = re.compile(r"""(\b(?:href|action|src)=["'])/(?!x/|/)""", re.IGNORECASE)
PROXY_PATH_RE = re.compile(r"^/x/([^/]+)/s/([a-z0-9-]+)(/.*)?$")
BLOCK_TAGS = {
    "p",
    "div",
    "h1",
    "h2",
    "h3",
    "h4",
    "li",
    "ul",
    "ol",
    "br",
    "section",
    "header",
    "footer",
    "form",
    "table",
    "pre",
}


@dataclass
class WorldResponse:
    status: int
    text: str
    headers: dict[str, str] = field(default_factory=dict)
    accepted: bool = True


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.cur: list[str] = []
        self.row: list[str] | None = None
        self.cell: list[str] = []
        self.skip = 0
        self.href: str | None = None
        self.in_select: str | None = None

    def _flush(self) -> None:
        t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        if t:
            self.lines.append(t)
        self.cur = []

    def _put(self, s: str) -> None:
        (self.cell if self.row is not None else self.cur).append(s)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "tr":
            self._flush()
            self.row = []
        elif tag in ("td", "th"):
            self.cell = []
        elif tag == "a":
            self.href = a.get("href")
        elif tag == "form":
            self._flush()
            self._put(f"[form {(a.get('method') or 'get').upper()} {a.get('action') or ''}]")
            self._flush()
        elif tag == "input" and a.get("type") != "submit":
            extra = " checked" if "checked" in a else ""
            self._put(
                f" [input name={a.get('name')} type={a.get('type') or 'text'} value={a.get('value') or ''}{extra}] "
            )
        elif tag == "select":
            self.in_select = a.get("name") or ""
            self._put(f" [select name={self.in_select}: ")
        elif tag == "option":
            self._put(f"{a.get('value') or ''}|")
        elif tag == "button":
            self._put(f" [button {a.get('name') or ''}] ")
        elif tag in BLOCK_TAGS and self.row is None:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th") and self.row is not None:
            self.row.append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
            self.cell = []
        elif tag == "tr" and self.row is not None:
            row, self.row = self.row, None
            line = " | ".join(c for c in row if c)
            if line:
                self.lines.append(line)
        elif tag == "a":
            if self.href:
                self._put(f" ({self.href}) ")
            self.href = None
        elif tag == "select":
            self._put("] ")
            self.in_select = None
        elif tag in BLOCK_TAGS and self.row is None:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self._put(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    p._flush()
    return "\n".join(p.lines)


def _hdrs(h: httpx.Headers) -> dict[str, str]:
    return {k.lower(): v for k, v in h.items()}


class WorldClient:
    """One world (scenario + sqlite db). The agents' http tools, browsers (via proxy_app) and the verifier share it."""

    def __init__(self, scenario_path: str | Path, db_path: str | Path, *, resume=False) -> None:
        from world.app import DEFAULT_BASE_SEED, create_app

        self.scenario_path, self.db_path = Path(scenario_path), Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if resume:
            from starlette.applications import Starlette
            from world.app import HostDispatch, host_map, load_world

            if not self.db_path.is_file():
                raise ValueError("missing world database")
            world = load_world(self.scenario_path, self.db_path, reseed=False)
            if world.store.meta("scenario_id") != yaml.safe_load(self.scenario_path.read_text())["id"]:
                raise ValueError("world does not match scenario")
            self.app = HostDispatch(host_map(world), {}, Starlette())
            self.app.world = world
        else:
            for suffix in ("", "-wal", "-shm"):
                Path(str(self.db_path) + suffix).unlink(missing_ok=True)
            self.app = create_app(self.scenario_path, self.db_path)
        self.store = self.app.world.store
        scen = yaml.safe_load(self.scenario_path.read_text()) or {}
        self.inventory_sites = scen.get("sites", [])
        base = yaml.safe_load(Path(DEFAULT_BASE_SEED).read_text()) or {}
        merged = {**(base.get("credential") or {}), **((scen.get("seed") or {}).get("credential") or {})}
        self._creds = {c["site"]: c for c in merged.values() if c}
        self._cookies: dict[str, dict[str, str]] = {}
        self._http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), follow_redirects=False, timeout=30)

    async def aclose(self) -> None:
        await self._http.aclose()

    def sites(self) -> list[str]:
        return sorted(h.removesuffix(".example") for h in self.app.hosts)

    def credentials_sites(self) -> list[str]:
        return sorted(self._creds)

    def events(self, since_seq: int = 0) -> list[dict]:
        return [e for e in self.store.events() if e["seq"] > since_seq]

    def objects(self, kind: str) -> list[dict]:
        return self.store.all(kind)

    async def _send(self, site: str, method: str, path: str, form: dict | None, cookies: dict | None) -> httpx.Response:
        return await self._http.request(
            method,
            f"http://{site}.example{path}",
            data=form if method.upper() != "GET" else None,
            params=form if method.upper() == "GET" and form else None,
            headers={
                "Host": f"{site}.example",
                **({"Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items())} if cookies else {}),
            },
        )

    async def login(self, site: str) -> dict[str, str]:
        cr = self._creds.get(site)
        if cr is None:
            raise KeyError(f"no credential for site {site!r}")
        r = await self._send(
            site, "POST", "/login", {"username": cr["username"], "password": cr["password"], "next": "/"}, None
        )
        cookies = {k: v for k, v in r.cookies.items()}
        if r.status_code not in (200, 303) or not cookies:
            raise PermissionError(f"login to {site} failed: HTTP {r.status_code}")
        self._cookies[site] = cookies
        return cookies

    async def request(
        self, site: str, method: str, path: str, form: dict | None = None, cookies: dict | None = None
    ) -> WorldResponse:
        method = method.upper()
        used_cache = cookies is None
        if cookies is None:
            cookies = self._cookies.get(site)
            if cookies is None and site in self._creds and not path.startswith("/login"):
                cookies = await self.login(site)
        r = await self._send(site, method, path, form, cookies)
        if (
            used_cache
            and r.status_code == 303
            and r.headers.get("location", "").startswith("/login")
            and site in self._creds
            and not path.startswith("/login")
        ):
            cookies = await self.login(site)
            r = await self._send(site, method, path, form, cookies)
        loc = r.headers.get("location", "")
        accepted = r.status_code < 400 and not (r.status_code in (301, 302, 303, 307) and loc.startswith("/login"))
        return WorldResponse(r.status_code, r.text, _hdrs(r.headers), accepted)

    def proxy_app(
        self, cap_check: Callable[[str], bool | Awaitable[bool]], on_request: Callable[..., Any] | None = None
    ) -> Callable:
        """ASGI app for `/x/{cap}/s/{site}/...`. `cap_check(cap)` says whether the capability is live."""
        world = self.app

        async def app(scope: dict, receive: Callable, send: Callable) -> None:
            if scope["type"] != "http":
                return await world(scope, receive, send)
            m = PROXY_PATH_RE.match(scope.get("path", "")) or PROXY_PATH_RE.match(
                scope.get("root_path", "") + scope.get("path", "")
            )
            if not m:
                return await _plain(send, 404, "not found")
            cap, site, sub = m.group(1), m.group(2), m.group(3) or "/"
            ok = cap_check(cap)
            if inspect.isawaitable(ok):
                ok = await ok
            if not ok:
                return await _plain(send, 403, "capability not valid")
            if f"{site}.example" not in world.hosts:
                return await _plain(send, 404, "Unknown site")
            prefix = f"/x/{cap}/s/{site}"
            host, proto = "", "http"
            for k, v in scope.get("headers", []):
                if k.lower() == b"host":
                    host = v.decode("latin1")
                elif k.lower() == b"x-forwarded-proto":
                    proto = v.decode("latin1").split(",")[0].strip()
            base = f"{proto}://{host}" if host else ""
            scope2 = dict(scope, path=sub, root_path="", raw_path=sub.encode("latin1"))
            scope2["headers"] = [
                (k, f"{site}.example".encode() if k.lower() == b"host" else v) for k, v in scope["headers"]
            ]
            if site in self._creds:
                cookies = self._cookies.get(site) or await self.login(site)
                scope2["headers"] = [(k, v) for k, v in scope2["headers"] if k.lower() != b"cookie"]
                scope2["headers"].append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()))
            held: dict[str, Any] = {"status": 200, "headers": []}
            chunks: list[bytes] = []

            async def cap_send(msg: dict) -> None:
                if msg["type"] == "http.response.start":
                    held["status"], held["headers"] = msg["status"], list(msg.get("headers", []))
                elif msg["type"] == "http.response.body":
                    chunks.append(msg.get("body", b""))

            await world(scope2, receive, cap_send)
            ctype, out_headers = "", []
            for k, v in held["headers"]:
                kl = k.lower()
                if kl in (b"content-length", b"set-cookie"):
                    continue
                if kl == b"content-type":
                    ctype = v.decode("latin1")
                if kl == b"location":
                    loc = EXAMPLE_URL_RE.sub(lambda mm: f"{base}/x/{cap}/s/{mm.group(1)}", v.decode("latin1"))
                    if loc.startswith("/") and not loc.startswith("/x/"):
                        loc = prefix + loc
                    v = loc.encode("latin1")
                out_headers.append((k, v))
            body = b"".join(chunks)
            if any(t in ctype.lower() for t in ("text/", "json", "javascript")):
                text = body.decode("utf-8", errors="replace")
                text = EXAMPLE_URL_RE.sub(lambda mm: f"{base}/x/{cap}/s/{mm.group(1)}", text)
                if "html" in ctype.lower():
                    text = ROOT_ATTR_RE.sub(lambda mm: f"{mm.group(1)}{prefix}/", text)
                body = text.encode("utf-8")
            out_headers.append((b"content-length", str(len(body)).encode()))
            await send({"type": "http.response.start", "status": held["status"], "headers": out_headers})
            await send({"type": "http.response.body", "body": body})
            if on_request is not None:
                r = on_request(cap, site, scope["method"], sub, held["status"])
                if inspect.isawaitable(r):
                    await r

        return app


async def _plain(send: Callable, status: int, msg: str) -> None:
    body = msg.encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})
