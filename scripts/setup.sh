#!/usr/bin/env bash
# Set up the project: dependencies, .env, a project-only PostgreSQL 18 cluster, migrations,
# and the frontend build when npm is available.
# Safe to rerun. It never replaces an existing value in .env and never touches other clusters.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

ENV_FILE="${NDR_ENV_FILE:-$ROOT/.env}"

command -v uv >/dev/null || die "uv is not installed (https://docs.astral.sh/uv/)"
require_pg

if [ "${NDR_SKIP_SYNC:-0}" != 1 ]; then
  uv sync --quiet
  echo "python: dependencies in sync"
fi

if [ ! -f "$ENV_FILE" ]; then
  (umask 077 && cp "$ROOT/.env.example" "$ENV_FILE")
  echo "env: created from .env.example"
fi

if ! cluster_exists; then
  mkdir -p "$PGDATA_DIR"
  # trust authentication is acceptable only because the server listens on localhost alone
  "$PG_BIN/initdb" -D "$PGDATA_DIR" -U "$PG_USER" --auth=trust --encoding=UTF8 >/dev/null
  cat >>"$PGDATA_DIR/postgresql.conf" <<CONF

# ndr-rescue-agent
port = $PG_PORT
listen_addresses = 'localhost'
unix_socket_directories = ''
CONF
  echo "postgres: new cluster in $PGDATA_DIR"
fi
start_cluster

# An already running cluster must be the one on the expected port.
actual_dir="$(pg_query 'show data_directory')" || die "cannot connect on port $PG_PORT"
[ "$actual_dir" -ef "$PGDATA_DIR" ] || die "port $PG_PORT belongs to another cluster (set NDR_PGPORT)"

if [ -z "$(pg_query "select 1 from pg_database where datname = '$PG_DB'")" ]; then
  pg_query "create database $PG_DB" >/dev/null
  echo "postgres: created database $PG_DB"
fi

uv run --no-sync python scripts/env_setup.py "$ENV_FILE" "postgresql://$PG_USER@localhost:$PG_PORT/$PG_DB"

if [ -f "$ROOT/app/cli.py" ]; then
  NDR_ENV_FILE="$ENV_FILE" uv run --no-sync python -m app.cli migrate
  NDR_ENV_FILE="$ENV_FILE" uv run --no-sync python -m app.cli seed-brands
  NDR_ENV_FILE="$ENV_FILE" uv run --no-sync python -m app.cli seed-demo-users
else
  echo "migrations: skipped, app/cli.py does not exist yet"
fi
build_frontend || die "the frontend did not build (NDR_SKIP_FRONTEND=1 sets up without it)"
echo "setup: done"
