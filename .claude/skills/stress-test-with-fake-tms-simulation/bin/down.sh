#!/usr/bin/env bash
# down.sh <run folder> — kill switch for a local stress run, then stop the actors, the app and the fake TMS.
# The run's database (ndr_stress, or up.sh --db) is kept for inspection; the next up.sh with
# the same name replaces it.
set -euo pipefail
RUN="$(cd "${1:?run folder}" && pwd)"
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/scripts/common.sh"
case "$RUN" in "$ROOT"/.stress-test/runs/sim-*) ;; *) die "not a simulation run folder: $RUN";; esac

# Kill switch first: api.sh, tms.sh, the actors and the crowd refuse to go on from here.
sed -i '' -E 's/"status":"[a-z]+"/"status":"stopped"/' "$RUN/run.json"
for name in customer_crowd actors sim_tms; do
  pid_file="$RUN/tms/$name.pid"
  [ -f "$pid_file" ] || continue
  pid="$(cat "$pid_file")"
  if ps -p "$pid" -o command= 2>/dev/null | grep -q "$name.py"; then kill "$pid"; echo "$name: stopped"; fi
  rm -f "$pid_file"
done
NDR_RUN_DIR="$RUN/app/run" NDR_LOG_DIR="$RUN/app/logs" "$ROOT/scripts/server.sh" stop
