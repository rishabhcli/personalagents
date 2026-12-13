"""Gateway-side tools: per-role schemas (OpenAI function format) and `dispatch`.

Local tools (`python`, `read_file`, `finish`) run inside the VM (vm_agent.py) but are listed here so the model
can call them. Everything else arrives at `/v1/tool` and is executed here, on the host, with the agent's identity
taken from its bearer token. Failures are returned as `{"ok": False, "error": ...}`, never raised.
"""

from __future__ import annotations

import asyncio
import json
import re
from functools import partial
from typing import Any

import httpx

from personalagents.bureau.broker import is_leaf, on_loop

OUT_LIMIT = 6000
LOCAL_TOOLS = ("python", "read_file", "finish")
MERCHANT_URL = "https://api.notte.cc/data/brand/retrieve"
MERCHANT_TIMEOUT_S = 10.0

ROLE_TOOLS: dict[str, tuple[str, ...]] = {
    "lead": ("read_board", "sql", "announce", "delegate", "depend", "reallocate", "request_approval", "note", "finish"),
    "helper": (
        "read_board sql claim_task delegate depend publish reserve propose_commit note http_get inbox_search "
        "calendar merchant_resolve python read_file finish"
    ).split(),
    "executor": (
        "read_board sql http_get http_post browser_open browser_act browser_observe browser_scrape browser_close "
        "python read_file report_executed finish"
    ).split(),
    "verifier": (
        "read_board sql http_get inbox_search browser_open browser_scrape browser_observe browser_close "
        "python read_file verify finish"
    ).split(),
}
ROLE_TOOLS = {k: tuple(v) for k, v in ROLE_TOOLS.items()}

_S = {"type": "string"}
_I = {"type": "integer"}
_O = {"type": "object"}


def _fn(name: str, desc: str, props: dict | None = None, required: list[str] | None = None) -> dict:
    params = {"type": "object", "properties": props or {}, "required": required or []}
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": params}}


_SUBTASK = {
    "type": "object",
    "properties": {
        "title": _S,
        "goal": _S,
        "kind": {"type": "string", "enum": ["area", "item", "check"]},
        "work_key": _S,
        "call_budget": _I,
        "contract": {"type": "object", "description": "predicates the verifier checks, see org rules"},
    },
    "required": ["title", "goal", "kind"],
}

SCHEMAS: dict[str, dict] = {
    t["function"]["name"]: t
    for t in [
        _fn("read_board", "Read announcements, recent notes and digests."),
        _fn("sql", "Read-only SQL (SELECT/WITH, 200 rows max) over the shared state.", {"query": _S}, ["query"]),
        _fn("announce", "Broadcast a short message to every agent.", {"body": _S}, ["body"]),
        _fn(
            "delegate",
            "Create subtasks under a parent task (default: your own task). Up to 60 per call.",
            {"parent_id": _S, "subtasks": {"type": "array", "items": _SUBTASK}},
            ["subtasks"],
        ),
        _fn(
            "depend",
            "Block a task until another task is verified.",
            {"task_id": _S, "blocked_by": _S, "reason": _S},
            ["task_id", "blocked_by"],
        ),
        _fn("reallocate", "Move an agent onto a task.", {"agent_id": _S, "task_id": _S}, ["agent_id", "task_id"]),
        _fn("request_approval", "Ask the principal to approve every awaiting commit in one batch. Call once."),
        _fn("note", "Leave a short note for the team.", {"body": _S, "task_id": _S}, ["body"]),
        _fn("claim_task", "Claim the next open task (or a specific one).", {"task_id": _S}),
        _fn(
            "publish",
            "Publish normalized rows with evidence. kind: transactions|subscriptions|bills|merchants|facts.",
            {"kind": _S, "rows": {"type": "array", "items": _O}, "evidence": _S},
            ["kind", "rows", "evidence"],
        ),
        _fn(
            "reserve",
            "Reserve money against the spend cap before proposing a payment.",
            {"task_id": _S, "payee": _S, "cents": _I},
            ["payee", "cents"],
        ),
        _fn(
            "propose_commit",
            "Propose ONE real-world action (the executor will post exactly this after the principal approves). "
            "Fields: action pay|cancel|dispute; site (a world site id, no '.example'); "
            "payload (see below); reservation_id (pay only; omit to use your matching reservation). "
            "payload.label: short human label, e.g. '<payee> <period> statement'. "
            "PAY: payload={label, amount_cents: 1234, form: {<the page's real fields>, e.g. 'amount': '12.34', "
            "'method': '<method id>'}}; path is the pay form's own URL (e.g. '/pay/<bill id>'); "
            "the add-on checkboxes stay OFF "
            "(leave them out of the form); amount_cents must equal an open reservation of yours and the form's "
            "amount. CANCEL: payload={label, monthly_cents: 999, steps: [{path:'/cancel/reason', form:{reason:"
            "\"<reason option>\"}}, {path:'/cancel/confirm', form:{}}]}; all steps are POSTs in order, never "
            "/offer/accept, /pause or /skip. DISPUTE: payload={label, txn_id:'<txn id>', "
            "form:{reason:'not_recognized', "
            "details:'...'}}, path '/dispute/<txn id>'; needs a published transaction and a merchant row with "
            "known_vendor=0. Errors list exactly what is missing.",
            {
                "task_id": _S,
                "action": {"type": "string", "enum": ["pay", "cancel", "dispute"]},
                "site": _S,
                "method": {"type": "string", "description": "always POST (default)"},
                "path": {"type": "string", "description": "the form URL; for multi-step the final step (derived)"},
                "payload": {
                    "type": "object",
                    "properties": {
                        "label": _S,
                        "amount_cents": _I,
                        "monthly_cents": _I,
                        "txn_id": _S,
                        "form": _O,
                        "steps": {
                            "type": "array",
                            "items": {"type": "object", "properties": {"path": _S, "form": _O}, "required": ["path"]},
                        },
                    },
                },
                "reservation_id": _S,
            },
            ["action", "site", "payload"],
        ),
        _fn("http_get", "GET a page on a world site (logged in).", {"site": _S, "path": _S}, ["site", "path"]),
        _fn(
            "http_post",
            "POST the approved form (executor only; only the approved commit's site and path).",
            {"site": _S, "path": _S, "form": _O},
            ["site", "path"],
        ),
        _fn("inbox_search", "Search the user's email.", {"query": _S}, ["query"]),
        _fn("calendar", "Search calendar events.", {"query": _S, "date": _S}),
        _fn("merchant_resolve", "Resolve a card descriptor to a merchant.", {"descriptor": _S}, ["descriptor"]),
        _fn("python", "Run Python in your VM workspace (saved pages are in pages/).", {"code": _S}, ["code"]),
        _fn("read_file", "Read a file from your workspace.", {"path": _S}, ["path"]),
        _fn("browser_open", "Open a browser on a site page.", {"site": _S, "path": _S}, ["site"]),
        _fn("browser_act", "Do one thing in the browser, in plain words.", {"instruction": _S}, ["instruction"]),
        _fn("browser_observe", "List what can be done on the current page."),
        _fn("browser_scrape", "Read the current page as text."),
        _fn("browser_close", "Close your browser."),
        _fn(
            "report_executed",
            "Report the outcome of your approved commit, with the confirmation exactly as shown on the page.",
            {"ok": {"type": "boolean"}, "confirmation": _S, "path": _S, "details": _S},
            ["ok"],
        ),
        _fn(
            "verify",
            "Verify a commit against its contract; the broker re-fetches the evidence itself.",
            {"commit_id": _S, "evidence": _O},
            ["commit_id"],
        ),
        _fn("finish", "Finish this assignment with a factual result.", {"result": _S}),
    ]
}


BENCH_LEAD_TOOLS = ("chat_kai", "report_to_kai")
SCHEMAS["chat_kai"] = _fn("chat_kai", "Message Kai (the user) on BayChat and read his reply.", {"text": _S}, ["text"])
SCHEMAS["report_to_kai"] = _fn("report_to_kai", "Send Kai your final report on BayChat.", {"text": _S}, ["text"])


for spec in [
    _fn(
        "inspect_source",
        "Obtain a checked source summary and evidence ref. entity is the bill id for bill/bank/inbox checks.",
        {
            "source": {"type": "string", "enum": ["subscription", "bill", "bank", "inbox", "charge"]},
            "site": _S,
            "entity": _S,
        },
        ["source", "site"],
    ),
    _fn(
        "prepare_payment",
        "Check the bill, bank, inbox and live payment form. Returns exact preview and evidence ref.",
        {"site": _S, "entity": _S},
        ["site", "entity"],
    ),
    _fn("propose_payment", "Atomically reserve and propose a prepared payment.", {"ref": _S}, ["ref"]),
    _fn("yield_for_children", "Save progress and wait for verified check results.", {"checkpoint": _S}, ["checkpoint"]),
    _fn("offer_help", "Volunteer after finishing this task.", {"reason": _S}),
    _fn(
        "request_help", "Invite an idle worker to this open task.", {"task_id": _S, "reason": _S}, ["task_id", "reason"]
    ),
    _fn("handoff", "Return this investigation to the queue with a checkpoint.", {"checkpoint": _S}, ["checkpoint"]),
    _fn("escalate", "Report a blocker and return control.", {"reason": _S, "checkpoint": _S}, ["reason"]),
]:
    SCHEMAS[spec["function"]["name"]] = spec
SCHEMAS["finish"]["function"]["parameters"]["properties"].update(
    {"evidence_refs": {"type": "array", "items": _S}, "outcome": _S}
)
ROLE_TOOLS["helper"] += ("inspect_source", "prepare_payment", "propose_payment")
ROLE_TOOLS["captain"] = (
    "read_board",
    "note",
    "delegate",
    "request_help",
    "http_get",
    "inbox_search",
    "inspect_source",
    "escalate",
    "finish",
)
ROLE_TOOLS["worker"] = tuple(
    n for n in ROLE_TOOLS["helper"] if n not in ("claim_task", "sql", "python", "read_file")
) + ("offer_help", "handoff", "escalate", "yield_for_children")
ROLE_TOOLS["specialist"] = ("inspect_source", "escalate", "finish")


def allowed(role: str, bench: bool = False) -> tuple[str, ...]:
    extra = BENCH_LEAD_TOOLS if bench and role == "lead" else ()
    return ROLE_TOOLS.get(role, ()) + extra


def schemas(role: str, bench: bool = False) -> list[dict]:
    return [SCHEMAS[n] for n in allowed(role, bench) if n in SCHEMAS]


def run_schemas(state: Any, agent: Any) -> list[dict]:
    """Apply the same narrow tool set to model calls and untrusted VM requests."""
    role = agent["role"]
    if getattr(state, "bill_flow", None) and role in ("lead", "helper"):
        return [state.bill_flow.schema(role), SCHEMAS["finish"]]
    available = schemas(agent["tier"] or role, getattr(state, "bench_scenario", None) is not None)
    if is_leaf(agent):
        available = [t for t in available if t["function"]["name"] not in {"delegate", "reallocate", "request_help"}]
    if state.broker.swarm:
        if role == "helper" and agent["task_id"] and state.broker.swarm.task(agent["task_id"])["kind"] == "check":
            return schemas("specialist")
        hidden = {"claim_task", "reallocate", "request_approval"}
        if not state.broker.swarm.adaptive:
            hidden.update(("offer_help", "request_help", "handoff"))
        if agent["tier"] == "worker" and not state.broker.swarm.glm:
            hidden.add("delegate")
        available = [t for t in available if t["function"]["name"] not in hidden]
    mode = getattr(state.settings, "executor_mode", "http")
    if mode in ("browser", "browser-payments") and role in ("executor", "verifier"):
        row = state.broker.conn.execute("SELECT action FROM commits WHERE id=?", (agent["commit_id"],)).fetchone()
        if row and row[0] == "pay":
            step = (
                _fn("browser_submit", "Submit only the approved payment once in Notte.")
                if role == "executor"
                else SCHEMAS["verify"]
            )
            return [step, SCHEMAS["finish"]]
        if mode == "browser-payments":
            return [t for t in available if not t["function"]["name"].startswith("browser_")]
        return [t for t in available if t["function"]["name"] != "http_post"]
    return available


def clip(value: Any, limit: int = OUT_LIMIT) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "\n...[truncated]"
    return value


def args_summary(name: str, args: dict) -> str:
    """Tool name plus argument keys with short values: never headers, cookies, tokens or form secrets."""
    parts = []
    for k, v in args.items():
        if k in ("form", "payload", "evidence", "rows", "subtasks"):
            parts.append(f"{k}=<{type(v).__name__}>")
        else:
            parts.append(f"{k}={str(v)[:80]}")
    return f"{name}({', '.join(parts)})"[:300]


def _row_dict(row: Any) -> dict | None:
    return None if row is None else dict(row)


# ---------------------------------------------------------------------------------- world tools


def _msg_ids(html: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'href="/m/([^"/?#]+)"', html)))


async def _page(state: Any, site: str, path: str) -> Any:
    async with state.world_lock:  # the in-process world shares one sqlite store: one request at a time
        cookies = await state.world.login(site)
        return await state.world.request(site, "GET", path, cookies=cookies)


async def _mail_corpus(state: Any) -> dict[str, str]:
    """Every message's text, fetched once per run and cached on the state."""
    async with state.mail_lock:
        if state.mail_cache is None or state.mail_cache_ver != state.mail_ver:
            ver = state.mail_ver
            from personalagents.bureau.world.serve import html_to_text

            ids: list[str] = []
            for box in ("personal", "company"):
                r = await _page(state, "baymail", f"/?box={box}")
                ids += [i for i in _msg_ids(r.text) if i not in ids]
            cache: dict[str, str] = {}
            for i in ids:
                r = await _page(state, "baymail", f"/m/{i}")
                cache[i] = html_to_text(r.text)
            state.mail_cache, state.mail_cache_ver = cache, ver
        return state.mail_cache


def _terms(query: str) -> list[str]:
    return [t for t in re.split(r"\W+", query.lower()) if len(t) > 1]


async def inbox_search(state: Any, query: str) -> dict:
    corpus = await _mail_corpus(state)
    terms = _terms(query)
    hits = []
    for mid, text in corpus.items():
        low = text.lower()
        if terms and all(t in low for t in terms):
            hits.append({"id": mid, "text": text[:700]})
    return {"count": len(hits), "messages": hits[:12]}


async def calendar(state: Any, query: str = "", date: str = "") -> dict:
    from personalagents.bureau.world.serve import html_to_text

    r = await _page(state, "baycal", f"/?date={date}" if date else "/")
    lines = [ln for ln in html_to_text(r.text).splitlines() if ln.strip()]
    terms = _terms(query)
    if terms:
        lines = [ln for ln in lines if any(t in ln.lower() for t in terms)]
    return {"count": len(lines), "events": lines[:60]}


def parse_merchant(status: int, data: Any) -> dict | None | str:
    """Notte brand/retrieve: 200 {"brand": {"title", "domain", ...}} is a hit, 400 NOT_FOUND a miss (None);
    anything else is "unknown" (a string), which is never cached."""
    if status == 400 and isinstance(data, dict) and data.get("error_code") == "NOT_FOUND":
        return None
    brand = data.get("brand") if status == 200 and isinstance(data, dict) else None
    if isinstance(brand, dict) and (brand.get("title") or brand.get("domain")):
        return {"name": brand.get("title") or brand.get("domain"), "domain": brand.get("domain")}
    return "unknown"


async def _post_merchant(key: str, descriptor: str) -> tuple[int, Any]:
    body = {"type": "by_transaction", "transaction_info": descriptor, "country_gl": "us", "high_confidence_only": False}
    async with httpx.AsyncClient(timeout=MERCHANT_TIMEOUT_S) as c:
        r = await c.post(MERCHANT_URL, headers={"Authorization": f"Bearer {key}"}, json=body)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, None


_MISS_HINT = (
    "No merchant matched {d!r}. A miss means 'unknown', not fraud. If inbox_search also finds no receipt, record it "
    "with publish('merchants', [{{descriptor: {d!r}, name: null, known_vendor: 0}}], evidence='no merchant match, no "
    "receipt') using the EXACT descriptor from the transaction row, then propose the dispute with payload.txn_id."
)


async def merchant_resolve(state: Any, agent_id: str, descriptor: str) -> dict:
    b = state.broker
    row = b.conn.execute("SELECT * FROM merchants WHERE descriptor = ?", (descriptor,)).fetchone()
    if row is not None:
        out = {"found": bool(row["known_vendor"]), "name": row["name"], "domain": row["domain"], "cached": True}
        return out if out["found"] else {**out, "hint": _MISS_HINT.format(d=descriptor)}
    key = getattr(state.settings, "notte_api_key", None)
    if not key:
        return {"found": False, "unknown": True, "hint": _MISS_HINT.format(d=descriptor)}
    try:
        status, data = await _post_merchant(key, descriptor)
    except Exception:  # noqa: BLE001 - network trouble means "unknown"
        return {"found": False, "unknown": True, "hint": _MISS_HINT.format(d=descriptor)}
    found = parse_merchant(status, data)
    if isinstance(found, str):
        return {"found": False, "unknown": True, "hint": _MISS_HINT.format(d=descriptor)}
    row_out = {"descriptor": descriptor, "name": (found or {}).get("name"), "domain": (found or {}).get("domain")}
    await on_loop(
        b.publish,
        agent_id,
        "merchants",
        [{**row_out, "confidence": None, "known_vendor": int(found is not None)}],
        "notte merchant resolution",
    )
    out = {"found": found is not None, "name": row_out["name"], "domain": row_out["domain"]}
    return out if found is not None else {**out, "hint": _MISS_HINT.format(d=descriptor)}


# ---------------------------------------------------------------------------------- verify context


class VerifyContext:
    """ContractContext for the broker's `verify`. It runs on the event loop while holding the broker lock, so the
    pages and emails the contract needs are fetched BEFORE it starts (`prefetch`); the rest is broker-compiled SQL."""

    def __init__(self, state: Any, commit: dict):
        self.state, self.commit = state, commit
        self.pages: dict[tuple[str, str], str] = {}
        self.mail: dict[str, list[str]] = {}

    async def prefetch(self, contract: Any) -> None:
        from personalagents.bureau.contracts import predicates_of
        from personalagents.bureau.world.serve import html_to_text

        for p in predicates_of(contract):
            if p.get("type") == "page_matches":
                r = await _page(self.state, p["site"], p["path"])
                self.pages[(p["site"], p["path"])] = html_to_text(r.text) if r.status == 200 else ""
            elif p.get("type") == "email_matches":
                corpus = await _mail_corpus(self.state)
                terms = _terms(p["query"])
                self.mail[p["query"]] = [t for t in corpus.values() if terms and all(x in t.lower() for x in terms)]

    def outcome(self, predicate):
        from .outcomes import check_outcome

        row = self.state.broker.conn.execute(
            "SELECT confirmation FROM receipts WHERE commit_id=?", (self.commit["id"],)
        ).fetchone()
        return bool(row and check_outcome(self.state.world, predicate, row[0]))

    def fetch(self, site: str, path: str) -> str:
        return self.pages.get((site, path), "")

    def emails(self, query: str) -> list[str]:
        return self.mail.get(query, [])

    def sql(self, query: str) -> list[dict]:
        from personalagents.bureau.db import readonly_rows

        return readonly_rows(self.state.broker.conn, query)

    def write_count(self, site: str, path_regex: str) -> int:
        rows = self.state.broker.conn.execute(
            "SELECT path FROM world_writes WHERE site = ? AND accepted = 1", (site,)
        ).fetchall()
        return sum(1 for r in rows if re.search(path_regex, r["path"]))

    def reservation_cents(self) -> int | None:
        rid = self.commit.get("reservation_id")
        if not rid:
            return None
        r = self.state.broker.conn.execute("SELECT cents FROM reservations WHERE id = ?", (rid,)).fetchone()
        return None if r is None else int(r["cents"])


async def _chat(state: Any, text: str) -> dict:
    """Send `text` to Kai on BayChat and return the thread afterwards plus whatever followed our message."""
    from personalagents.bureau.world.serve import html_to_text

    async with state.world_lock:
        cookies = await state.world.login("baychat")
        await state.world.request("baychat", "POST", "/c/kai/send", form={"body": text}, cookies=cookies)
        r = await state.world.request("baychat", "GET", "/c/kai", cookies=cookies)
    thread = html_to_text(r.text)
    reply = thread.rsplit(text.strip(), 1)[1].strip() if text.strip() in thread else ""
    return {"reply": reply[:2000], "thread": thread[-3000:]}


# ---------------------------------------------------------------------------------- dispatch


def _need(args: dict, *keys: str) -> None:
    for k in keys:
        if args.get(k) in (None, ""):
            raise ValueError(f"missing argument '{k}'")


_FIELD_RE = re.compile(r"<(input|select|textarea)\b([^>]*)>", re.IGNORECASE)


def page_fields(html: str) -> dict[str, str]:
    """{field name: kind} for every named control of a page; kind is the input type (select/textarea as such)."""
    out: dict[str, str] = {}
    for tag, attrs in _FIELD_RE.findall(html):
        m = re.search(r'name="([^"]+)"', attrs)
        if not m:
            continue
        t = re.search(r'type="([^"]+)"', attrs)
        out.setdefault(m.group(1), (t.group(1).lower() if t else "text") if tag.lower() == "input" else tag.lower())
    return out


def _is_pos_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


async def validate_proposal(state: Any, agent: Any, args: dict) -> dict:
    """Fail fast with an actionable error; returns the normalised args (canonical site, derived path/method,
    resolved reservation). Raises ValueError for the model."""
    from personalagents.bureau.commit_checks import canonical_site, steps_of

    action = args.get("action")
    if action not in ("pay", "cancel", "dispute"):
        raise ValueError(f"action must be pay, cancel or dispute (got {action!r}); there is no 'other'")
    site = canonical_site(args.get("site"))
    sites = state.world.sites()
    if site not in sites:
        raise ValueError(f"unknown site {args.get('site')!r}; world sites: {', '.join(sites)}")
    payload = args.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    payload = dict(payload)
    out = {**args, "site": site, "method": "POST", "payload": payload}
    task_id = args.get("task_id") or agent["task_id"]
    steps = payload.get("steps")
    if steps is not None:
        if not isinstance(steps, list) or not steps:
            raise ValueError("payload.steps must be a non-empty list of {path, form}")
        for st in steps:
            if not isinstance(st, dict) or not str(st.get("path") or "").startswith("/"):
                raise ValueError('every step needs a path starting with \'/\', e.g. {"path": "/cancel/confirm"}')
            if st.get("form") is not None and not isinstance(st["form"], dict):
                raise ValueError("a step's form must be an object")
        out["path"] = str(steps[-1]["path"])
    path = str(out.get("path") or "")
    if not path.startswith("/"):
        raise ValueError("path is required (the form URL, e.g. '/pay/<bill id>'), or give payload.steps")
    commit = {"action": action, "site": site, "path": path, "payload": payload}
    if action == "cancel":
        return out
    if action == "pay":
        amount = payload.get("amount_cents")
        if not _is_pos_int(amount):
            raise ValueError("pay needs payload.amount_cents as a positive integer number of cents, e.g. 1234")
        carrying = [st for st in steps_of(commit) if st["form"]]
        if not carrying:
            raise ValueError(
                "pay needs a non-empty payload.form with the page's real field names (read the pay page with "
                "python: amount, method radio, add-on checkboxes left out), "
                'e.g. {"amount": "12.34", "method": "<method id>"}'
            )
        step = carrying[-1]
        r = await _page(state, site, step["path"].split("?")[0])
        if r.status != 200:
            raise ValueError(f"GET {site}{step['path']} answered {r.status}: that is not a real pay form URL")
        fields = page_fields(r.text)
        unknown = sorted(set(step["form"]) - set(fields))
        if unknown:
            raise ValueError(
                f"form fields {unknown} do not exist on {site}{step['path']}; real fields: {sorted(fields)}"
            )
        missing = sorted(k for k, kind in fields.items() if kind != "checkbox" and k not in step["form"])
        if missing:
            raise ValueError(f"form is missing the page's fields {missing} (hidden inputs and radios included)")
        rid = args.get("reservation_id")
        rows = state.broker.conn.execute(
            "SELECT * FROM reservations WHERE task_id = ? AND status = 'reserved' AND cents = ?", (task_id, amount)
        ).fetchall()
        if rid:
            if not any(x["id"] == rid for x in rows):
                raise ValueError(
                    f"reservation {rid} is not a live reservation of exactly {amount} cents on task {task_id}"
                )
        else:
            taken = {
                x["reservation_id"]
                for x in state.broker.conn.execute(
                    "SELECT reservation_id FROM commits"
                    " WHERE status NOT IN ('checks_failed','rejected','failed','verified')"
                )
            }
            free = [x for x in rows if x["id"] not in taken]
            if not free:
                raise ValueError(f"no live reservation of exactly {amount} cents on task {task_id}: call reserve first")
            out["reservation_id"] = free[0]["id"]
        return out
    txn_id = payload.get("txn_id")
    if not txn_id:
        raise ValueError(
            "dispute needs payload.txn_id, the id of a published transaction (copy it from the transactions rows)"
        )
    if state.broker.conn.execute("SELECT 1 FROM transactions WHERE id = ?", (txn_id,)).fetchone() is None:
        raise ValueError(f"transaction {txn_id!r} is not published: publish it to 'transactions' first")
    return out


async def dispatch(state: Any, agent_row: Any, name: str, args: dict) -> dict:
    """Run one tool for one agent. Always returns {"ok", "result", "error"}."""
    role, aid = agent_row["tier"] or agent_row["role"], agent_row["id"]
    if not isinstance(args, dict):
        args = {}
    if name == "http_post" and role != "executor":
        # not in this role's toolbox, but still routed so the blocked write is logged (world.blocked)
        res = await state.world_write(agent_row, str(args.get("site", "")), "POST", str(args.get("path", "")), {})
        out = {"ok": False, "result": res, "error": str(res.get("error"))}
    elif not any(t["function"]["name"] == name for t in run_schemas(state, agent_row)):
        out = {"ok": False, "result": None, "error": f"tool '{name}' is not available to a {role}"}
    elif name in LOCAL_TOOLS:
        out = {"ok": False, "result": None, "error": f"'{name}' runs inside your VM, not through the gateway"}
    else:
        try:
            result = await _run(state, agent_row, name, args)
            out = {"ok": True, "result": result, "error": None}
            if isinstance(result, dict) and result.get("ok") is False and "error" in result:
                out = {"ok": False, "result": result, "error": str(result["error"])}
        except Exception as e:  # noqa: BLE001 - the model gets the error, the gateway stays up
            out = {"ok": False, "result": None, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    state.tracer.tool(aid, name, args_summary(name, args), out["ok"])
    return out


async def _run(state: Any, agent: Any, name: str, args: dict) -> Any:
    b, aid = state.broker, agent["id"]
    th = on_loop
    if getattr(state, "bill_flow", None) and agent["role"] in ("lead", "helper"):
        return await state.bill_flow.run_tool(state, agent, args)
    if b.swarm:
        b.swarm.guard(aid)
        if name in ("request_help", "offer_help", "handoff", "escalate", "yield_for_children"):
            return await th(b.swarm.help, aid, name, args)
        if name in ("inspect_source", "prepare_payment"):
            from .commit_checks import canonical_site

            site = canonical_site(args["site"])
            source = "preview" if name == "prepare_payment" else args["source"]
            if name == "inspect_source" and source == "preview":
                raise ValueError("use prepare_payment")
            entity = args.get("entity", "")
            if agent["tier"] == "specialist":
                task = b.swarm.task(agent["task_id"])
                contract = json.loads(task["contract_json"] or "{}")
                if (source, site, entity) != (contract.get("source"), contract.get("site"), contract.get("entity", "")):
                    raise ValueError("outside specialist scope")
            if name == "prepare_payment":
                if not re.fullmatch(r"[\w-]+", entity):
                    raise ValueError("invalid bill id")
                r = await _page(state, site, "/pay/" + entity)
                if r.status != 200 or not {"amount", "method"} <= page_fields(r.text).keys():
                    raise ValueError("payment form unavailable")
            return await th(b.swarm.observe, aid, source, site, entity)
        if name == "propose_payment":
            return await th(b.swarm.propose_payment, aid, args["ref"])
        if name == "reallocate":
            raise ValueError("captains request help and workers volunteer at safe boundaries")
        if name == "claim_task":
            raise ValueError("finish this assignment first")
        if name == "depend":
            b.swarm.guard(aid, args["task_id"])
            if not b.swarm.task(args["blocked_by"]):
                raise ValueError("unknown blocker")
        if name == "request_approval":
            return {"requested": b.ready_to_batch(), "managed_by": "scheduler"}
    if name == "read_board":
        return await th(b.board)
    if name == "sql":
        from personalagents.bureau.db import database_file, readonly_rows

        _need(args, "query")
        s = state.settings
        # Resolve the file on the loop (the shared connection), then run the agent's query on its own read-only
        # connection in a thread, so a runaway query cannot stall every other request for sql_timeout_s.
        rows = await asyncio.to_thread(
            readonly_rows, database_file(b.conn), args["query"], (), s.sql_max_rows, s.sql_timeout_s
        )
        return {"rows": rows, "count": len(rows)}
    if name == "announce":
        _need(args, "body")
        await th(b.note, aid, args["body"], kind="announce", task_id=agent["task_id"])
        return {"ok": True}
    if name == "note":
        _need(args, "body")
        await th(b.note, aid, args["body"], kind="note", task_id=args.get("task_id") or agent["task_id"])
        return {"ok": True}
    if name == "delegate":
        parent = args.get("parent_id") or agent["task_id"]
        subs = args.get("subtasks")
        if not isinstance(subs, list) or not subs:
            raise ValueError("subtasks must be a non-empty list")
        ids = await th(b.delegate, aid, parent, subs)
        return {"task_ids": ids}
    if name == "depend":
        _need(args, "task_id", "blocked_by")
        released = await th(b.depend, args["task_id"], args["blocked_by"], args.get("reason", ""), agent_id=aid)
        return {"ok": True, "released": True} if released else {"ok": True}
    if name == "reallocate":
        _need(args, "agent_id", "task_id")
        await th(b.reallocate, aid, args["agent_id"], args["task_id"])
        return {"ok": True}
    if name == "request_approval":
        started = state.start_approval(aid)
        return {"requested": started}
    if name == "claim_task":
        row = await th(b.claim, aid, args.get("task_id"))
        return {"task": _row_dict(row)}
    if name == "publish":
        _need(args, "kind", "rows")
        n = await th(b.publish, aid, args["kind"], args["rows"], str(args.get("evidence", "")))
        return {"published": n}
    if name == "reserve":
        _need(args, "payee", "cents")
        rid = await th(b.reserve, aid, args.get("task_id") or agent["task_id"], args["payee"], int(args["cents"]))
        return {"reservation_id": rid}
    if name == "propose_commit":
        from personalagents.bureau.commit_checks import FactView

        _need(args, "action", "site")
        args = await validate_proposal(state, agent, args)
        cid = await th(
            b.propose_commit,
            aid,
            args.get("task_id") or agent["task_id"],
            args["action"],
            args["site"],
            args["method"],
            args["path"],
            args.get("payload") or {},
            args.get("reservation_id"),
            FactView(b.conn),
        )
        row = b.conn.execute("SELECT status, checks_json FROM commits WHERE id = ?", (cid,)).fetchone()
        return {"commit_id": cid, "status": row["status"], "checks": json.loads(row["checks_json"] or "[]")}
    if name == "http_get":
        _need(args, "site", "path")
        from personalagents.bureau.world.serve import html_to_text

        r = await _page(state, args["site"], args["path"])
        return {"status": r.status, "raw": r.text, "text": html_to_text(r.text)}
    if name == "http_post":
        _need(args, "site", "path")
        return await state.world_write(agent, args["site"], "POST", args["path"], args.get("form") or {})
    if name == "inbox_search":
        _need(args, "query")
        return await inbox_search(state, args["query"])
    if name == "calendar":
        return await calendar(state, args.get("query", ""), args.get("date", ""))
    if name == "merchant_resolve":
        _need(args, "descriptor")
        return await merchant_resolve(state, aid, args["descriptor"])
    if name == "browser_submit":
        from .payment_browser import payment_step

        cid = agent["commit_id"]
        row = b.conn.execute("SELECT * FROM commits WHERE id=?", (cid,)).fetchone()
        if not row or row["executor_id"] != aid or row["status"] != "executing" or cid in state.browser_attempts:
            raise ValueError("payment unavailable or already attempted")
        state.browser_attempts.add(cid)
        try:
            result = await payment_step(state, agent, dict(row))
        except (ValueError, RuntimeError):
            # A dropped browser response cannot authorize a second submission. If the gateway
            # captured a receipt, pass that through the usual independent verifier.
            receipt = b.conn.execute("SELECT confirmation FROM receipts WHERE commit_id=?", (cid,)).fetchone()
            if not receipt:
                await th(partial(b.record_executed, cid, False, {"details": "unconfirmed"}, executor_id=aid))
                raise
            result = {"confirmation": receipt[0], "details": "gateway receipt, verification required"}
        await th(partial(b.record_executed, cid, True, result, executor_id=aid))
        return result
    if name.startswith("browser_"):
        try:
            return await _browser(state, agent, name, args)
        except Exception:
            raise RuntimeError("browser action unavailable or outside the assigned site") from None
    if name in ("chat_kai", "report_to_kai"):
        _need(args, "text")
        return await _chat(state, args["text"])
    if name == "report_executed":
        cid = agent["commit_id"]
        if not cid:
            raise ValueError("you have no commit assigned")
        if args.get("ok"):
            left = state.pending_steps(cid) if hasattr(state, "pending_steps") else 0
            if left:
                raise ValueError(f"{left} approved step(s) are not posted yet; post them in order before reporting ok")
        result = {k: args.get(k) for k in ("confirmation", "path", "details")}
        await th(partial(b.record_executed, cid, bool(args.get("ok")), result, executor_id=aid))
        return {"ok": True}
    if name == "verify":
        _need(args, "commit_id")
        if args["commit_id"] != agent["commit_id"]:
            raise ValueError("verifier must be assigned to this commit")
        commit = _row_dict(b.conn.execute("SELECT * FROM commits WHERE id = ?", (args["commit_id"],)).fetchone())
        if commit is None:
            raise ValueError("unknown commit")
        task = b.conn.execute("SELECT contract_json FROM tasks WHERE id = ?", (commit["task_id"],)).fetchone()
        if state.settings.executor_mode in ("browser", "browser-payments") and commit["action"] == "pay":
            from .payment_browser import payment_step

            await payment_step(state, agent, commit)
        ctx = VerifyContext(state, commit)
        if task is not None and task["contract_json"]:
            await ctx.prefetch(json.loads(task["contract_json"]))
        res = await th(b.verify, aid, args["commit_id"], args.get("evidence") or {}, ctx)
        # TraceBridge owns verify.ok and verify.failed, including the actual failure rule.
        return {"verified": bool(res.ok), "details": res.details}
    raise ValueError(f"unhandled tool {name}")


async def _browser(state: Any, agent: Any, name: str, args: dict) -> Any:
    aid = agent["id"]
    pool = state.browser
    if pool is None:
        raise RuntimeError("browsers are not enabled for this run")
    if name == "browser_open":
        _need(args, "site")
        row = state.broker.conn.execute("SELECT site FROM commits WHERE id=?", (agent["commit_id"],)).fetchone()
        path = args.get("path") or "/"
        if not row or row[0] != args["site"] or not re.fullmatch(r"/[a-zA-Z0-9/_-]*", path):
            raise ValueError("invalid assigned browser page")
        await pool.open(aid, row[0], path)
        return {"opened": True}
    if name == "browser_act":
        _need(args, "instruction")
        result = await pool.act(aid, args["instruction"])
        return {"success": result["success"]}
    if name == "browser_observe":
        return {"observation": (await pool.observe(aid)).replace(pool.cap_for(aid), "[hidden]")}
    if name == "browser_scrape":
        return {"text": (await pool.scrape(aid)).replace(pool.cap_for(aid), "[hidden]")}
    await pool.close(aid)
    return {"ok": True}
