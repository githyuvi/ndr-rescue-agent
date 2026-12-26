#!/usr/bin/env bash
# api.sh — the ONLY way the stress-test team reaches the target system.
#
# Usage:  api.sh <agent-id> <METHOD> <path> [json-body] [if-match]
#   agent-id : lead | ops-lead | desk-1 | customer-3 | ...  (used for cookie jar + traffic log)
#   METHOD   : GET POST PUT DELETE PATCH
#   path     : must start with "/"  (e.g. /api/chat/login)
#   json-body: optional raw JSON string sent as the request body ("" for none)
#   if-match : optional version number, sent as the If-Match header (e.g. takeover)
#
# Every request and response is appended to traffic/<agent-id>.jsonl as evidence.
# Invariants that hold whatever a model does (SD-51):
#   * refuses any host but the run's target (run.json .target)
#   * refuses ALL calls once the run is stopped (run.json .status == "stopped") — the kill switch
# There is deliberately no rate limit and no spend cap (SD-51).
set -euo pipefail

RUN_DIR="${STRESS_RUN_DIR:?set STRESS_RUN_DIR to the run folder}"
RUN_JSON="$RUN_DIR/run.json"
[ -f "$RUN_JSON" ] || { echo '{"error":"no run.json"}' >&2; exit 2; }

agent="${1:?agent-id}"; method="${2:?METHOD}"; path="${3:?path}"; body="${4-}"; if_match="${5-}"

case "$path" in /*) ;; *) echo '{"error":"path must start with /"}' >&2; exit 2;; esac

# Kill switch.
status="$(sed -n 's/.*"status"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$RUN_JSON" | head -1)"
if [ "$status" = "stopped" ]; then
  echo '{"error":"run stopped — kill switch active"}' >&2; exit 3
fi

target="$(sed -n 's/.*"target"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$RUN_JSON" | head -1)"
[ -n "$target" ] || { echo '{"error":"no target in run.json"}' >&2; exit 2; }
target="${target%/}"

# Origin the console APIs require = scheme://host[:port] of the target.
origin="$(printf '%s' "$target" | sed -E 's#^(https?://[^/]+).*#\1#')"

jar_dir="$RUN_DIR/cookies"; mkdir -p "$jar_dir"
jar="$jar_dir/$agent.txt"
traffic_dir="$RUN_DIR/traffic"; mkdir -p "$traffic_dir"
log="$traffic_dir/$agent.jsonl"

url="$target$path"
tmp_hdr="$(mktemp)"; tmp_body="$(mktemp)"
trap 'rm -f "$tmp_hdr" "$tmp_body"' EXIT

curl_args=(-sS -o "$tmp_body" -D "$tmp_hdr" -X "$method"
  -b "$jar" -c "$jar"
  -H "Origin: $origin"
  --max-time 30)
if [ -n "$body" ]; then
  curl_args+=(-H "Content-Type: application/json" --data-raw "$body")
fi

if [ -n "$if_match" ]; then
  curl_args+=(-H "If-Match: ${if_match//[$'\r\n']/}")
fi

start="$(date +%s.%N)"
code="$(curl "${curl_args[@]}" -w '%{http_code}' "$url" 2>>"$traffic_dir/$agent.err" || echo "000")"
end="$(date +%s.%N)"
ms="$(awk -v a="$start" -v b="$end" 'BEGIN{printf "%.0f",(b-a)*1000}')"

resp_body="$(cat "$tmp_body")"
# One JSONL evidence line. Use jq if present for safe escaping; else a best-effort fallback.
if command -v jq >/dev/null 2>&1; then
  jq -cn --arg at "$(date -u +%FT%TZ)" --arg agent "$agent" --arg m "$method" \
        --arg p "$path" --arg reqb "$body" --arg code "$code" --arg ms "$ms" \
        --rawfile rb "$tmp_body" \
        '{at:$at,agent:$agent,method:$m,path:$p,req_body:$reqb,status:($code|tonumber),ms:($ms|tonumber),resp_body:$rb}' \
        >> "$log"
else
  printf '{"at":"%s","agent":"%s","method":"%s","path":"%s","status":%s,"ms":%s}\n' \
    "$(date -u +%FT%TZ)" "$agent" "$method" "$path" "$code" "$ms" >> "$log"
fi

# Print to the model: status line + body, so it can reason without re-reading the log.
echo "HTTP $code  ${ms}ms  $method $path"
echo "$resp_body"
