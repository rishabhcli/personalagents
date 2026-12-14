"""What a run got ready and which teams finished, for the phone reply when nothing landed.

Read only from the run's own databases (never from model text): commits that passed the checks but never landed,
whether an approval was ever requested, and each area team's final status.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path
from typing import Any

READY = ("awaiting_approval", "approved", "executed")
FINISHED = ("done", "verified")


def _ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _names(run_dir: Path) -> dict[str, str]:
    path = run_dir / "world.db"
    if not path.exists():
        return {}
    with contextlib.closing(_ro(path)) as conn:
        rows = conn.execute(
            "SELECT id, data FROM objects WHERE kind IN ('sub_brand', 'portal_brand', 'policy_brand')"
        ).fetchall()
    names = {}
    for slug, data in rows:
        with contextlib.suppress(ValueError, TypeError):
            names[slug] = json.loads(data).get("name") or slug
    return names


def unfinished(run_dir: str | Path) -> dict[str, Any]:
    run_dir = Path(run_dir)
    path = run_dir / "bureau.db"
    if not path.exists():
        return {}
    names = _names(run_dir)
    with contextlib.closing(_ro(path)) as conn:
        commits = conn.execute(
            f"SELECT action, site, status FROM commits WHERE status IN ({','.join('?' * len(READY))})"
            " AND id NOT IN (SELECT commit_id FROM landed) ORDER BY created_at, id",
            READY,
        ).fetchall()
        asked = bool(conn.execute("SELECT 1 FROM approvals").fetchone())
        teams = conn.execute("SELECT title, status FROM tasks WHERE kind = 'area' ORDER BY rowid").fetchall()
    return {
        "prepared": [{"action": a, "name": names.get(s, s), "status": st} for a, s, st in commits],
        "asked": asked,
        "teams": [{"name": (title or "").split(" — ")[0].strip(), "status": st} for title, st in teams],
    }


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def nothing_submitted(o: dict[str, Any]) -> bool:
    """True only when the run's own records show no approval was asked and nothing reached execution."""
    prepared = o.get("prepared")
    return bool(prepared) and not o.get("asked") and all(p["status"] == "awaiting_approval" for p in prepared)


def lines(o: dict[str, Any]) -> list[str]:
    out = []
    prepared = o.get("prepared") or []
    if prepared:
        by_action: dict[str, list[str]] = {}
        for p in prepared:
            by_action.setdefault(p["action"], []).append(p["name"])
        parts = [f"{action} {_join(names)}" for action, names in by_action.items()]
        out.append(f"Ready to go: {'; '.join(parts)}.")
    teams = o.get("teams") or []
    done = [t["name"] for t in teams if t["status"] in FINISHED and t["name"]]
    open_ = [t["name"] for t in teams if t["status"] not in FINISHED and t["name"]]
    bits = []
    if done:
        bits.append(f"Finished: {_join(done)}.")
    if open_:
        bits.append(f"Didn’t finish: {_join(open_)}.")
    if bits:
        out.append(" ".join(bits))
    return out
