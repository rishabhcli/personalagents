"""Agent loop that runs inside each smol microVM (stdlib only).

The only way out of the VM is HTTP to the host gateway. Run as
``python3 /opt/bureau/vm_agent.py`` (env: BUREAU_GATEWAY_URL, BUREAU_AGENT_TOKEN,
BUREAU_WORKSPACE) or via ``main()`` on the host with BUREAU_SANDBOX=host.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

OUT_LIMIT = 6000
PY_TIMEOUT = 20
RETRIES = 5
BACKOFF_S = 1.0
HTTP_TIMEOUT = 300
MAX_IDLE_S = 600
_sleep = time.sleep


class GatewayDown(Exception):
    pass


class Gateway:
    def __init__(self, url, token):
        self.url = url.rstrip("/")
        self.token = token
        self.stamp = {}

    def post(self, path, body):
        """Return (status, json). Retries connection errors/5xx with backoff."""
        if self.stamp and path != "/v1/agent/next":
            body = dict(body, **self.stamp, request_id=uuid.uuid4().hex)
        data = json.dumps(body).encode()
        delay = BACKOFF_S
        for attempt in range(RETRIES):
            req = urllib.request.Request(
                self.url + path,
                data=data,
                method="POST",
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
                    return r.status, json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                if e.code < 500:
                    try:
                        return e.code, json.loads(e.read() or b"{}")
                    except ValueError:
                        return e.code, {}
            except (urllib.error.URLError, OSError, ValueError):
                pass
            if attempt < RETRIES - 1:
                _sleep(delay)
                delay *= 2
        raise GatewayDown(path)


def _clip(s):
    s = s if isinstance(s, str) else json.dumps(s, default=str)
    return s if len(s) <= OUT_LIMIT else s[:OUT_LIMIT] + "\n...[truncated]"


def _err(msg):
    return json.dumps({"ok": False, "error": msg})


def _tool_python(args, ws):
    code = args.get("code")
    if not isinstance(code, str):
        return _err("python requires a string 'code'")
    env = {k: v for k, v in os.environ.items() if not k.startswith("BUREAU_")}
    try:
        p = subprocess.run(
            [sys.executable, "-c", code], cwd=ws, env=env, capture_output=True, text=True, timeout=PY_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        return _err(f"python timed out after {PY_TIMEOUT}s")
    out = p.stdout + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
    return _clip(out + f"\n[exit {p.returncode}]" if p.returncode else out)


def _tool_read_file(args, ws):
    path = args.get("path")
    if not isinstance(path, str):
        return _err("read_file requires a string 'path'")
    root = Path(ws).resolve()
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        return _err("path outside workspace")
    try:
        return _clip(target.read_text(errors="replace"))
    except OSError as e:
        return _err(f"cannot read: {e}")


def _tool_remote(gw, name, args, ws, state):
    status, resp = gw.post("/v1/tool", {"name": name, "args": args})
    if status != 200:
        return _err(f"gateway returned {status}")
    result = resp.get("result")
    if name == "http_get" and resp.get("ok") and isinstance(result, dict) and "raw" in result:
        state["pages"] += 1
        page = Path(ws) / "pages" / f"{state['pages']}.html"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(str(result["raw"]))
        result = {"text": str(result.get("text", ""))[:OUT_LIMIT], "saved": str(page)}
        return json.dumps(result)
    return _clip({"ok": resp.get("ok"), "result": result, "error": resp.get("error")})


def _run_tool_call(gw, tc, ws, state):
    """Returns (content, finish_result_or_None)."""
    try:
        fn = tc["function"]
        name = fn["name"]
        raw = fn.get("arguments") or "{}"
        args = json.loads(raw) if isinstance(raw, str) else raw
    except (KeyError, TypeError, ValueError) as e:
        return _err(f"malformed tool call: {e}"), None
    if not isinstance(args, dict):
        return _err("tool arguments must be a JSON object"), None
    if name == "finish":
        return json.dumps({"ok": True}), args
    if name in ("python", "read_file") and "allowed" in state and name not in state["allowed"]:
        return _err("tool unavailable"), None
    if name == "python":
        return _tool_python(args, ws), None
    if name == "read_file":
        return _tool_read_file(args, ws), None
    content = _tool_remote(gw, name, args, ws, state)
    if name in ("handoff", "escalate", "yield_for_children", "depend"):
        reply = json.loads(content)
        if reply.get("ok") and reply.get("result", {}).get("released"):
            state["released"] = True
    return content, None


def _run_assignment(gw, a, ws, state):
    msgs = [{"role": "system", "content": a.get("system", "")}, {"role": "user", "content": a.get("brief", "")}]
    idle_turns = 0
    for _ in range(int(a.get("max_turns", 30))):
        status, resp = gw.post("/v1/llm", {"messages": msgs})
        if status == 402:
            return {"note": "budget"}
        if status != 200 or "message" not in resp:
            return {"note": f"llm error {status}"}
        msgs.extend(resp.get("injected") or [])
        m = resp["message"]
        msgs.append(m)
        calls = m.get("tool_calls") or []
        if not calls:
            idle_turns += 1
            if idle_turns >= 2:
                return {"note": "no tool call"}
            msgs.append({"role": "user", "content": "No tool call received. Call a tool, or call finish."})
            continue
        idle_turns = 0
        done = None
        for tc in calls:
            content, fin = _run_tool_call(gw, tc, ws, state)
            msgs.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": content})
            if state.get("released"):
                return None
            if fin is not None:
                done = fin
        if done is not None:
            return done
    return {"note": "max_turns"}


def main(gateway_url, token, workspace="/workspace"):
    gw = Gateway(gateway_url, token)
    Path(workspace).mkdir(parents=True, exist_ok=True)
    state = {"pages": 0}
    idle = 0.0
    try:
        while True:
            _, resp = gw.post("/v1/agent/next", {})
            if resp.get("exit"):
                return 0
            if "wait" in resp:
                s = float(resp["wait"])
                idle += s
                if idle > MAX_IDLE_S:
                    return 0
                _sleep(s)
                continue
            a = resp.get("assignment")
            if not a:
                return 0
            idle = 0.0
            ws = workspace
            if "epoch" in a:
                gw.stamp = {"task_id": a["task_id"], "epoch": a["epoch"]}
                ws = Path(workspace) / f"{a['task_id']}-{a['epoch']}"
                ws.mkdir(parents=True, exist_ok=True)
                state = {"pages": 0, "allowed": {tool["function"]["name"] for tool in a["tools"]}}
            result = _run_assignment(gw, a, ws, state)
            if result is not None:
                gw.post("/v1/finish", {"result": result})
    except GatewayDown:
        return 1


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--gateway", default=os.environ.get("BUREAU_GATEWAY_URL", ""))
    ap.add_argument("--token", default=os.environ.get("BUREAU_AGENT_TOKEN", ""))
    ap.add_argument("--workspace", default=os.environ.get("BUREAU_WORKSPACE", "/workspace"))
    ns = ap.parse_args()
    sys.exit(main(ns.gateway, ns.token, ns.workspace))
