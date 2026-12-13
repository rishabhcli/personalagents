"""Completion contracts: a task is only `verified` when its contract holds against the world."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol


class ContractContext(Protocol):
    def outcome(self, predicate: dict) -> bool: ...
    def fetch(self, site: str, path: str) -> str: ...
    def emails(self, query: str) -> list[str]: ...
    def sql(self, query: str) -> list[dict]: ...
    def write_count(self, site: str, path_regex: str) -> int: ...
    def reservation_cents(self) -> int | None: ...


@dataclass
class ContractResult:
    ok: bool
    details: list[dict] = field(default_factory=list)


def predicates_of(contract) -> list[dict]:
    """Accept a single predicate, a list, or {"all": [...]} / {"predicates": [...]}."""
    if not contract:
        return []
    if isinstance(contract, list):
        return [p for p in contract if isinstance(p, dict)]
    if isinstance(contract, dict):
        for key in ("all", "predicates"):
            if isinstance(contract.get(key), list):
                return [p for p in contract[key] if isinstance(p, dict)]
        if "type" in contract:
            return [contract]
    return []


def _check(pred: dict, ctx: ContractContext) -> tuple[bool, str]:
    kind = pred.get("type")
    if kind in ("payment_posted", "subscription_cancelled", "dispute_submitted"):
        return ctx.outcome(pred), f"{kind} {pred['entity']} matched gateway receipt and world"
    if kind == "page_matches":
        page = ctx.fetch(pred["site"], pred["path"])
        return bool(re.search(pred["regex"], page or "")), f"{pred['site']}{pred['path']} ~ {pred['regex']}"
    if kind == "email_matches":
        found = any(re.search(pred["regex"], e or "") for e in ctx.emails(pred["query"]))
        return found, f"email {pred['query']!r} ~ {pred['regex']}"
    if kind == "sql":
        rows = ctx.sql(pred["query"])
        value = next(iter(rows[0].values()), None) if rows else None
        return bool(value), f"sql {pred['query']!r} -> {value!r}"
    if kind == "write_log":
        want = int(pred.get("count", 1))
        got = ctx.write_count(pred["site"], pred["path_regex"])
        return got == want, f"writes {pred['site']} {pred['path_regex']}: {got} (want {want})"
    if kind == "amount_eq_reservation":
        reserved = ctx.reservation_cents()
        want = pred.get("amount_cents")
        return (
            reserved is not None and want is not None and int(want) == int(reserved),
            f"amount {want} vs reservation {reserved}",
        )
    return False, f"unknown predicate type {kind!r}"


def evaluate(contract, ctx: ContractContext) -> ContractResult:
    preds = predicates_of(contract)
    if not preds:
        return ContractResult(False, [{"type": None, "ok": False, "info": "empty contract proves nothing"}])
    details = []
    for pred in preds:
        try:
            ok, info = _check(pred, ctx)
        except Exception as exc:  # a broken probe is a failed proof, never a crash
            ok, info = False, f"error: {type(exc).__name__}: {exc}"
        details.append({"type": pred.get("type"), "ok": bool(ok), "info": info})
    return ContractResult(all(d["ok"] for d in details), details)
