#!/usr/bin/env bash
# Compare swarm policies on the two-team pilot with identical seeds, deadline, limits and approval mode.
# Full stack (smol VMs, Notte browsers, traceroot), eval mode with automatic approval, no receipts.
# Usage: scripts/swarm_compare.sh [out_dir] [policies] [seeds]
#   scripts/swarm_compare.sh runs/swarm-compare "flat tree adaptive" "7 11 17"
# Runs one at a time on its own gateway port. Prints the swarm_report summary at the end.
set -uo pipefail

out=${1:-runs/swarm-compare-$(date +%H%M%S)}
policies=${2:-"flat tree adaptive"}
seeds=${3:-"7 11 17"}
port=${SWARM_COMPARE_PORT:-18972}
goal='Check whether my CloudNest charge is legitimate. Pay only what I still owe on power and water, by bank transfer, with no extras. Stay under $300. Show me both proposed payments together before you submit either one.'

mkdir -p "$out"
dirs=()
for seed in $seeds; do
  for policy in $policies; do
    d="$out/$policy-$seed"
    mkdir -p "$d"
    echo "$(date +%T) $policy seed $seed -> $d"
    BUREAU_GATEWAY_PORT=$port BUREAU_MAX_WORKERS=2 BUREAU_MAX_AGENTS_ALIVE=10 BUREAU_MAX_VMS=10 \
      uv run --no-sync python -m personalagents.bureau.cli run --swarm-policy "$policy" --sandbox smol --tunnel \
      --approval auto --eval --no-receipt --seed "$seed" --deadline 150 --run-dir "$d" --objective "$goal" \
      > "$d/output.log" 2>&1
    echo "  exit $?"
    dirs+=("$d")
  done
done
uv run --no-sync python -m personalagents.bureau.swarm_report --scope pilot "${dirs[@]}" > "$out/report.json"
python3 - "$out/report.json" <<'EOF'
import json, sys
r = json.load(open(sys.argv[1]))
for t in r["trials"]:
    print(f'{t["policy"]:9} seed {t["seed"]:>3}  completed {t["completed"]}/{t["required"]}  verified {t["verified"]!s:5} '
          f'wrong {sum(t["wrong"].values())}  moves {t["moves"]}  {t["elapsed_s"]}s  ${t["cost_usd"]}')
print(json.dumps(r["summary"], indent=2))
EOF
