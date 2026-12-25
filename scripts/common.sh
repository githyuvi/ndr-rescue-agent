# Shared by the scripts in this folder. Source it, do not run it.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ -z "${PG_BIN:-}" ]; then
  PG_BIN=/opt/homebrew/opt/postgresql@18/bin
  # Homebrew on Intel Macs installs under /usr/local.
  [ -x "$PG_BIN/pg_ctl" ] || [ ! -x /usr/local/opt/postgresql@18/bin/pg_ctl ] || PG_BIN=/usr/local/opt/postgresql@18/bin
fi
PGDATA_DIR="${NDR_PGDATA:-$ROOT/local/pgdata}"
PG_PORT="${NDR_PGPORT:-5433}"
PG_USER=ndr
PG_DB=ndr_rescue
PG_LOG="$(dirname "$PGDATA_DIR")/postgres.log"
# PostgreSQL on macOS refuses to start without a valid locale.
export LC_ALL="${LC_ALL:-en_US.UTF-8}"

die() { echo "error: $*" >&2; exit 1; }

require_pg() {
  [ -x "$PG_BIN/pg_ctl" ] || die "PostgreSQL 18 not found in $PG_BIN (set PG_BIN)"
  "$PG_BIN/postgres" --version | grep -q ' 18\.' || die "$PG_BIN is not PostgreSQL 18"
}

cluster_exists() { [ -f "$PGDATA_DIR/PG_VERSION" ]; }
cluster_running() { "$PG_BIN/pg_ctl" -D "$PGDATA_DIR" status >/dev/null 2>&1; }

start_cluster() {
  cluster_running && return 0
  if "$PG_BIN/pg_isready" -q -h localhost -p "$PG_PORT"; then
    die "port $PG_PORT is used by another PostgreSQL server (set NDR_PGPORT)"
  fi
  "$PG_BIN/pg_ctl" -D "$PGDATA_DIR" -l "$PG_LOG" -w start >/dev/null \
    || die "PostgreSQL did not start, see $PG_LOG"
  echo "postgres: started on port $PG_PORT"
}

pg_query() {
  "$PG_BIN/psql" -X -q -At -v ON_ERROR_STOP=1 -h localhost -p "$PG_PORT" -U "$PG_USER" -d postgres -c "$1"
}

# Install (when needed) and build the React app into frontend/dist. Safe to rerun.
# Returns non-zero only when a build was attempted and failed.
build_frontend() {
  local dir="$ROOT/frontend"
  if [ "${NDR_SKIP_FRONTEND:-0}" = 1 ] || [ "${NDR_SKIP_SYNC:-0}" = 1 ]; then return 0; fi
  [ -f "$dir/package.json" ] || return 0
  if ! command -v npm >/dev/null; then
    echo "frontend: npm not found, not built (install Node.js with npm, then rerun; the API still runs)"
    return 0
  fi
  # npm writes node_modules/.package-lock.json at the end of an install.
  local stamp="$dir/node_modules/.package-lock.json"
  if [ ! -f "$stamp" ] || [ "$dir/package.json" -nt "$stamp" ] || [ "$dir/package-lock.json" -nt "$stamp" ]; then
    if [ -f "$dir/package-lock.json" ]; then
      (cd "$dir" && npm ci --no-audit --no-fund --loglevel=error) || return 1
    else
      (cd "$dir" && npm install --no-audit --no-fund --loglevel=error) || return 1
    fi
  fi
  (cd "$dir" && npm run --silent build) || return 1
  echo "frontend: built frontend/dist"
}
