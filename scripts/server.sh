#!/usr/bin/env bash
# Start, stop or show the web and worker processes.
#   scripts/server.sh start|stop|restart|status [web|worker]
#   scripts/server.sh stop --db      also stop the project PostgreSQL cluster
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

RUN_DIR="${NDR_RUN_DIR:-$ROOT/local/run}"
LOG_DIR="${NDR_LOG_DIR:-$ROOT/local/logs}"
PYTHON="$ROOT/.venv/bin/python"

usage() { die "usage: server.sh start|stop|restart|status [web|worker] | stop --db"; }

pid_of() {
  # Prints the pid only when it still belongs to our process (pid files can go stale).
  local file="$RUN_DIR/$1.pid" pid
  [ -f "$file" ] || return 1
  pid="$(cat "$file")"
  ps -p "$pid" -o command= 2>/dev/null | grep -q -- "-m app\.$1\$" || return 1
  echo "$pid"
}

start_one() {
  local name="$1" pid
  if [ ! -f "$ROOT/app/$name.py" ]; then
    echo "$name: not built yet (app/$name.py is missing), skipping"
    return 0
  fi
  if pid="$(pid_of "$name")"; then echo "$name: already running (pid $pid)"; return 0; fi
  [ -x "$PYTHON" ] || die "run scripts/setup.sh first"
  nohup "$PYTHON" -m "app.$name" >>"$LOG_DIR/$name.log" 2>&1 &
  echo $! >"$RUN_DIR/$name.pid"
  sleep 1
  if pid="$(pid_of "$name")"; then
    echo "$name: started (pid $pid), log $LOG_DIR/$name.log"
  else
    rm -f "$RUN_DIR/$name.pid"
    echo "$name: exited at start-up, see $LOG_DIR/$name.log" >&2
    return 1
  fi
}

stop_one() {
  local name="$1" pid
  if ! pid="$(pid_of "$name")"; then
    rm -f "$RUN_DIR/$name.pid"
    echo "$name: not running"
    return 0
  fi
  kill "$pid"
  for _ in $(seq 1 100); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.1
  done
  if kill -0 "$pid" 2>/dev/null; then kill -9 "$pid"; fi
  rm -f "$RUN_DIR/$name.pid"
  echo "$name: stopped"
}

status_one() {
  local name="$1" pid
  if pid="$(pid_of "$name")"; then echo "$name: running (pid $pid)"
  elif [ ! -f "$ROOT/app/$name.py" ]; then echo "$name: not built yet"
  else echo "$name: stopped"; fi
}

print_links() {
  # Addresses come from the app's own settings, so WEB_HOST and WEB_PORT in .env are honoured.
  local base env
  base="$("$PYTHON" -c 'from app.config import load_settings
s = load_settings()
host = "127.0.0.1" if s.web_host == "0.0.0.0" else s.web_host
print(f"http://{host}:{s.web_port}", s.app_env)' 2>/dev/null)" || return 0
  read -r base env <<<"$base"
  printf '\n  Customer chat  %s/chat\n' "$base"
  printf '  Ops console    %s/console\n' "$base"
  printf '  API            %s/api  (health: %s/healthz)\n' "$base" "$base"
  if [ "$env" = development ]; then printf '  API docs       %s/docs\n' "$base"; fi
}

action="${1:-}"
target="${2:-all}"
case "$target" in
  all) names="web worker" ;;
  web|worker) names="$target" ;;
  --db) [ "$action" = stop ] || usage; names="web worker" ;;
  *) usage ;;
esac
mkdir -p "$RUN_DIR" "$LOG_DIR"

failed=0
case "$action" in
  start|restart)
    require_pg
    cluster_exists || die "no database cluster, run scripts/setup.sh first"
    start_cluster
    case " $names " in
      *" web "*) build_frontend || echo "frontend: build failed, starting with the previous build if any" >&2 ;;
    esac
    for name in $names; do
      [ "$action" = restart ] && stop_one "$name"
      start_one "$name" || failed=1
    done
    if pid_of web >/dev/null; then print_links; fi
    ;;
  stop)
    for name in $names; do stop_one "$name"; done
    if [ "$target" = --db ]; then
      require_pg
      if cluster_running; then "$PG_BIN/pg_ctl" -D "$PGDATA_DIR" -m fast -w stop >/dev/null; fi
      echo "postgres: stopped"
    fi
    ;;
  status)
    require_pg
    if cluster_exists && cluster_running; then echo "postgres: running on port $PG_PORT"
    else echo "postgres: stopped"; fi
    for name in $names; do status_one "$name"; done
    if pid_of web >/dev/null; then print_links; fi
    ;;
  *) usage ;;
esac
exit "$failed"
