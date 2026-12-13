"""S4 spike: serve a (generated) Bayline scenario over HTTP on 127.0.0.1, fresh DB each start.

  PYTHONDONTWRITEBYTECODE=1 vendor/personal-agent-bench/.venv/bin/python scripts/spike_world_serve.py \
      --scenario runs/spikes/s4-world/gen/scenario.yaml --db runs/spikes/s4-world/rt-host/world.db \
      --port 8790 --mode host

--mode host : raw world.app HostDispatch; pick the site with the Host header (Host: streamly.example).
--mode proxy: the same world wrapped in traceroot-harbor's HostedWorldProxy (/s/<site>/..., /__grade, /__reset),
              which normally
              only loads bench tasks by name, so we build it around our app without running its __init__.
"""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import uvicorn
from world.app import DEFAULT_BASE_SEED, create_app

PROXY = Path(
    "/Users/m5-max/Documents/Personal-Agents-Hackathon-2026-12-13/raw/repos/traceroot-harbor/examples/bayline-pay-rent/hosted_world_proxy.py"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", type=Path, required=True)
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--mode", choices=["host", "proxy"], default="host")
    a = ap.parse_args()
    a.db.parent.mkdir(parents=True, exist_ok=True)
    for p in a.db.parent.glob(a.db.name + "*"):
        p.unlink()
    app = create_app(a.scenario, a.db)  # load_seed(base.yaml + scenario.seed) into a fresh SQLite, mount every site
    if a.mode == "proxy":
        from bayline.checks import grade
        from bayline.scenario import load_scenario

        spec = importlib.util.spec_from_file_location("hosted_world_proxy", PROXY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        px = mod.HostedWorldProxy.__new__(mod.HostedWorldProxy)
        scen = load_scenario(a.scenario)
        px.world_app, px.task_id, px.scenario, px._grade = app, scen.id, scen, grade
        px.fixed_public_base, px.public_base_file = None, None
        px.scenario_path, px.base_seed_path = a.scenario.resolve(), DEFAULT_BASE_SEED
        app = px
    print(f"serving {a.scenario} ({a.mode}) on http://127.0.0.1:{a.port} db={a.db}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
