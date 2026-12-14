"""Conservative scope and coverage for the generated life-admin domain."""

import json
import re

from . import outcomes

VERBS = {"pay": r"pay|settle", "cancel": r"cancel|terminate|unsubscribe", "dispute": "dispute"}
NEG = r"(?:do not|don['’]t|never|avoid|no|except|exclude|excluding|without|skip|keep|leave|but not|not)"
TYPES = {"pay": "payment_posted", "cancel": "subscription_cancelled", "dispute": "dispute_submitted"}


def requested(goal, action):
    verb = r"\b(?:" + VERBS[action] + r")\b"
    return bool(re.search(verb, goal) and not re.search(NEG + r"\s+(?:\w+\s+){0,2}" + verb, goal))


def names(world, goal, action):
    """Resolve the simulator's brand IDs and unambiguous service words from its inventory."""
    kind = "portal_brand" if action == "pay" else "sub_brand"
    targets = set()
    excluded = set()
    for b in world.objects(kind):
        aliases = {b["id"], b["name"].lower()}
        if action == "pay":
            aliases.update(set(b["name"].lower().split()) & {"power", "water"})
            if b["id"] == "baypower":
                aliases.update({"electric", "electricity", "electric bill", "electricity bill"})
        for alias in aliases:
            for m in re.finditer(r"\b" + re.escape(alias) + r"\b", goal):
                clause = re.split(r"[.,;]|\band\b", goal[: m.start()])[-1]
                bucket = excluded if re.search(r"\b" + NEG + r"\b", clause) else targets
                bucket.add(b["id"])
    return targets - excluded, excluded


def spending_limit(goal, cap):
    for m in re.finditer(
        r"(?:under|below|up to|at most|no more than|limit|cap|budget)(?: of| is|:)?\s*\$([\d,]+(?:\.\d{1,2})?)",
        goal.lower(),
    ):
        value = outcomes.cents(m[1].replace(",", ""))
        cap = min(cap, value - int(m[0].startswith(("under", "below"))))
    return max(0, cap)


def require_scope(world, goal, action, pred):
    if not requested(goal, action):
        raise ValueError("action outside objective")
    if action == "dispute":
        if pred["entity"] not in goal and not re.search(r"unauthori[sz]ed|unrecogni[sz]ed|fraud", goal):
            raise ValueError("dispute target unclear")
        return
    named, excluded = names(world, goal, action)
    broad = "life-admin sweep" in goal or bool(
        re.search(r"\bbills\b" if action == "pay" else r"\bsubscriptions\b", goal)
    )
    if pred["site"] in excluded or (pred["site"] not in named and (named or not broad) and pred["entity"] not in goal):
        raise ValueError("site outside named targets")
    if action == "pay" and re.search(r"\b(?:credit|debit) card\b", goal):
        raise ValueError("only bank transfers are supported")


def missing(swarm):
    world = swarm.b.world
    goal = swarm.task(swarm.root)["goal"].lower()
    committed = [
        json.loads(r[0])
        for r in swarm.db.execute("SELECT predicate FROM commits WHERE status='verified' AND predicate IS NOT NULL")
    ]
    sites = set(world.inventory_sites)
    for action, template in TYPES.items():
        if not requested(goal, action):
            continue
        done = {p["site"] for p in committed if p["type"] == template}
        if not done:
            return f"no verified {action} action"
        if action != "dispute":
            named, excluded = names(world, goal, action)
            if named - done:
                return f"unverified {action} targets: {sorted(named - done)}"
            if action == "pay" and not named and "bills" in goal:
                bills = {b["id"] for b in world.objects("bill") if b["brand"] in sites - excluded}
                if bills - {p["entity"] for p in committed if p["type"] == template}:
                    return "missing bill coverage"
    named, excluded = names(world, goal, "cancel")
    covered = {p["site"] for p in committed if p["type"] == "subscription_cancelled"}
    reviewed = set()
    for (
        r
    ) in swarm.db.execute("""SELECT site,data_json,ref,result_json FROM observations o JOIN tasks t ON t.id=o.task_id
            WHERE source='subscription' AND t.status='verified' AND kind='item'"""):
        result = json.loads(r["result_json"] or "{}")
        if r["ref"] not in result.get("evidence_refs", []) or result.get("outcome") not in ("keep", "leave"):
            continue
        data = outcomes.usage(world, r["site"])
        if data != json.loads(r["data_json"]):
            return "subscription evidence changed"
        if r["site"] in named and "charge" in goal and not data["receipts"]:
            return "charge lacks a matching receipt"
        reviewed.add(r["site"])
    if named - reviewed - covered:
        return f"missing subscription evidence: {sorted(named - reviewed - covered)}"
    if "life-admin sweep" in goal or "subscriptions" in goal:
        subs = [x for x in world.objects("subscription") if x["brand"] in sites - excluded]
        if {s["brand"] for s in subs} - reviewed - covered:
            return "missing subscription coverage"
        target = re.search(r"(\d+)%", goal)
        if target and 100 * swarm.b.digest()["savings_cents"] < int(target[1]) * sum(
            outcomes.cents(x["price"]) for x in subs
        ):
            return "savings target unmet"
    return None
