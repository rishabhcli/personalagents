#!/usr/bin/env bash
# Start one long-lived cloudflared quick tunnel for every Notte browser run, so runs stop opening their own.
# trycloudflare answers 429 once an IP has opened many quick tunnels (13 Dec), which kills runs at startup.
#
#   scripts/tunnel.sh            # start (or reuse) the tunnel and write runs/tunnel.env
#   source runs/tunnel.env       # then `bureau run --tunnel/--bill`, evals and swarm_compare reuse it
#   scripts/tunnel.sh stop
#
# The tunnel forwards only BUREAU_PORTAL_PORT, the browser-only listener each run binds while it is active
# (capability paths, no operator routes). One run at a time can use the port. Never publish the URL.
set -uo pipefail

port=${BUREAU_PORTAL_PORT:-18777}
dir=runs
pidf=$dir/tunnel.pid
envf=$dir/tunnel.env
logf=$dir/tunnel.log
mkdir -p "$dir"

if [ "${1:-}" = "stop" ]; then
  [ -f "$pidf" ] && kill "$(cat "$pidf")" 2>/dev/null
  rm -f "$pidf" "$envf"
  echo "tunnel stopped"
  exit 0
fi

if [ -f "$pidf" ] && kill -0 "$(cat "$pidf")" 2>/dev/null && [ -f "$envf" ]; then
  echo "tunnel already running (pid $(cat "$pidf")); source $envf"
  exit 0
fi

nohup cloudflared tunnel --url "http://127.0.0.1:$port" --no-autoupdate > "$logf" 2>&1 &
echo $! > "$pidf"
for _ in $(seq 1 30); do
  url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$logf" | grep -v '^https://api\.' | head -1)
  if [ -n "$url" ]; then
    printf 'export BUREAU_PORTAL_PORT=%s\nexport BUREAU_PUBLIC_BASE_URL=%s\n' "$port" "$url" > "$envf"
    echo "tunnel up on port $port (pid $(cat "$pidf")); source $envf"
    exit 0
  fi
  if grep -q "status 429" "$logf"; then
    kill "$(cat "$pidf")" 2>/dev/null
    rm -f "$pidf"
    echo "cloudflare refused a new quick tunnel (429, rate limited). Retry in a few minutes." >&2
    exit 1
  fi
  sleep 1
done
kill "$(cat "$pidf")" 2>/dev/null
rm -f "$pidf"
echo "no tunnel URL after 30 s; see $logf" >&2
exit 1
