# Shared by the scripts in this folder. Source it, do not run it.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PG_BIN="${PG_BIN:-/opt/homebrew/opt/postgresql@18/bin}"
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
