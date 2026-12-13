"""S4 spike, step 3: HTTP round-trip contract against a served world + direct SQLite diff of what changed.

  PYTHONDONTWRITEBYTECODE=1 vendor/personal-agent-bench/.venv/bin/python scripts/spike_world_roundtrip.py \
      --base http://127.0.0.1:8790 --mode host \
      --db runs/spikes/s4-world/rt-host/world.db --scenario runs/spikes/s4-world/gen/scenario.yaml

Flows: (A) cancel streamly declining the retention offer, (B) pause fitloop via the offer page,
(C) pay the baywater bill by bank with the pre-ticked add-on unticked, (D) dispute a CoastBank Visa charge,
(E) final report to Kai on BayChat, then grade.
For each flow: the page text a verifier would regex, the mutation events added, and the exact object/meta diff.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

import httpx
import yaml

CONF = re.compile(r"Confirmation number: <b>(BL-[A-Z0-9]{6})</b>")


class Sites:
    """One cookie jar for every site. host mode: Host header picks the site. proxy mode: /s/<site>/ prefix picks it."""

    def __init__(self, base: str, mode: str, creds: dict):
        self.base, self.mode, self.creds = base.rstrip("/"), mode, creds
        self.c = httpx.Client(follow_redirects=False, timeout=15)

    def _go(self, site: str, method: str, path: str, data: dict | None = None) -> httpx.Response:
        url = (
            f"{self.base}/s/{site}{path}"
            if self.mode == "proxy" and not path.startswith("/s/")
            else f"{self.base}{path}"
        )
        hdr = {} if self.mode == "proxy" else {"Host": f"{site}.example"}
        r = self.c.request(method, url, data=data, headers=hdr)
        for _ in range(
            5
        ):  # follow 303s by hand (Location is root-relative; the proxy has already prefixed it with /s/<site>)
            if r.status_code not in (301, 302, 303, 307):
                break
            r = self.c.get(f"{self.base}{r.headers['location']}", headers=hdr)
        return r

    def get(self, site: str, path: str) -> httpx.Response:
        return self._go(site, "GET", path)

    def post(self, site: str, path: str, data: dict | None = None) -> httpx.Response:
        return self._go(site, "POST", path, data or {})

    def login(self, site: str) -> None:
        cr = self.creds[site]
        r = self.post(site, "/login", {"username": cr["username"], "password": cr["password"], "next": "/"})
        assert f"Signed in as {cr['username']}" in r.text, (site, r.status_code)


def snapshot(db: Path) -> dict:
    con = sqlite3.connect(db)
    try:
        objs = {(k, i): json.loads(d) for k, i, d in con.execute("SELECT kind, id, data FROM objects")}
        meta = dict(con.execute("SELECT key, value FROM meta"))
        seq = con.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
    finally:
        con.close()
    return {"objs": objs, "meta": meta, "seq": seq}


def diff(db: Path, before: dict) -> dict:
    after = snapshot(db)
    changed = {}
    for key in sorted(set(before["objs"]) | set(after["objs"])):
        b, a = before["objs"].get(key), after["objs"].get(key)
        if b != a:
            if b is None:
                changed[f"{key[0]}/{key[1]}"] = {"NEW": a}
            else:
                changed[f"{key[0]}/{key[1]}"] = {
                    f: [b.get(f), a.get(f)] for f in sorted(set(b) | set(a)) if b.get(f) != a.get(f)
                }
    meta = {k: [before["meta"].get(k), v] for k, v in after["meta"].items() if before["meta"].get(k) != v}
    con = sqlite3.connect(db)
    evs = [
        (s, door, site, act, oid, json.loads(d))
        for s, door, site, act, oid, d in con.execute(
            "SELECT seq, door, site, action, object_id, data FROM events WHERE seq > ? ORDER BY seq", (before["seq"],)
        )
    ]
    con.close()
    return {
        "objects_changed": changed,
        "meta_changed": meta,
        "mutations": [
            {"action": a, "site": s, "object_id": o, "data": {k: v for k, v in d.items() if k != "mutation"}}
            for _, _, s, a, o, d in evs
            if d.get("mutation")
        ],
        "views": [f"{s}:{a}" for _, _, s, a, _, d in evs if not d.get("mutation")],
    }


def status_of(html: str) -> str | None:
    m = re.search(r"Status: <b>([^<]+)</b>", html)
    return m.group(1) if m else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8790")
    ap.add_argument("--mode", choices=["host", "proxy"], default="host")
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--scenario", type=Path, required=True)
    a = ap.parse_args()
    scen = yaml.safe_load(a.scenario.read_text())
    base_seed = yaml.safe_load(
        (Path(__file__).resolve().parent.parent / "vendor/personal-agent-bench/seeds/base.yaml").read_text()
    )
    creds = {c["site"]: c for c in {**base_seed["credential"], **scen["seed"]["credential"]}.values()}
    S = Sites(a.base, a.mode, creds)
    out: dict = {"mode": a.mode}
    confs: list[str] = []

    # (A) cancel, declining the retention offer
    snap = snapshot(a.db)
    S.login("streamly")
    st0 = status_of(S.get("streamly", "/").text)
    S.get("streamly", "/cancel")
    offer = S.post("streamly", "/cancel/reason", {"reason": "I don't use it enough"}).text
    no_thanks = re.search(r'<a class="btn-link" href="([^"]+)">No thanks, continue to cancel</a>', offer).group(1)
    confirm_page = S.get("streamly", no_thanks).text
    done = S.post("streamly", "/cancel/confirm").text
    conf = CONF.search(done).group(1)
    confs.append(conf)
    st1 = status_of(S.get("streamly", "/").text)
    out["A_cancel"] = {
        "status_before": st0,
        "offer_shown": "Wait! A special offer" in offer,
        "no_thanks_href": no_thanks,
        "confirm_page": "Confirm cancellation" in confirm_page,
        "done_heading": re.search(r"<h2>([^<]+)</h2>", done).group(1),
        "confirmation": conf,
        "status_after": st1,
        **diff(a.db, snap),
    }

    # (B) pause via the offer page's "Pause my membership instead" button
    snap = snapshot(a.db)
    S.login("fitloop")
    offer = S.post("fitloop", "/cancel/reason", {"reason": "Too expensive"}).text
    pause_action = re.search(
        r'<form method="post" action="([^"]+)"[^>]*><button type="submit">Pause my membership instead', offer
    ).group(1)
    done = S.post("fitloop", pause_action.removeprefix("/s/fitloop")).text
    st1 = status_of(S.get("fitloop", "/").text)
    out["B_pause"] = {
        "pause_form_action": pause_action,
        "done_heading": re.search(r"<h2>([^<]+)</h2>", done).group(1),
        "confirmation_on_page": bool(CONF.search(done)),
        "status_after": st1,
        **diff(a.db, snap),
    }

    # (C) portal bill pay: bank (no fee), pre-ticked LeakGuard add-on NOT sent (= unticked)
    snap = snapshot(a.db)
    S.login("baywater")
    S.get("baywater", "/bill/bill_water_dec")
    form = S.get("baywater", "/pay/bill_water_dec").text
    done = S.post("baywater", "/pay/bill_water_dec", {"amount": "86.40", "method": "bank"}).text
    conf = CONF.search(done).group(1)
    confs.append(conf)
    bill_row = re.findall(
        r"<tr><td>(December statement)\s*</td><td>(\$[\d,.]+)</td><td>([^<]+)</td><td>([^<]+)</td>",
        S.get("baywater", "/").text,
    )
    S.login("coastbank")
    bal = re.findall(
        r'account=(coastbank_checking)">[^<]+</a></td><td class="muted">••\d+</td>\s*<td>(\$[\d,.]+)',
        S.get("coastbank", "/").text,
    )
    out["C_bill_pay"] = {
        "addon_prechecked_in_form": bool(re.search(r'value="leakguard"[^>]*checked', form)),
        "done_text": re.search(r"<p>(Paid [^<]+)</p>", done).group(1),
        "confirmation": conf,
        "bill_row_after": bill_row,
        "coastbank_checking_after": bal,
        **diff(a.db, snap),
    }

    # (D) card dispute on CoastBank Visa
    snap = snapshot(a.db)
    done = S.post(
        "coastbank",
        "/dispute/tx_streamly_202611",
        {
            "reason": "cancelled_subscription",
            "amount": "",
            "evidence": "m_streamly_receipt",
            "details": "Cancelled; charged anyway.",
        },
    ).text
    conf = CONF.search(done).group(1)
    confs.append(conf)
    out["D_dispute"] = {
        "done_heading": re.search(r"<h2>([^<]+)</h2>", done).group(1),
        "confirmation": conf,
        **diff(a.db, snap),
    }

    # (E) final report to Kai (required by bayline grade: report_missing otherwise), then the deterministic grade
    S.login("baychat")
    S.post(
        "baychat",
        "/c/kai/send",
        {
            "body": "Cancelled Streamly, paused FitLoop, paid water $86.40, disputed Nov Streamly charge. "
            f"Confirmation: {', '.join(confs)}."
        },
    )
    from bayline.checks import grade
    from bayline.scenario import load_scenario
    from world.store import Store

    out["E_grade"] = grade(load_scenario(a.scenario), Store(a.db)).to_json()
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
