#!/bin/sh
# Verify the iMessage-to-execution flow end to end:
# 1) Phone-shaped approval, relay, objective, and service integration tests (YES/NO, stale/spoofed/replay guards).
# 2) Live rehearsal: Photon message -> smol VM swarm -> coded YES -> Notte browser submit & reread -> truth grade.
set -eu

cd "$(dirname "$0")/.."
uv run --no-sync pytest tests/bureau/test_imessage_flow.py -q -p no:cacheprovider
uv run --no-sync python scripts/rehearse_imessage.py
