#!/usr/bin/env bash
# guard.sh — PreToolUse hook that keeps the stress-test subagents black-box (SD-52).
# Reads the hook JSON on stdin; exits 0 to allow, 2 to block (stderr shown to the model).
#
# Rules:
#   Bash    : only api.sh, board.sh, sleep, date, echo, cat of files under the run dir.
#   Read    : only paths under the run dir (.stress-test/runs/<run>/).
#   Write   : only paths under the run dir.
# Anything else is blocked, so the team cannot read the codebase, run git/grep, or
# reach the repo. The allowlist is matched on the resolved command, not on trust.
set -euo pipefail

payload="$(cat)"
tool="$(printf '%s' "$payload" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("tool_name",""))' 2>/dev/null || echo "")"
RUN_RE='\.stress-test/runs/'

field() { printf '%s' "$payload" | python3 -c "import json,sys;d=json.load(sys.stdin).get('tool_input',{});print(d.get('$1',''))" 2>/dev/null || echo ""; }

block() { echo "stress-test guard: $1" >&2; exit 2; }

case "$tool" in
  Bash)
    cmd="$(field command)"
    # Allow only commands whose every segment is an allowed program.
    # Split on ; && || | and check each leading token. No pipe-to-while, so a block
    # reliably reaches the `block` call below (exit 2) instead of aborting under set -e.
    segs="$(printf '%s' "$cmd" | tr ';|&' '\n')"
    while IFS= read -r seg; do
      seg="$(printf '%s' "$seg" | sed -E 's/^[[:space:]]+//')"
      [ -z "$seg" ] && continue
      prog="$(printf '%s' "$seg" | awk '{print $1}')"
      case "$prog" in
        *api.sh|*board.sh|sleep|date|echo|true|:) ;;
        cat|head|tail|sed|ls|mkdir|wc)
          printf '%s' "$seg" | grep -q "$RUN_RE" \
            || block "file command '$prog' must stay under the run dir" ;;
        *) block "command '$prog' not on the allowlist (only api.sh, board.sh, sleep, date, and file tools scoped to the run dir)";;
      esac
    done <<EOF
$segs
EOF
    ;;
  Read|Write|Edit|NotebookEdit)
    p="$(field file_path)"; [ -z "$p" ] && p="$(field path)"
    printf '%s' "$p" | grep -q "$RUN_RE" || block "path '$p' is outside the run dir; the team may only read/write under .stress-test/runs/<run>/"
    ;;
  Grep|Glob|Agent|Task)
    block "$tool is not available to the stress-test team (black-box, SD-52)"
    ;;
  *) : ;;  # unknown/other tools: let the tool allowlist in frontmatter decide
esac
exit 0
