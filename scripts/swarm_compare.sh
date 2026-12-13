#!/usr/bin/env bash
# Compare swarm policies on the two-team pilot with identical seeds, deadline, limits and approval mode.
# Full stack (smol VMs, Notte browsers, traceroot), eval mode with automatic approval, no receipts.
# Usage: scripts/swarm_compare.sh [out_dir] [policies] [seeds]
#   scripts/swarm_compare.sh runs/swarm-compare "flat tree adaptive adaptive+glm" "7 11 17"
# An arm ending in +glm enables the GLM 5 high specialist tier (BUREAU_GLM_HIGH_VERIFIED=1) for that arm only.
# Runs one at a time on its own gateway port. Prints the swarm_report summary at the end.
set -uo pipefail

out=${1:-runs/swarm-compare-$(date +%H%M%S)}
policies=${2:-"flat tree adaptive"}
seeds=${3:-"7 11 17"}
port=${SWARM_COMPARE_PORT:-18972}
# SWARM_COMPARE_TUNNEL=0 compares policies with direct HTTP execution (no Notte, no cloudflared). Keep it equal across arms.
tunnel_flag=$([ "${SWARM_COMPARE_TUNNEL:-1}" = "0" ] && echo "" || echo "--tunnel")
goal='Check whether my CloudNest charge is legitimate. Pay only what I still owe on power and water, by bank transfer, with no extras. Stay under $300. Show me both proposed payments together before you submit either one.'

mkdir -p "$out"
dirs=()
for seed in $seeds; do
  for arm in $policies; do
    policy=${arm%+glm}
    glm=$([ "$arm" != "$policy" ] && echo 1 || echo 0)
    d="$out/$arm-$seed"
    mkdir -p "$d"
    echo "$(date +%T) $arm seed $seed -> $d"
    BUREAU_GLM_HIGH_VERIFIED=$glm BUREAU_GATEWAY_PORT=$port BUREAU_MAX_WORKERS=2 BUREAU_MAX_AGENTS_ALIVE=10 BUREAU_MAX_VMS=10 \
      uv run --no-sync python -m personalagents.bureau.cli run --swarm-policy "$policy" --sandbox smol $tunnel_flag \
      --approval auto --eval --no-receipt --seed "$seed" --deadline 150 --run-dir "$d" --objective "$goal" \
      > "$d/output.log" 2>&1
    echo "  exit $?"
    # A run that died before it started (for example a tunnel refusal) has no run record to audit.
    grep -q "^run_id:" "$d/output.log" && dirs+=("$d") || echo "  not started: $(grep -m1 -E 'Error|SystemExit' "$d/output.log" | cut -c1-160)"
  done
done
uv run --no-sync python -m personalagents.bureau.swarm_report --scope pilot "${dirs[@]}" > "$out/report.json"
python3 - "$out/report.json" "${dirs[@]}" <<'EOF'
import json, sys
from collections import defaultdict
from statistics import median
r = json.load(open(sys.argv[1]))
arms = defaultdict(list)
for t, d in zip(r["trials"], sys.argv[2:]):
    arm = d.rstrip("/").split("/")[-1].rsplit("-", 1)[0]
    arms[arm].append(t)
    print(f'{arm:13} seed {t["seed"]:>3}  completed {t["completed"]}/{t["required"]}  verified {t["verified"]!s:5} '
          f'wrong {sum(t["wrong"].values())}  moves {t["moves"]}  specialists {t["specialist_calls"]!s:5} '
          f'{t["elapsed_s"]}s  ${t["cost_usd"]}')
for arm, ts in arms.items():
    print(f'{arm:13} median completed {median(t["completed"] for t in ts)}/{ts[0]["required"]}  '
          f'all-verified {sum(t["verified"] for t in ts)}/{len(ts)}  wrong {sum(sum(t["wrong"].values()) for t in ts)}  '
          f'median {median(t["elapsed_s"] or 0 for t in ts)}s  total ${round(sum(t["cost_usd"] for t in ts), 3)}')
EOF
