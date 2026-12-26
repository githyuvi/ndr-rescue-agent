#!/usr/bin/env bash
# board.sh — the shared message board for the stress-test team.
# One JSON file per message under <run>/board/. Writers never touch the same
# file (name carries nanosecond + author), so no locks are needed. Names sort
# in time order.
#
# Post:   board.sh post  <from> <to> <type> [ref] <<<'{"json":"body"}'
#         board.sh post  <from> <to> <type> [ref] --text "plain text body"
# Read:   board.sh read  --to <me|all> [--since <iso-or-file>] [--type <t>]
# Wait:   board.sh wait  --to <me|all> [--type <t>] [--timeout <sec>]
#
#   type : directive | status | discovery | finding | question | ack
#   to   : lead | all | <agent-id>   (read with --to X returns X-addressed and all-addressed)
set -euo pipefail

RUN_DIR="${STRESS_RUN_DIR:?set STRESS_RUN_DIR to the run folder}"
BOARD="$RUN_DIR/board"; mkdir -p "$BOARD"
cmd="${1:?post|read|wait}"; shift

usage_post() {
  echo "board.sh post: $1" >&2
  echo "usage: board.sh post <from> <to> <type> [ref] --text \"message\"" >&2
  echo "       board.sh post <from> <to> <type> [ref] < body.json" >&2
  exit 2
}

# Read the body from stdin, but give up if nothing arrives, so a post with no body
# fails instead of waiting forever.
read_stdin() {
  python3 -c 'import select,shutil,sys
if sys.stdin.isatty() or not select.select([sys.stdin], [], [], 5)[0]: sys.exit(1)
shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)'
}

json_escape() { python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))'; }

case "$cmd" in
  post)
    from="${1:?from}"; to="${2:?to}"; type="${3:?type}"; shift 3
    ref=""
    # Optional ref: a non-empty token that is not the --text flag. An empty "" is a
    # placeholder for "no ref" and is consumed.
    if [ "${1-}" = "" ] && [ "$#" -gt 0 ]; then shift; fi
    if [ "${1-}" != "" ] && [ "${1-}" != "--text" ]; then ref="$1"; shift; fi
    # A message passed as a plain argument lands here as the ref.
    case "$ref" in *[!A-Za-z0-9._-]*) usage_post "the message needs --text or stdin";; esac
    if [ "${1-}" = "--text" ]; then
      [ "$#" -eq 2 ] || usage_post "--text takes exactly one quoted message"
      body="$(printf '%s' "$2" | json_escape)"
    else
      [ "$#" -eq 0 ] || usage_post "unexpected argument: $1"
      raw="$(read_stdin)" || usage_post "no message: nothing arrived on stdin"
      [ -n "$raw" ] || raw='{}'; body="$raw"
    fi
    ns="$(python3 -c 'import time;print(time.time_ns())')"
    f="$BOARD/${ns}-${from}-${type}.json"
    printf '{"from":"%s","to":"%s","type":"%s","ref":"%s","at":"%s","body":%s}\n' \
      "$from" "$to" "$type" "$ref" "$(date -u +%FT%TZ)" "$body" > "$f.tmp"
    mv "$f.tmp" "$f"
    echo "$f"
    ;;

  read|wait)
    to="all"; since=""; type=""; timeout=0
    while [ $# -gt 0 ]; do case "$1" in
      --to) to="$2"; shift 2;;
      --since) since="$2"; shift 2;;
      --type) type="$2"; shift 2;;
      --timeout) timeout="$2"; shift 2;;
      *) shift;;
    esac; done

    emit() {
      local printed=0
      for f in $(ls -1 "$BOARD"/*.json 2>/dev/null | sort); do
        [ -f "$f" ] || continue
        if [ -n "$since" ] && [ "$f" "<" "$BOARD/$(basename "$since")" ] 2>/dev/null; then :; fi
        # Cursor: skip files whose name sorts <= the --since file name.
        if [ -n "$since" ]; then
          base="$(basename "$f")"; cur="$(basename "$since")"
          [ "$base" \> "$cur" ] || continue
        fi
        if [ -n "$type" ]; then grep -q "\"type\":\"$type\"" "$f" || continue; fi
        grep -q "\"to\":\"$to\"" "$f" || grep -q '"to":"all"' "$f" || continue
        cat "$f"; echo; printed=$((printed+1))
      done
      return $printed
    }

    if [ "$cmd" = "read" ]; then emit || true; exit 0; fi

    # wait: poll until something matches or timeout.
    waited=0
    while :; do
      out="$(emit || true)"
      if [ -n "$out" ]; then printf '%s\n' "$out"; exit 0; fi
      [ "$timeout" -gt 0 ] && [ "$waited" -ge "$timeout" ] && exit 0
      sleep 2; waited=$((waited+2))
    done
    ;;
  *) echo "unknown command: $cmd" >&2; exit 2;;
esac
