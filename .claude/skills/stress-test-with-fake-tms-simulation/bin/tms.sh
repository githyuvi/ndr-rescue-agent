#!/usr/bin/env bash
# tms.sh — how people inside the TMS company reach the fake TMS of a stress run, with our tenant key.
#
# Usage:  tms.sh <agent-id> <METHOD> <path> [json-body]
#   path : /_sim/... (TMS-internal controls) or /v1/... (the sandbox API, rate-limited like the app's calls)
#
# Invariants, like api.sh: only the run's TMS (run.json .tms_url); nothing once run.json .status is
# "stopped"; every request and response appended to traffic/<agent-id>.jsonl. The key is read from
# tms/key in the run dir and never printed.
set -euo pipefail

RUN_DIR="${STRESS_RUN_DIR:?set STRESS_RUN_DIR to the run folder}"
RUN_JSON="$RUN_DIR/run.json"
[ -f "$RUN_JSON" ] || { echo '{"error":"no run.json"}' >&2; exit 2; }
agent="${1:?agent-id}"; method="${2:?METHOD}"; path="${3:?path}"; body="${4-}"
case "$agent" in *[!A-Za-z0-9_-]*) echo '{"error":"bad agent id"}' >&2; exit 2;; esac
case "$path" in /_sim/*|/v1/*) ;; *) echo '{"error":"path must start with /_sim/ or /v1/"}' >&2; exit 2;; esac

field() { sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" "$RUN_JSON" | head -1; }
[ "$(field status)" = "stopped" ] && { echo '{"error":"run stopped — kill switch active"}' >&2; exit 3; }
tms="$(field tms_url)"; tms="${tms%/}"
case "$tms" in http://127.0.0.1:*|http://localhost:*) ;; *) echo '{"error":"tms_url must be local"}' >&2; exit 2;; esac
key="$(cat "$RUN_DIR/tms/key")"

mkdir -p "$RUN_DIR/traffic"; log="$RUN_DIR/traffic/$agent.jsonl"
tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
args=(-sS -o "$tmp" -X "$method" --max-time 30 -H "Authorization: Bearer $key" -H "X-Sim-Actor: $agent")
[ -n "$body" ] && args+=(-H "Content-Type: application/json" --data-raw "$body")

now() { python3 -c "import time;print(time.time())"; }
start="$(now)"
code="$(curl "${args[@]}" -w '%{http_code}' "$tms$path" 2>>"$RUN_DIR/traffic/$agent.err" || echo 000)"
ms="$(awk -v a="$start" -v b="$(now)" 'BEGIN{printf "%.0f",(b-a)*1000}')"
jq -cn --arg at "$(date -u +%FT%TZ)" --arg agent "$agent" --arg m "$method" --arg p "$path" \
  --arg reqb "$body" --arg code "$code" --arg ms "$ms" --rawfile rb "$tmp" \
  '{at:$at,agent:$agent,side:"tms",method:$m,path:$p,req_body:$reqb,status:($code|tonumber),ms:($ms|tonumber),resp_body:$rb}' >>"$log"
echo "HTTP $code  ${ms}ms  $method $path"
cat "$tmp"; echo
