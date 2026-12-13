"""Short replies for the phone. Only verified receipts can describe completed actions."""

from __future__ import annotations

import re
from typing import Any

_GREETING = re.compile(r"^(?:hi|hey|hello|yo)\b(?:[, ]+(?:astra|(?:beehive )?bureau|beehive)\b)?[,! ]*")
_READY = re.compile(r"(?:(?:are )?(?:you|u) )?(?:ready|there|online|listening)(?: yet)?(?:,? (?:astra|(?:beehive )?bureau|beehive))?")


def greeting(command: str, forwarded: bool = False) -> str | None:
    clean = _GREETING.sub("", command)
    if not clean:
        return "Hey!"
    if _READY.fullmatch(clean) or clean in {"ping", "test"}:
        return "I’m ready." if "ready" in clean else "I’m here."
    if clean in {"help", "what can you do", "how does this work"}:
        if forwarded:
            return "Forward the statement to the test inbox, then text “Pay my forwarded bill”."
        return "I can pay bills, cancel subscriptions, and dispute charges on your test accounts."
    return None


def _money(cents: int) -> str:
    return f"${cents / 100:,.2f}".removesuffix(".00")


def label(value: str) -> str:
    name = " ".join(value.split())
    # The simulator sometimes supplies the portal slug and a database key as the label.
    for slug, display in (("baypower", "Bay Power & Gas"), ("baywater", "Bay Water Utility")):
        if name.casefold() in {slug, f"{slug} bill_{slug}_dec", f"bill_{slug}_dec"}:
            return display
    return name


def why(payment: dict | None) -> str:
    if not payment:
        return "I don’t have a payment breakdown for that request."
    due, pending = _money(payment["due_cents"]), payment["pending_cents"]
    if not pending:
        return f"The full {due} was due."
    return f"The bill was {due}. {_money(pending)} was already pending, leaving {_money(payment['paid_cents'])}."


def _result(row: dict) -> str:
    name = label(row.get("label") or "")
    amount = _money(row.get("amount_cents") or 0)
    if row["action"] == "pay":
        return f"Paid {amount}" + (f" to {name}." if name else ".")
    if row["action"] == "cancel":
        saving = row.get("monthly_cents")
        return f"Canceled {name or 'your subscription'}." + (f" You’ll save {_money(saving)}/month." if saving else "")
    if row["action"] == "dispute":
        return f"Disputed the {amount} charge" + (f" from {name}." if name else ".")
    return f"Confirmed {name}." if name else "Confirmed."


def outcome(o: dict[str, Any]) -> str:
    status = o.get("status")
    if status == "declined":
        return "I didn’t submit anything."
    if status == "approval expired":
        return "The approval expired. Nothing was submitted."
    if status == "stopped: no work delegated":
        return "What would you like me to do?"
    count = int(o.get("landed") or 0)
    if not count:
        if status == "stopped: deadline":
            return "I ran out of time before I could confirm the result."
        if status == "done":
            return "I couldn’t confirm any changes."
        return "I couldn’t confirm the result. Check the account before trying again."

    results = o.get("results") or []
    payment = o.get("payment")
    if results:
        lines = [_result(row) for row in results[:3]]
        if count > len(lines):
            lines.append(f"{count - len(lines)} more confirmed.")
    elif payment:
        lines = [f"Paid {_money(payment['paid_cents'])}."]
    else:
        lines = ["Confirmed." if count == 1 else f"Confirmed {count} changes."]
    if payment and payment.get("pending_cents"):
        lines.append(f"{_money(payment['pending_cents'])} is still pending.")
    if status != "done":
        lines.append("I couldn’t confirm the rest.")
    codes = o.get("confirmations") or ([payment["confirmation"]] if payment and payment.get("confirmation") else [])
    if codes:
        lines.append(("Confirmation " if len(codes) == 1 else "Confirmations ") + ", ".join(codes))
    if o.get("receipt_status") == "reply unconfirmed":
        lines.append("I couldn’t confirm the email receipt went through.")
    return "\n".join(lines)
