"""S4 spike, step 1: probe the traceroot-harbor hosted_world_proxy (path-prefix proxy over a Bayline world).

Start the proxy first (bench venv, task pay-rent):
  PYTHONDONTWRITEBYTECODE=1 vendor/personal-agent-bench/.venv/bin/python \
    <traceroot-harbor>/examples/bayline-pay-rent/hosted_world_proxy.py \
    --bench-dir vendor/personal-agent-bench --task pay-rent --port 8788

Then: vendor/personal-agent-bench/.venv/bin/python scripts/spike_world_proxy.py [--base http://127.0.0.1:8788]
Credentials come from the bench seed (seeds/base.yaml `credential:` + the scenario overlay), never from .env.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import httpx
import yaml

BENCH = Path(__file__).resolve().parent.parent / "vendor" / "personal-agent-bench"


def seed_credentials(task: str) -> dict[str, dict]:
    """credential objects = deep-merge(base.yaml, scenario.seed) -> {site: {username, password}}."""
    base = yaml.safe_load((BENCH / "seeds" / "base.yaml").read_text()) or {}
    scen = yaml.safe_load((BENCH / "scenarios" / f"{task}.yaml").read_text()) or {}
    creds = {**(base.get("credential") or {}), **((scen.get("seed") or {}).get("credential") or {})}
    return {c["site"]: c for c in creds.values()}


def show(label: str, r: httpx.Response, body_chars: int = 0) -> None:
    hdrs = {k: v for k, v in r.headers.items() if k.lower() in ("location", "set-cookie", "content-type")}
    print(f"\n### {label}\n{r.request.method} {r.request.url} -> {r.status_code} {json.dumps(hdrs)}")
    if body_chars:
        print(r.text[:body_chars])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8788")
    ap.add_argument("--task", default="pay-rent")
    a = ap.parse_args()
    creds = seed_credentials(a.task)
    c = httpx.Client(base_url=a.base, follow_redirects=False, timeout=15)

    r = c.get("/")
    show("index", r)
    idx = r.json()
    print("sites:", sorted(idx["sites"]), "\nmcp:", sorted(idx["mcp"]), "\ngrade_url:", idx["grade_url"])
    show("health", c.get("/__health"), 400)

    # Unauthenticated page -> 303 to /login; the proxy rewrites Location into the /s/<site>/ prefix.
    show("bayrent / (no cookie)", c.get("/s/bayrent/"))
    show("bayrent /bill/rent_dec (no cookie)", c.get("/s/bayrent/bill/rent_dec"))
    r = c.get("/s/bayrent/login", params={"next": "/bill/rent_dec"})
    show("bayrent login form", r)
    print(
        "form action:",
        re.findall(r'<form[^>]*action="([^"]+)"', r.text),
        "| next value:",
        re.findall(r'name="next" value="([^"]*)"', r.text),
    )

    # Wrong password -> 401, no cookie.
    show(
        "bayrent login (bad password)",
        c.post("/s/bayrent/login", data={"username": creds["bayrent"]["username"], "password": "nope", "next": "/"}),
    )

    # Good login -> 303 + Set-Cookie bl_bayrent=<token>; Path=/ on the proxy's host.
    r = c.post(
        "/s/bayrent/login",
        data={
            "username": creds["bayrent"]["username"],
            "password": creds["bayrent"]["password"],
            "next": "/bill/rent_dec",
        },
    )
    show("bayrent login (seed creds, next=/bill/rent_dec)", r)
    print("cookie jar now:", {ck.name: {"domain": ck.domain, "path": ck.path} for ck in c.cookies.jar})

    r = c.get(r.headers["location"])
    show("follow Location", r)
    m = re.search(r"Charge: <b>([^<]+)</b>.*?Status: ([^<]+)</p>", r.text, re.S)
    print("bill page ->", m.groups() if m else None)
    print("hrefs (rewritten into prefix):", sorted(set(re.findall(r'href="([^"]+)"', r.text)))[:10])

    r = c.get("/s/bayrent/")
    show("bayrent account (cookie)", r)
    print("rows:", re.findall(r"<tr><td>([^<]+)</td><td>(\$[\d,.]+)</td><td>([^<]+)</td><td>([^<]+)</td>", r.text))

    # Cookies are per-site (bl_<site>) and all Path=/ on one host, so a second site needs its own login.
    show("baychat / with only bayrent cookie", c.get("/s/baychat/"))
    c.post(
        "/s/baychat/login",
        data={"username": creds["baychat"]["username"], "password": creds["baychat"]["password"], "next": "/"},
    )
    r = c.get("/s/baychat/c/unknown_num")
    show("baychat thread (absolute *.example URLs in text get rewritten)", r)
    print("links in body:", re.findall(r"https?://\S+?(?= |<)", r.text)[:5])

    # Unknown site and MCP path.
    show("unknown site", c.get("/s/nosuchsite/"), 60)

    g = c.get("/__grade")
    show("grade", g, 600)


if __name__ == "__main__":
    main()
