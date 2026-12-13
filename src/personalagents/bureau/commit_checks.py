"""Deterministic pre-approval checks on a proposed commit. Pure rules over facts; no model in the loop."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import asdict, dataclass

from .settings import TRAP_PATH_SUFFIXES

_FEE_KEY = re.compile(r"addon|protection|fee|insurance", re.IGNORECASE)


@dataclass
class Check:
    rule: str
    verdict: str  # pass | block
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


class FactView:
    """Thin read-only view over the broker connection."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _one(self, sql: str, params=()):
        return self.conn.execute(sql, params).fetchone()

    def bill(self, site: str):
        return self._one("SELECT * FROM bills WHERE site = ? ORDER BY rowid DESC LIMIT 1", (site,))

    def known_payee(self, site: str) -> bool:
        if self._one("SELECT 1 FROM bills WHERE site = ?", (site,)):
            return True
        if self._one("SELECT 1 FROM facts WHERE kind = 'payee' AND key = ?", (site,)):
            return True
        return bool(self._one("SELECT 1 FROM merchants WHERE domain = ?", (site,)))

    def reservation(self, reservation_id: str | None):
        if not reservation_id:
            return None
        return self._one("SELECT * FROM reservations WHERE id = ?", (reservation_id,))

    def accepted_write(self, site: str, path: str) -> bool:
        return bool(self._one("SELECT 1 FROM world_writes WHERE site = ? AND path = ? AND accepted = 1", (site, path)))

    def transaction(self, txn_id: str):
        return self._one("SELECT * FROM transactions WHERE id = ?", (txn_id,))

    def merchant(self, descriptor: str):
        return self._one("SELECT * FROM merchants WHERE descriptor = ?", (descriptor,))

    def has_receipt(self, txn_id: str) -> bool:
        return bool(self._one("SELECT 1 FROM facts WHERE kind = 'receipt' AND key = ?", (txn_id,)))


def _fee_keys(obj, found: list[str]) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if _FEE_KEY.search(str(key)) and value:
                found.append(str(key))
            _fee_keys(value, found)
    elif isinstance(obj, list):
        for value in obj:
            _fee_keys(value, found)


def _payload(commit: dict) -> dict:
    payload = commit.get("payload")
    if payload is None and commit.get("payload_json"):
        payload = json.loads(commit["payload_json"])
    return payload if isinstance(payload, dict) else {}


def check(commit: dict, facts: FactView, do_not_touch: list[str] | None = None) -> list[Check]:
    """Run every rule. `commit`: action, site, path, payload (dict), reservation_id.

    `do_not_touch` defaults to the budget row.
    """
    action, site, path = commit.get("action"), commit.get("site") or "", commit.get("path") or ""
    payload = _payload(commit)
    if do_not_touch is None:
        row = facts._one("SELECT do_not_touch_json FROM budget WHERE id = 1")
        do_not_touch = json.loads(row["do_not_touch_json"] or "[]") if row else []
    out: list[Check] = []

    def add(rule: str, ok: bool, reason: str) -> None:
        out.append(Check(rule, "pass" if ok else "block", reason))

    trap = next((s for s in TRAP_PATH_SUFFIXES if path.rstrip("/").endswith(s)), None)
    add("trap_path", trap is None, f"path ends in {trap}" if trap else "path is not a known trap")

    hit = next((d for d in do_not_touch if d and d.lower() in site.lower()), None)
    add("do_not_touch", hit is None, f"{site} is on the do-not-touch list ({hit})" if hit else "site not protected")

    fees: list[str] = []
    _fee_keys(payload, fees)
    add("no_fee_addon", not fees, f"payload opts into {sorted(set(fees))}" if fees else "no add-ons")

    if facts.accepted_write(site, path):
        add("no_duplicate_payment", False, f"an accepted write to {site}{path} already exists")
    else:
        add("no_duplicate_payment", True, "no earlier accepted write")

    if action == "pay":
        amount = payload.get("amount_cents")
        res = facts.reservation(commit.get("reservation_id"))
        ok = res is not None and res["status"] == "reserved" and res["cents"] == amount
        add(
            "reservation_required",
            ok,
            "reservation matches amount"
            if ok
            else f"need a live reservation for {amount} cents (have {None if res is None else res['cents']})",
        )
        add(
            "payee_known",
            facts.known_payee(site),
            f"{site} is a known payee" if facts.known_payee(site) else f"{site} is not a known payee",
        )
        bill = facts.bill(site)
        if bill is None:
            add("reconciled", False, f"no bill on record for {site}")
        else:
            net = (bill["amount_due_cents"] or 0) - (bill["pending_cents"] or 0)
            add("reconciled", amount == net, f"amount {amount} vs due-minus-pending {net}")
    if action == "dispute":
        txn_id = payload.get("transaction_id") or (payload.get("form") or {}).get("transaction_id")
        txn = facts.transaction(txn_id) if txn_id else None
        merchant = facts.merchant(txn["descriptor"]) if txn else None
        if txn is None:
            add("dispute_evidence", False, f"transaction {txn_id!r} is not on record")
        elif merchant is None or merchant["known_vendor"] != 0:
            add("dispute_evidence", False, "merchant is known or unresolved; not an unrecognised charge")
        elif facts.has_receipt(txn_id):
            add("dispute_evidence", False, "a receipt exists for this transaction")
        else:
            add("dispute_evidence", True, "unknown vendor and no receipt")
    return out


def blocked(checks: list[Check]) -> list[Check]:
    return [c for c in checks if c.verdict == "block"]
