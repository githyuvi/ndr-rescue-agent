#!/usr/bin/env bash
# up.sh — bring up one local stress run: fresh database, fake TMS, the app pointed at it, the TMS
# actors and the customer crowd.
#
#   up.sh [--web-port 8010] [--tms-port 8099] [--error-rate 0.05] [--lost-rate 0.02]
#         [--create-per-min 500] [--max-new 16000] [--batch 40] [--update-per-min 6]
#         [--reminder 2m] [--handover 3m] [--answer-share 0.6] [--late-share 0.2] [--sonnet-share 0.02]
#         [--db ndr_stress] [--no-actors] [--no-crowd]
#
# --db: the database to create (dropped first if it exists); give another name to keep the last run's.
# --reminder / --handover: the app's no-reply waits for this run only (12h each in .env by default),
# so silent customers get their reminder and go to ops within minutes.
# Local only. Nothing in .env changes: the app gets its TMS, key, database and port from the
# environment, which it reads before .env. The LLM key and PII key still come from .env, so the
# customer chats use the real (billed) model, with no spend cap (SD-51).
# Prints the run folder on its last line. Stop everything with down.sh <run folder>.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/scripts/common.sh"   # cd "$ROOT"
BIN="$ROOT/.claude/skills/stress-test-with-fake-tms-simulation/bin"
PY="$ROOT/.venv/bin/python"

web_port=8010 tms_port=8099 error_rate=0.05 lost_rate=0.02
create=500 max_new=16000 batch=40 updates=6 reminder=2m handover=3m actors=1 crowd=1
answer=0.6 late=0.2 sonnet=0.02 db=ndr_stress
while [ $# -gt 0 ]; do case "$1" in
  --web-port) web_port="$2"; shift 2;;   --tms-port) tms_port="$2"; shift 2;;
  --error-rate) error_rate="$2"; shift 2;; --lost-rate) lost_rate="$2"; shift 2;;
  --create-per-min) create="$2"; shift 2;; --batch) batch="$2"; shift 2;;
  --update-per-min) updates="$2"; shift 2;; --max-new) max_new="$2"; shift 2;;
  --reminder) reminder="$2"; shift 2;;     --handover) handover="$2"; shift 2;;
  --answer-share) answer="$2"; shift 2;;   --late-share) late="$2"; shift 2;;
  --sonnet-share) sonnet="$2"; shift 2;;  --db) db="$2"; shift 2;;
  --no-actors) actors=0; shift;;           --no-crowd) crowd=0; shift;;
  *) die "unknown option $1";;
esac; done

[[ "$db" =~ ^ndr_stress[a-z0-9_]*$ ]] || die "--db must start with ndr_stress (it is dropped and recreated)"
[ -x "$PY" ] || die "run scripts/setup.sh first"
[ -f "$ROOT/local/ndr_events.jsonl" ] || die "local/ndr_events.jsonl is missing (client data, not in git)"
for port in "$web_port" "$tms_port"; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then die "port $port is in use"; fi
done

RUN="$ROOT/.stress-test/runs/sim-$(date -u +%FT%H%M%S)"
mkdir -p "$RUN"/{board,traffic,cookies,findings,registry,tms,app/run,app/logs}
: >"$RUN/registry/phones.txt"
# A fake tenant key for this run only (demo-only, never a real credential).
printf 'sim-stress-demo-only-%s\n' "$(python3 -c 'import secrets;print(secrets.token_hex(12))')" >"$RUN/tms/key"
chmod 600 "$RUN/tms/key"
web="http://127.0.0.1:$web_port" tms="http://127.0.0.1:$tms_port"
seconds() { "$PY" -c 'import sys; from app.config import parse_duration; print(int(parse_duration(sys.argv[1]).total_seconds()))' "$1"; }
reminder_s="$(seconds "$reminder")" || die "bad --reminder $reminder"
handover_s="$(seconds "$handover")" || die "bad --handover $handover"
printf '{"target":"%s","tms_url":"%s","status":"starting","started":"%s","reminder_s":%s,"handover_s":%s}\n' \
  "$web" "$tms" "$(date -u +%FT%TZ)" "$reminder_s" "$handover_s" >"$RUN/run.json"

# Fresh database: the app starts knowing nothing, so it first-loads the 2,000 open NDRs.
require_pg; cluster_exists || die "no database cluster, run scripts/setup.sh first"; start_cluster
pg_query "drop database if exists $db with (force)" >/dev/null
pg_query "create database $db" >/dev/null

export APP_ENV=development WEB_HOST=127.0.0.1 WEB_PORT="$web_port"
export DATABASE_URL="postgresql://$PG_USER@localhost:$PG_PORT/$db"
export TMS_BASE_URL="$tms" TMS_API_KEY="$(cat "$RUN/tms/key")"
export EVAL_HOOKS_ENABLED=false NO_REPLY_REMINDER_DELAY="$reminder" NO_REPLY_HANDOVER_DELAY="$handover"
export NDR_RUN_DIR="$RUN/app/run" NDR_LOG_DIR="$RUN/app/logs" NDR_SKIP_FRONTEND=1
"$PY" -m app.cli migrate >/dev/null
"$PY" -m app.cli seed-brands >/dev/null
"$PY" -m app.cli seed-demo-users >/dev/null
echo "database: $db, fresh"

nohup "$PY" "$BIN/sim_tms.py" --run "$RUN" --port "$tms_port" --error-rate "$error_rate" \
  --lost-rate "$lost_rate" >>"$RUN/tms/sim_tms.log" 2>&1 &
echo $! >"$RUN/tms/sim_tms.pid"
for _ in $(seq 1 60); do
  curl -sf -o /dev/null -H "Authorization: Bearer $TMS_API_KEY" "$tms/_sim/stats" && break; sleep 1
done
curl -sf -o /dev/null -H "Authorization: Bearer $TMS_API_KEY" "$tms/_sim/stats" || die "fake TMS did not start, see $RUN/tms/sim_tms.log"
echo "fake TMS: $tms ($(tail -1 "$RUN/tms/sim_tms.log"))"

"$ROOT/scripts/server.sh" start >/dev/null
for _ in $(seq 1 60); do curl -sf -o /dev/null "$web/healthz" && break; sleep 1; done
curl -sf -o /dev/null "$web/healthz" || die "the app did not start, see $RUN/app/logs/"
echo "app: $web (console $web/console, chat $web/chat)"

sed -i '' 's/"status":"starting"/"status":"running"/' "$RUN/run.json"
if [ "$actors" = 1 ]; then
  nohup "$PY" "$BIN/tms_actors.py" --run "$RUN" --create-per-min "$create" --batch "$batch" \
    --max-new "$max_new" --update-per-min "$updates" >>"$RUN/tms/actors.log" 2>&1 &
  echo $! >"$RUN/tms/actors.pid"
  echo "TMS actors: ~$create new NDRs/min up to $max_new (batches up to $batch), ~$updates TMS updates/min"
fi
if [ "$crowd" = 1 ]; then
  mkdir -p "$RUN/crowd"; : >"$RUN/registry/sonnet-claimed.txt"
  nohup "$PY" "$BIN/customer_crowd.py" --run "$RUN" --answer-share "$answer" --late-share "$late" \
    --sonnet-share "$sonnet" >>"$RUN/crowd/crowd.log" 2>&1 &
  echo $! >"$RUN/tms/customer_crowd.pid"
  echo "customer crowd: $answer answer, $late late, rest silent; $sonnet of answering ones queued for the Sonnet agent"
fi
echo "no-reply waits: reminder $reminder, handover $handover"
echo "$RUN"
