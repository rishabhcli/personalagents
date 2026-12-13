import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from personalagents.bureau import vm_agent


class FakeGateway:
    """Scripted gateway: queues of responses per path; records requests."""

    def __init__(self):
        self.q = {"/v1/agent/next": [], "/v1/llm": [], "/v1/tool": [], "/v1/finish": []}
        self.reqs = []
        self.auth = set()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.auth.add(self.headers.get("Authorization"))
                outer.reqs.append((self.path, body))
                q = outer.q[self.path]
                item = q.pop(0) if q else outer.default(self.path)
                status, payload = item if isinstance(item, tuple) else (200, item)
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def default(self, path):
        return {"exit": True} if path == "/v1/agent/next" else {"ok": True}

    def paths(self, p):
        return [b for path, b in self.reqs if path == p]


@pytest.fixture
def gw():
    g = FakeGateway()
    yield g
    g.srv.shutdown()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(vm_agent, "_sleep", lambda s: None)


def assignment(max_turns=10):
    return {
        "assignment": {
            "agent_id": "a1",
            "role": "lead",
            "system": "SYS",
            "brief": "BRIEF",
            "tools": [],
            "max_turns": max_turns,
        }
    }


def call(name, args, cid="c1"):
    a = args if isinstance(args, str) else json.dumps(args)
    return {
        "message": {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": cid, "type": "function", "function": {"name": name, "arguments": a}}],
        },
        "injected": [],
    }


def text(msg="hmm"):
    return {"message": {"role": "assistant", "content": msg}, "injected": []}


def run(gw, tmp_path):
    return vm_agent.main(gw.url, "tok", str(tmp_path))


def test_malformed_args_do_not_crash(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [
        call("python", "{not json"),
        call("nope", {}, "c2"),
        call("python", [1], "c3"),
        call("finish", {"summary": "x"}, "c4"),
    ]
    gw.q["/v1/tool"] = [{"ok": False, "result": None, "error": "unknown tool: nope"}]
    assert run(gw, tmp_path) == 0
    last = gw.paths("/v1/llm")[-1]["messages"]
    tools = [m for m in last if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tools] == ["c1", "c2", "c3"]
    assert all("error" in m["content"].lower() for m in tools)
    assert gw.paths("/v1/finish") == [{"result": {"summary": "x"}}]
    assert gw.auth == {"Bearer tok"}


def test_large_page_truncated_and_saved(gw, tmp_path):
    raw = "<html>" + "x" * 20000
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [call("http_get", {"url": "http://w/"}), text(), text()]
    gw.q["/v1/tool"] = [{"ok": True, "result": {"text": "t" * 20000, "raw": raw, "status": 200}, "error": None}]
    assert run(gw, tmp_path) == 0
    msgs = gw.paths("/v1/llm")[1]["messages"]
    content = json.loads(msgs[-1]["content"])
    assert len(content["text"]) == 6000
    assert (tmp_path / "pages" / "1.html").read_text() == raw
    assert content["saved"].endswith("pages/1.html")
    assert "raw" not in content


def test_python_tool_strips_bureau_env(gw, tmp_path, monkeypatch):
    monkeypatch.setenv("BUREAU_AGENT_TOKEN", "secret")
    monkeypatch.setenv("BUREAU_FOO", "1")
    code = "import os;print(sorted(k for k in os.environ if k.startswith('BUREAU_')));print(os.getcwd())"
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [call("python", {"code": code}), call("finish", {})]
    assert run(gw, tmp_path) == 0
    out = gw.paths("/v1/llm")[1]["messages"][-1]["content"]
    assert "[]" in out and "secret" not in out
    assert os.path.realpath(tmp_path) in out
    assert gw.paths("/v1/tool") == []


def test_python_timeout_and_truncation(gw, tmp_path, monkeypatch):
    monkeypatch.setattr(vm_agent, "PY_TIMEOUT", 1)
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [
        call("python", {"code": "import time;time.sleep(5)"}),
        call("python", {"code": "print('y'*20000)"}, "c2"),
        call("finish", {}),
    ]
    run(gw, tmp_path)
    msgs = gw.paths("/v1/llm")[2]["messages"]
    tools = [m["content"] for m in msgs if m["role"] == "tool"]
    assert "timed out" in tools[0]
    assert len(tools[1]) <= 6100


def test_read_file_inside_workspace_only(gw, tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [
        call("read_file", {"path": "a.txt"}),
        call("read_file", {"path": "../../etc/passwd"}, "c2"),
        call("finish", {}),
    ]
    run(gw, tmp_path)
    tools = [m["content"] for m in gw.paths("/v1/llm")[2]["messages"] if m["role"] == "tool"]
    assert "hello" in tools[0]
    assert "error" in tools[1].lower()


def test_gateway_tool_passthrough_and_injected_order(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    r = call("sql", {"q": "select 1"})
    gw.q["/v1/llm"] = [r, {**call("finish", {}, "c2"), "injected": [{"role": "user", "content": "INJ"}]}]
    gw.q["/v1/tool"] = [{"ok": True, "result": [[1]], "error": None}]
    run(gw, tmp_path)
    assert gw.paths("/v1/tool") == [{"name": "sql", "args": {"q": "select 1"}}]
    m = gw.paths("/v1/llm")
    assert m[0]["messages"][0] == {"role": "system", "content": "SYS"}
    assert m[0]["messages"][1] == {"role": "user", "content": "BRIEF"}
    assert json.loads(m[1]["messages"][-1]["content"]) == {"ok": True, "result": [[1]], "error": None}


def test_injected_before_assistant(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    first = {**call("sql", {"q": "x"}), "injected": [{"role": "user", "content": "INJ"}]}
    gw.q["/v1/llm"] = [first, call("finish", {})]
    run(gw, tmp_path)
    msgs = gw.paths("/v1/llm")[1]["messages"]
    roles = [m["role"] for m in msgs]
    assert roles == ["system", "user", "user", "assistant", "tool"]
    assert msgs[2]["content"] == "INJ"


def test_budget_402_finishes_and_exits_zero(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment()]
    gw.q["/v1/llm"] = [(402, {"error": "budget"})]
    assert run(gw, tmp_path) == 0
    assert gw.paths("/v1/finish") == [{"result": {"note": "budget"}}]
    assert len(gw.paths("/v1/agent/next")) == 2  # free agent asks again


def test_wait_then_exit(gw, tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr(vm_agent, "_sleep", slept.append)
    gw.q["/v1/agent/next"] = [{"wait": 3}, {"wait": 2}, {"exit": True}]
    assert run(gw, tmp_path) == 0
    assert slept == [3, 2]


def test_wait_bounded_idle(gw, tmp_path, monkeypatch):
    monkeypatch.setattr(vm_agent, "MAX_IDLE_S", 10)
    gw.default = lambda p: {"wait": 4}
    assert run(gw, tmp_path) == 0
    assert len(gw.paths("/v1/agent/next")) <= 4


def test_two_no_tool_turns_finish(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [text("a"), text("b")]
    assert run(gw, tmp_path) == 0
    assert gw.paths("/v1/finish") == [{"result": {"note": "no tool call"}}]


def test_single_no_tool_turn_recovers(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [text("a"), call("finish", {"ok": 1})]
    run(gw, tmp_path)
    assert gw.paths("/v1/finish") == [{"result": {"ok": 1}}]


def test_max_turns(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment(max_turns=2), {"exit": True}]
    gw.default = lambda p: (
        {"exit": True} if p == "/v1/agent/next" else (call("python", {"code": "1"}) if p == "/v1/llm" else {"ok": True})
    )
    run(gw, tmp_path)
    assert len(gw.paths("/v1/llm")) == 2
    assert gw.paths("/v1/finish") == [{"result": {"note": "max_turns"}}]


def test_takes_next_task_after_finish(gw, tmp_path):
    gw.q["/v1/agent/next"] = [assignment(), assignment(), {"exit": True}]
    gw.q["/v1/llm"] = [call("finish", {"n": 1}), call("finish", {"n": 2})]
    assert run(gw, tmp_path) == 0
    assert [b["result"]["n"] for b in gw.paths("/v1/finish")] == [1, 2]
    assert len(gw.paths("/v1/agent/next")) == 3


def test_connection_errors_bounded_retries_then_nonzero(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr(vm_agent, "_sleep", sleeps.append)
    monkeypatch.setattr(vm_agent, "RETRIES", 3)
    assert vm_agent.main("http://127.0.0.1:1", "tok", str(tmp_path)) == 1
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]
