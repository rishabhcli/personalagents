"""S3 spike: Notte concurrency, live viewer, tunnel round trip, merchant resolution, act/observe/scrape latency.

Prints only status and measurements, never a key. URLs that carry tokens are redacted before
they are printed or saved. Raw results go to runs/spikes/S3-notte.json (gitignored).

uv run scripts/spike_notte.py concurrency   # 3, 6, 10, 20 concurrent sessions; stops every one
uv run scripts/spike_notte.py concurrency --goto --sizes 20   # and make each one load a page at once
uv run scripts/spike_notte.py tunnel        # local server + cloudflared + one session (viewer, goto, scrape,
                                            # observe, fill, act, form POST); stops everything
uv run scripts/spike_notte.py merchant      # Data API: transaction descriptor -> merchant (brand)
uv run scripts/spike_notte.py merchant --country us   # same, with country_gl=us
uv run scripts/spike_notte.py cleanup       # stop any session this spike started that is still active
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
from notte_sdk import NotteClient

from personalagents.config import settings as S

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "spikes" / "S3-notte.json"
LEDGER = ROOT / "runs" / "spikes" / ".s3-started-sessions.json"  # every session id we start, for cleanup
API = "https://api.notte.cc"
PORT = 8798
SESSION_OPTS: dict[str, Any] = {
    "proxies": False,
    "solve_captchas": False,
    "idle_timeout_minutes": 2,
    "max_duration_minutes": 5,
}


# ----------------------------------------------------------------------------- helpers


def key() -> str:
    if not S.notte_api_key:
        raise SystemExit("NOTTE_API_KEY not set in .env")
    return S.notte_api_key


def redact(url: str | None) -> str | None:
    """Keep scheme, host and path; hide query values and anything that looks like a token."""
    if url is None:
        return None
    p = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qsl(p.query, keep_blank_values=True)
    q_red = "&".join(f"{k}=<redacted>" for k, _ in q)
    out = urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, q_red, ""))
    out = out.replace(key(), "<API_KEY>")
    return re.sub(r"(sk|notte)[-_][A-Za-z0-9_-]{16,}", "<token>", out)


def save(part: str, data: Any) -> None:
    import fcntl

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT.with_suffix(".lock"), "w") as lock:  # parts may run in parallel
        fcntl.flock(lock, fcntl.LOCK_EX)
        allres = json.loads(OUT.read_text()) if OUT.exists() else {}
        allres[part] = data
        text = json.dumps(allres, indent=2, default=str)
        if key() in text:  # belt and braces: never write the key
            raise RuntimeError("refusing to write results: API key found in output")
        OUT.write_text(text)


def ledger_add(ids: list[str]) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    have = json.loads(LEDGER.read_text()) if LEDGER.exists() else []
    LEDGER.write_text(json.dumps(sorted(set(have) | set(ids))))


def active_ids(client: NotteClient) -> list[str]:
    return [s.session_id for s in client.sessions.list(only_active=True, page_size=100)]


def err_detail(e: Exception) -> dict[str, Any]:
    d: dict[str, Any] = {"type": type(e).__name__}
    if hasattr(e, "status_code"):
        d["status_code"] = e.status_code
    if hasattr(e, "error"):
        d["error"] = e.error
    d["message"] = str(e)[:400]
    return d


def timed(fn: Any, *a: Any, **kw: Any) -> tuple[Any, float]:
    t0 = time.monotonic()
    r = fn(*a, **kw)
    return r, round(time.monotonic() - t0, 2)


# ----------------------------------------------------------------------------- 1. concurrency


def stop_all(client: NotteClient, ids: list[str]) -> dict[str, Any]:
    def stop(sid: str) -> tuple[str, str | None]:
        try:
            client.sessions.stop(sid)
            return sid, None
        except Exception as e:  # noqa: BLE001 - report and keep stopping the rest
            return sid, f"{type(e).__name__}: {str(e)[:200]}"

    with ThreadPoolExecutor(max_workers=max(1, len(ids))) as ex:
        res = list(ex.map(stop, ids))
    still: list[str] = []
    for _ in range(10):  # verify a second way: the active list no longer shows them
        still = [s for s in active_ids(client) if s in ids]
        if not still:
            break
        time.sleep(2)
    return {"stop_errors": {s: e for s, e in res if e}, "still_active_after_stop": still}


def goto_all(client: NotteClient, ids: list[str]) -> dict[str, Any]:
    """Second check that "active" means a real browser: every session loads a page at the same time."""
    from notte_sdk.actions import Goto

    def go(sid: str) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            r = client.sessions.page.execute(sid, Goto(url="https://example.com"))
            return {"ok": bool(r.success), "s": round(time.monotonic() - t0, 2), "msg": (r.message or "")[:120]}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "s": round(time.monotonic() - t0, 2), "err": err_detail(e)}

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, len(ids))) as ex:
        res = list(ex.map(go, ids))
    return {
        "goto_ok": sum(r["ok"] for r in res),
        "goto_failed": sum(not r["ok"] for r in res),
        "goto_wall_s": round(time.monotonic() - t0, 2),
        "goto_latency_s": sorted(r["s"] for r in res),
        "goto_errors": [r.get("err") or r.get("msg") for r in res if not r["ok"]][:5],
    }


def concurrency(sizes: list[int], goto: bool = False) -> None:
    # max_retries=0: the SDK retries 503/529 even on POST by default, which would hide the cap error.
    client = NotteClient(api_key=key(), max_retries=0)
    batches = []
    for n in sizes:
        before = active_ids(client)
        started: list[str] = []
        lock = threading.Lock()

        def start(i: int, started: list[str] = started, lock: threading.Lock = lock) -> dict[str, Any]:
            t0 = time.monotonic()
            try:
                r = client.sessions.start(**SESSION_OPTS)
                with lock:
                    started.append(r.session_id)
                    ledger_add([r.session_id])
                return {
                    "i": i,
                    "ok": True,
                    "id": r.session_id,
                    "status": r.status,
                    "s": round(time.monotonic() - t0, 2),
                }
            except Exception as e:  # noqa: BLE001
                return {"i": i, "ok": False, "s": round(time.monotonic() - t0, 2), "err": err_detail(e)}

        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=n) as ex:
            results = list(ex.map(start, range(n)))
        wall = round(time.monotonic() - t0, 2)
        try:
            gotos = goto_all(client, started) if goto else {}
            now = active_ids(client)
            ours_active = [s for s in started if s in now]
            statuses = {}
            for sid in started:
                try:
                    statuses[sid] = client.sessions.status(sid).status
                except Exception as e:  # noqa: BLE001
                    statuses[sid] = f"ERR {type(e).__name__}"
        finally:
            stopped = stop_all(client, started)
        b = {
            "requested": n,
            "start_ok": sum(r["ok"] for r in results),
            "start_failed": sum(not r["ok"] for r in results),
            "wall_s": wall,
            "start_latency_s": sorted(r["s"] for r in results if r["ok"]),
            "errors": [r["err"] for r in results if not r["ok"]],
            "others_active_before": len([s for s in before if s not in started]),
            "ours_in_active_list": len(ours_active),
            "ours_status_counts": {v: list(statuses.values()).count(v) for v in set(statuses.values())},
            **gotos,
            **stopped,
        }
        batches.append(b)
        print(json.dumps({k: v for k, v in b.items() if k != "errors"}, default=str))
        for err in b["errors"][:3]:
            print("  error:", json.dumps(err, default=str)[:500])
        if b["start_failed"]:
            break
        time.sleep(3)
    leftover = [s for s in active_ids(client) if s in json.loads(LEDGER.read_text())]
    save("concurrency_goto" if goto else "concurrency", {"batches": batches, "ledger_ids_still_active": leftover})
    print("ledger sessions still active:", leftover)


# ----------------------------------------------------------------------------- 3. tunnel + 2 + 5

HITS: list[dict[str, Any]] = []
POSTS: list[dict[str, Any]] = []


def make_handler(token: str) -> type[BaseHTTPRequestHandler]:
    page = f"""<!doctype html><html><head><title>S3 spike</title></head><body>
<h1>Bureau spike page</h1>
<p id="token">Round-trip token: {token}</p>
<form method="POST" action="/submit">
  <label for="note">Note</label> <input id="note" name="note" type="text" value="">
  <input type="hidden" name="token" value="{token}">
  <button type="submit" id="submit">Submit</button>
</form></body></html>"""

    class H(BaseHTTPRequestHandler):
        def _hit(self, body: str = "") -> None:
            HITS.append(
                {
                    "t": time.time(),
                    "method": self.command,
                    "path": self.path,
                    "cf_ip": self.headers.get("CF-Connecting-IP"),
                    "ua": (self.headers.get("User-Agent") or "")[:120],
                }
            )

        def do_GET(self) -> None:  # noqa: N802
            self._hit()
            body = page.encode() if self.path in ("/", "/index.html") else b"not found"
            self.send_response(200 if self.path in ("/", "/index.html") else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n).decode()
            self._hit(raw)
            form = {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
            POSTS.append(
                {"t": time.time(), "path": self.path, "form": form, "cf_ip": self.headers.get("CF-Connecting-IP")}
            )
            body = f"<html><body><h1>POST_OK</h1><p>token={form.get('token')} note={form.get('note')}</p></body></html>"
            b = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a: Any) -> None:
            pass

    return H


def start_tunnel() -> tuple[subprocess.Popen[str], str, float]:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    found: list[str] = []

    def drain() -> None:
        assert proc.stdout
        for line in proc.stdout:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not found:
                found.append(m.group(0))

    threading.Thread(target=drain, daemon=True).start()
    while not found and time.monotonic() - t0 < 45:
        if proc.poll() is not None:
            raise RuntimeError(f"cloudflared exited with {proc.returncode}")
        time.sleep(0.2)
    if not found:
        proc.kill()
        raise RuntimeError("no trycloudflare URL within 45 s")
    return proc, found[0], round(time.monotonic() - t0, 2)


def ws_first_frame(url: str) -> dict[str, Any] | str:
    """Second check on the live viewer: its recording websocket actually streams frames."""
    from websockets.sync.client import connect

    t0 = time.monotonic()
    try:
        with connect(url, open_timeout=10, max_size=None) as ws:
            msg = ws.recv(timeout=10)
            return {"type": type(msg).__name__, "bytes": len(msg), "s": round(time.monotonic() - t0, 2)}
    except Exception as e:  # noqa: BLE001 - never echo str(e): it can contain the tokenised URL
        code = getattr(getattr(e, "response", None), "status_code", None)
        return f"{type(e).__name__} {code or ''}".strip()


def local_checks(url: str, token: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    t0 = time.monotonic()
    r = subprocess.run(  # DoH bypasses the Mac resolver, which may have cached an early NXDOMAIN
        ["curl", "-s", "-m", "10", "--doh-url", "https://cloudflare-dns.com/dns-query", url],
        capture_output=True,
        text=True,
    )
    out["curl_doh_has_token"] = token in r.stdout
    out["curl_doh_s"] = round(time.monotonic() - t0, 2)
    t0 = time.monotonic()
    try:
        out["system_resolver_has_token"] = token in httpx.get(url, timeout=10).text
    except httpx.HTTPError as e:
        out["system_resolver_has_token"] = f"{type(e).__name__}: {str(e)[:80]}"
    out["system_resolver_s"] = round(time.monotonic() - t0, 2)
    return out


def tunnel() -> None:
    token = f"S3TOKEN-{secrets.token_hex(6)}"
    note = f"note-{secrets.token_hex(3)}"
    res: dict[str, Any] = {"port": PORT, "token": token, "note": note, "lat_s": {}}
    server = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(token))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = None
    sid = None
    client = NotteClient(api_key=key())
    try:
        proc, url, t_url = start_tunnel()
        t_printed = time.monotonic()
        res["tunnel_url"] = url
        res["lat_s"]["cloudflared_spawn_to_url"] = t_url
        print("tunnel:", url, t_url, "s")

        t0 = time.monotonic()
        with client.Session(**SESSION_OPTS) as s:
            res["lat_s"]["session_start"] = round(time.monotonic() - t0, 2)
            sid = s.session_id
            ledger_add([sid])
            res["session_in_active_list"] = sid in active_ids(client)

            # 2. live viewer URLs (redacted: they carry a session JWT)
            st, res["lat_s"]["status"] = timed(s.status)
            dbg, res["lat_s"]["debug_info"] = timed(s.debug_info)
            viewer: dict[str, Any] = {
                "status.viewer_url": redact(st.viewer_url),
                "debug_info.debug_url": redact(dbg.debug_url),
                "debug_info.ws.recording": redact(getattr(dbg.ws, "recording", None)),
                "viewer_eq_debug_url": st.viewer_url == dbg.debug_url,
                "viewer_url_contains_api_key": bool(st.viewer_url and key() in st.viewer_url),
                "cdp_url_present": bool(st.cdp_url),
            }

            # 3. round trip: goto + scrape, retried until the fresh tunnel serves our page
            attempts = 0
            while True:
                attempts += 1
                g, lat_goto = timed(s.execute, type="goto", url=url, raise_on_failure=False)
                md, lat_scrape = timed(s.scrape)
                if token in str(md) or time.monotonic() - t_printed > 90:
                    break
                time.sleep(1)
            res["lat_s"]["tunnel_url_printed_to_notte_sees_token"] = round(time.monotonic() - t_printed, 2)
            res["goto_attempts"] = attempts
            res["lat_s"]["goto"] = lat_goto
            res["lat_s"]["scrape"] = lat_scrape
            res["goto_success"] = getattr(g, "success", None)
            res["scrape_has_token"] = token in str(md)
            res["scrape_excerpt"] = str(md)[:200]
            res["server_gets"] = [h for h in HITS if h["method"] == "GET"][:4]
            viewer["recording_ws_first_frame"] = ws_first_frame(dbg.ws.recording)
            res["viewer"] = viewer
            print("viewer:", json.dumps(viewer))
            print("scrape has token:", res["scrape_has_token"], "attempts:", attempts)

            # 5. observe, then fill (deterministic) and act (LLM) to submit the form
            obs, res["lat_s"]["observe"] = timed(s.observe)
            try:
                acts = obs.space.interaction_actions
                res["observe_actions"] = [f"{a.id}:{type(a).__name__}" for a in acts][:10]
            except Exception as e:  # noqa: BLE001
                res["observe_actions"] = f"could not list actions: {e}"
            f, res["lat_s"]["execute_fill"] = timed(
                s.execute, type="fill", selector="#note", value=note, raise_on_failure=False
            )
            res["fill_success"] = getattr(f, "success", None)
            n_posts = len(POSTS)
            t_act = time.time()
            a, res["lat_s"]["act_click_submit"] = timed(s.act, "click the Submit button", raise_on_failure=False)
            res["act"] = {
                "status": getattr(a, "status", None),
                "action": str(getattr(a, "action", None))[:120],
                "confidence": getattr(a, "confidence", None),
                "timings": str(getattr(a, "timings", None)),
            }
            for _ in range(20):
                if len(POSTS) > n_posts:
                    break
                time.sleep(0.5)
            new = POSTS[n_posts:]
            res["server_posts"] = new
            res["post_received"] = bool(new) and new[0]["form"].get("token") == token
            res["post_note_matches"] = bool(new) and new[0]["form"].get("note") == note
            if new:
                res["lat_s"]["act_start_to_server_post"] = round(new[0]["t"] - t_act, 2)
            time.sleep(1)
            md2, res["lat_s"]["scrape_after_post"] = timed(s.scrape)
            res["scrape_after_post_excerpt"] = str(md2)[:160]
            res["scrape_after_post_has_POST_OK"] = "POST_OK" in str(md2).replace("\\_", "_")  # markdown escapes _
            print(
                "post received:", res["post_received"], "note:", res["post_note_matches"], "act:", res["act"]["status"]
            )
        res["lat_s"]["session_total_incl_stop"] = round(time.monotonic() - t0, 2)
        res["local_checks_after"] = local_checks(url, token)
        print("local:", res["local_checks_after"])
    finally:
        if sid:
            time.sleep(2)
            res["session_active_after_exit"] = sid in active_ids(client)
            try:
                res["session_status_after_exit"] = client.sessions.status(sid).status
            except Exception as e:  # noqa: BLE001
                res["session_status_after_exit"] = f"ERR {type(e).__name__}"
        if proc:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            res["cloudflared_exit_code"] = proc.returncode
            left = subprocess.run(["pgrep", "-f", f"--url http://127.0.0.1:{PORT}"], capture_output=True, text=True)
            res["our_cloudflared_still_running"] = bool(left.stdout.strip())
        server.shutdown()
        server.server_close()
        with socket.socket() as sock:
            res["port_closed_after"] = sock.connect_ex(("127.0.0.1", PORT)) != 0
        save("tunnel", res)
        print(json.dumps(res["lat_s"]))
        print(
            "cleanup:",
            {
                k: res.get(k)
                for k in (
                    "session_active_after_exit",
                    "session_status_after_exit",
                    "cloudflared_exit_code",
                    "our_cloudflared_still_running",
                    "port_closed_after",
                )
            },
        )


# ----------------------------------------------------------------------------- 4. merchant resolution

DESCRIPTORS = [
    "SQ *BLUE BOTTLE COFFEE",
    "AMZN MKTP US*2K4LX9",
    "NETFLIX.COM",
    "CVE*BACKUPDRV",
    "WORDSTEP SUPER",
    "SPOTIFY USA",
]


def merchant(country: str | None = None) -> None:
    h = {"Authorization": f"Bearer {key()}", "Content-Type": "application/json"}
    out: dict[str, Any] = {"calls": []}
    with httpx.Client(base_url=API, headers=h, timeout=90) as c:
        r = c.get("/data")
        out["data_apis"] = r.json() if r.status_code == 200 else {"status": r.status_code, "body": r.text[:300]}
        for hc in (False, True):
            for d in DESCRIPTORS:
                body: dict[str, Any] = {"type": "by_transaction", "transaction_info": d, "high_confidence_only": hc}
                if country:
                    body["country_gl"] = country  # the docs' example passes it; NOT_FOUND advice: add city/mcc/phone
                t0 = time.monotonic()
                r = c.post("/data/brand/retrieve", json=body)
                lat = round(time.monotonic() - t0, 2)
                rl = {k: v for k, v in r.headers.items() if "ratelimit" in k.lower() or k.lower() == "retry-after"}
                row: dict[str, Any] = {
                    "descriptor": d,
                    "high_confidence_only": hc,
                    "http": r.status_code,
                    "s": lat,
                    "rate_headers": rl,
                }
                try:
                    j = r.json()
                except ValueError:
                    j = {"text": r.text[:300]}
                b = j.get("brand") if isinstance(j, dict) else None
                if r.status_code == 200 and b:
                    row |= {"name": b.get("title"), "domain": b.get("domain"), "top_keys": sorted(j.keys())}
                else:
                    row |= {"name": "NOT_FOUND", "body": json.dumps(j)[:300]}
                if isinstance(j, dict):
                    row["cache"] = j.get("cache_metadata")
                    row["credits"] = j.get("key_metadata")
                    row["request_id"] = j.get("request_id")
                    row["partial"] = j.get("partial")
                    conf = {k: v for k, v in (b or {}).items() if "conf" in k.lower()} | {
                        k: v for k, v in j.items() if "conf" in k.lower()
                    }
                    row["confidence_fields"] = conf or None
                out["calls"].append(row)
                print(
                    json.dumps(
                        {
                            k: row.get(k)
                            for k in (
                                "descriptor",
                                "high_confidence_only",
                                "http",
                                "s",
                                "name",
                                "domain",
                                "cache",
                                "credits",
                            )
                        },
                        default=str,
                    )
                )
        # Second way: the Data API's own request history should list the calls we just made.
        r = c.get("/data/analytics/requests", params={"limit": 25})
        out["analytics_history_status"] = r.status_code
        ids = {row.get("request_id") for row in out["calls"] if row.get("request_id")}
        txt = r.text
        out["analytics_history_matches_our_request_ids"] = sum(1 for i in ids if i and i in txt)
        out["our_request_ids"] = len(ids)
        out["analytics_history_excerpt"] = txt[:600]
    save(f"merchant_{country}" if country else "merchant", out)
    print("analytics history matches:", out["analytics_history_matches_our_request_ids"], "/", len(ids))


# ----------------------------------------------------------------------------- cleanup


def cleanup() -> None:
    client = NotteClient(api_key=key())
    ours = json.loads(LEDGER.read_text()) if LEDGER.exists() else []
    live = [s for s in active_ids(client) if s in ours]
    print(f"{len(ours)} session(s) in ledger, {len(live)} still active")
    if live:
        print(stop_all(client, live))
    print("active now (ours):", [s for s in active_ids(client) if s in ours])


def main() -> None:
    global PORT
    p = argparse.ArgumentParser()
    p.add_argument("part", choices=["concurrency", "tunnel", "merchant", "cleanup"])
    p.add_argument("--sizes", default="3,6,10,20")
    p.add_argument("--port", type=int, default=PORT, help="tunnel: local port (8798 by default)")
    p.add_argument("--country", default=None, help="merchant: pass country_gl, e.g. us")
    p.add_argument("--goto", action="store_true", help="each started session also loads example.com concurrently")
    a = p.parse_args()
    PORT = a.port
    if a.part == "concurrency":
        concurrency([int(x) for x in a.sizes.split(",")], goto=a.goto)
    elif a.part == "tunnel":
        tunnel()
    elif a.part == "merchant":
        merchant(a.country)
    else:
        cleanup()


if __name__ == "__main__":
    main()
