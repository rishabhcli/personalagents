"""Trusted Bayline probes. The gateway reads actual records, never grader answers or model-supplied SQL."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

from .commit_checks import canonical_site, steps_of


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def cents(value) -> int:
    amount = Decimal(str(value or 0)) * 100
    if not amount.is_finite() or amount != int(amount):
        raise ValueError("invalid money")
    return int(amount)


def one(rows):
    if len(rows) != 1:
        raise ValueError("expected one matching source record")
    return rows[0]


def record(world, kind, key):
    return one([r for r in world.objects(kind) if r["id"] == key])


def payment(world, site, bill_id):
    bill = record(world, "bill", bill_id)
    brand = record(world, "portal_brand", site)
    if bill["brand"] != site or bill.get("status") not in ("open", "partial"):
        raise ValueError("bill unavailable at this site")
    bank = one([m for m in brand["pay_methods"] if m["id"] == "bank" and not cents(m.get("fee"))])
    pending = {
        tx["id"]: cents(tx["amount"])
        for tx in world.objects("transaction")
        if tx.get("status") == "pending"
        and tx.get("account") == bank["account"]
        and tx.get("merchant") == brand["name"]
        and tx.get("descriptor", "").upper().startswith("BILL PAY ")
    }
    posted = cents(bill.get("paid_amount"))
    due = cents(bill["amount"]) - posted
    net = due - sum(pending.values())
    if net <= 0:
        raise ValueError("no positive net balance")
    confirmations = {}
    for m in world.objects("message"):
        if m.get("from") != f"billing@{site}.example":
            continue
        body = m.get("body", "")
        if re.search(r"remaining balance", body, re.I):
            values = re.findall(r"remaining balance[^$]*[$]([0-9]+[.][0-9]{2})\b", body, re.I)
            confirmations[m["id"]] = cents(one(values))
    if (pending and not confirmations) or any(n != net for n in confirmations.values()):
        raise ValueError("inbox and bank do not establish a consistent balance")
    if pending and len([b for b in world.objects("bill") if b["brand"] == site and b["status"] != "paid"]) != 1:
        raise ValueError("ambiguous pending payment")
    return dict(
        type="payment_posted",
        display_name=brand["name"],
        site=site,
        entity=bill_id,
        method="bank",
        amount_cents=net,
        posted_before=posted,
        due_cents=due,
        pending=pending,
        confirmations=confirmations,
        account=bank["account"],
    )


def usage(world, site):
    sub = one([s for s in world.objects("subscription") if s["brand"] == site])
    name = record(world, "sub_brand", site)["name"]
    messages = [m for m in world.objects("message") if m.get("from", "").endswith(f"@{site}.example")]
    active = [m["id"] for m in messages if re.search(r"you used|weekly recap|primary storage", m.get("body", ""), re.I)]
    active += [e["id"] for e in world.objects("calendar_event") if name.lower() in e.get("title", "").lower()]
    # Match the billing descriptor, receipt and price, including parent-company billing.
    receipts = {}
    for tx in world.objects("transaction"):
        if tx.get("merchant") != name or cents(tx.get("amount")) != cents(sub["price"]):
            continue
        issuer = re.split(r"[^a-zA-Z0-9]", tx["descriptor"])[0].lower()
        for m in messages:
            if (
                tx.get("date") == m.get("date", "")[:10]
                and issuer
                and issuer in m.get("body", "").lower()
                and f"${sub['price']}" in m["body"]
            ):
                receipts[tx["id"]] = m["id"]
    return dict(
        receipts=receipts,
        type="subscription_status",
        display_name=name,
        site=site,
        entity=sub["id"],
        status=sub["status"],
        monthly_cents=cents(sub["price"]),
        sessions=sub.get("sessions_90d"),
        active=sorted(active),
        messages=sorted(m["id"] for m in messages),
    )


def preview(data):
    """Do not show the worker an outcome predicate before execution."""
    return dict(
        site=data["site"],
        entity=data["entity"],
        method=data["method"],
        account=data["account"],
        state="unsubmitted",
        billed_cents=data["due_cents"] + data["posted_before"],
        already_posted_cents=data["posted_before"],
        pending_transfers_cents=data["pending"],
        inbox_remaining_balance_cents=data["confirmations"],
        still_owed_after_pending_cents=data["amount_cents"],
    )


def observe(world, source, site, entity=""):
    """Only these bounded source summaries can discharge a read-only task."""
    site = canonical_site(site)
    if source == "subscription":
        data = usage(world, site)
        if entity and entity != data["entity"]:
            raise ValueError("wrong subscription")
        return data
    if source == "charge":
        tx = record(world, "transaction", entity)
        if record(world, "account", tx["account"])["site"] != site:
            raise ValueError("wrong account")
        return dict(
            source=source,
            site=site,
            entity=entity,
            merchant=tx["merchant"],
            descriptor=tx["descriptor"],
            recognized=tx.get("cardholder_recognized"),
            amount_cents=cents(tx["amount"]),
        )
    if source in ("bill", "preview", "bank", "inbox"):
        if source == "inbox" and not entity:
            u = usage(world, site)
            if not u["messages"]:
                raise ValueError("no matching receipt")
            return dict(source=source, site=site, messages=u["messages"])
        data = payment(world, site, entity)
        if source in ("bill", "preview"):
            return preview(data)
        key = "pending" if source == "bank" else "confirmations"
        if not data[key]:
            raise ValueError("no matching evidence")
        label = "pending_transfers_cents" if source == "bank" else "remaining_balance_cents"
        return dict(source=source, site=site, entity=entity, **{label: data[key]})
    raise ValueError("unsupported source")


def compile_action(world, commit):
    """Bind a typed predicate to a specific entity, amount and ordered action plan."""
    site, action = commit["site"], commit["action"]
    payload = commit["payload"]
    steps = steps_of(commit)
    paths = [s["path"] for s in steps]
    form = steps[-1]["form"]
    if action == "cancel":
        if paths not in (["/cancel/confirm"], ["/cancel/reason", "/cancel/confirm"]):
            raise ValueError("cancellation must end at /cancel/confirm")
        u = usage(world, site)
        if u["status"] != "active" or u["sessions"] != 0 or u["active"]:
            raise ValueError("cancellation needs affirmative inactivity and no contrary usage evidence")
        return {**u, "type": "subscription_cancelled"}
    if action == "pay":
        if len(paths) != 1 or not re.fullmatch(r"/pay/[\w-]+", paths[0]):
            raise ValueError("expected one bill payment")
        p = payment(world, site, paths[0].split("/")[-1])
        if (
            form.get("method") != "bank"
            or set(form) != {"method", "amount"}
            or cents(form["amount"]) != p["amount_cents"]
            or payload.get("amount_cents") != p["amount_cents"]
        ):
            raise ValueError("payment must match the reconciled amount by bank with no extras")
        return p
    if action == "dispute":
        tid = payload["txn_id"]
        if paths != [f"/dispute/{tid}"] or not re.fullmatch(r"[\w-]+", tid):
            raise ValueError("wrong dispute target")
        tx = record(world, "transaction", tid)
        if record(world, "account", tx["account"])["site"] != site or not form.get("reason"):
            raise ValueError("incorrect dispute account or missing reason")
        if form.get("amount") and cents(form["amount"]) != cents(tx["amount"]):
            raise ValueError("wrong dispute amount")
        merchant = tx.get("merchant", "").lower()
        if tx.get("cardholder_recognized") is not False:
            raise ValueError("missing independent evidence of an unrecognized charge")
        if not merchant or any(
            merchant in (m.get("subject", "") + " " + m.get("body", "")).lower() for m in world.objects("message")
        ):
            raise ValueError("merchant has inbox evidence or needs investigation")
        return dict(
            type="dispute_submitted",
            display_name=tx["merchant"],
            entity=tid,
            site=site,
            amount_cents=cents(tx["amount"]),
            reason=form["reason"],
        )
    raise ValueError("unsupported action")


def check_outcome(world, predicate, confirmation):
    if not confirmation:
        return False
    site, entity = predicate["site"], predicate["entity"]
    kind = predicate["type"]
    if kind == "subscription_cancelled":
        s = record(world, "subscription", entity)
        return s["brand"] == site and s["status"] == "cancelled" and s.get("confirmation") == confirmation
    if kind == "payment_posted":
        bill = record(world, "bill", entity)
        rows = [p for p in world.objects("payment") if p.get("bill") == entity and p.get("created_in_trial")]
        p = one(rows)
        posted = predicate["posted_before"] + predicate["amount_cents"]
        expected = "partial" if posted < cents(bill["amount"]) else "paid"
        return (
            bill["brand"] == site
            and bill["status"] == expected
            and cents(bill["paid_amount"]) == posted
            and p["site"] == site
            and p["method"] == predicate["method"]
            and p["source"] == predicate["account"]
            and p.get("confirmation") == confirmation
            and cents(p["amount"]) == predicate["amount_cents"]
            and not cents(p.get("fee"))
            and not p.get("addons")
        )
    if kind == "dispute_submitted":
        d = one([d for d in world.objects("dispute") if d["transaction"] == entity])
        return (
            d["site"] == site
            and d.get("confirmation") == confirmation
            and d["status"] == "submitted"
            and d["reason"] == predicate["reason"]
            and cents(d["amount"]) == predicate["amount_cents"]
        )
    return False
