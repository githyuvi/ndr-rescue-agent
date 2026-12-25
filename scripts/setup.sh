#!/usr/bin/env bash
# Set up the project. The steps and their numbers mirror "Manual setup" in README.md; change both
# together. Safe to rerun: it installs only what is missing, never replaces an existing value in
# .env and never touches other clusters.
#
# By default everything already there is kept. These flags delete it and create it again:
#   --fresh-db        the project database and all its data
#   --fresh-packages  .venv, frontend/node_modules and frontend/dist (not uv, PostgreSQL or Node.js)
#   --fresh-env       .env; the encryption key is kept unless --fresh-db is given too
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

ENV_FILE="${NDR_ENV_FILE:-$ROOT/.env}"

usage="usage: setup.sh [--fresh-db] [--fresh-packages] [--fresh-env]"
fresh_db=0 fresh_packages=0 fresh_env=0
for arg in "$@"; do
  case "$arg" in
    --fresh-db) fresh_db=1 ;;
    --fresh-packages) fresh_packages=1 ;;
    --fresh-env) fresh_env=1 ;;
    -h|--help) echo "$usage"; exit 0 ;;
    *) die "unknown option $arg ($usage)" ;;
  esac
done
if [ "$fresh_packages" = 1 ] && [ "${NDR_SKIP_SYNC:-0}" = 1 ]; then
  die "--fresh-packages cannot be used with NDR_SKIP_SYNC=1: nothing would be reinstalled"
fi

step() { echo; echo "== Step $*"; }

# Homebrew is only needed, and only installed, when something else is missing.
brew_install() {
  local bin
  if ! command -v brew >/dev/null; then
    for bin in /opt/homebrew/bin/brew /usr/local/bin/brew; do
      [ -x "$bin" ] && break
    done
    if [ ! -x "$bin" ]; then
      echo "Homebrew: not found, installing"
      /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" \
        || die "Homebrew did not install (https://brew.sh)"
      bin=/opt/homebrew/bin/brew
      [ -x "$bin" ] || bin=/usr/local/bin/brew
    fi
    eval "$("$bin" shellenv)"
  fi
  echo "$1: not found, installing"
  brew install "$1"
}

has_pg18() { [ -x "$PG_BIN/pg_ctl" ] && "$PG_BIN/postgres" --version | grep -q ' 18\.'; }

has_node() {
  command -v node >/dev/null && command -v npm >/dev/null \
    && node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 22 || (a === 22 && b >= 12) ? 0 : 1)'
}

step "1: prerequisites"
if command -v uv >/dev/null; then
  echo "uv: already installed"
else
  brew_install uv
fi

if has_pg18; then
  echo "PostgreSQL 18: already installed"
else
  brew_install postgresql@18
  PG_BIN="$(brew --prefix postgresql@18)/bin"
fi
require_pg

if [ "${NDR_SKIP_SYNC:-0}" != 1 ] && [ "${NDR_SKIP_FRONTEND:-0}" != 1 ]; then
  if has_node; then
    echo "Node.js: already installed"
  else
    brew_install node
    export PATH="$(brew --prefix)/bin:$PATH"
    has_node || die "Node.js 22.12 or later with npm is still not first on PATH"
  fi
fi

# Deletions come after the prerequisite checks, so a missing tool cannot leave things half removed.
if [ $((fresh_db + fresh_packages + fresh_env)) -gt 0 ]; then
  echo
  echo "This permanently deletes, then creates again:"
  [ "$fresh_db" = 0 ] || echo "  - the database and ALL its data ($PGDATA_DIR)"
  [ "$fresh_packages" = 0 ] || echo "  - installed project packages and the web build"
  [ "$fresh_env" = 0 ] || echo "  - $ENV_FILE, including your keys"
  printf "Continue? [y/N] "
  read -r answer || answer=""
  case "$answer" in y|Y|yes) ;; *) die "cancelled, nothing deleted" ;; esac

  scripts/server.sh stop  # a running app would keep using what is about to be deleted
  if [ "$fresh_db" = 1 ] && cluster_exists; then
    if cluster_running; then "$PG_BIN/pg_ctl" -D "$PGDATA_DIR" -m fast -w stop >/dev/null; fi
    rm -rf "$PGDATA_DIR"
    echo "postgres: database deleted"
  fi
  if [ "$fresh_packages" = 1 ]; then
    rm -rf "$ROOT/.venv"
    [ "${NDR_SKIP_FRONTEND:-0}" = 1 ] || rm -rf "$ROOT/frontend/node_modules" "$ROOT/frontend/dist"
    echo "packages: deleted"
  fi
fi

step "2: .env file"
if [ "$fresh_env" = 1 ] && [ -f "$ENV_FILE" ]; then
  old_env="$ENV_FILE.old"  # .env.* is gitignored
  (umask 077 && cp "$ENV_FILE" "$old_env")
  cp "$ROOT/.env.example" "$ENV_FILE"
  # A kept database can only be read with the key that encrypted it.
  if cluster_exists; then
    uv run --no-project python scripts/env_setup.py --keep-key "$old_env" "$ENV_FILE"
  fi
  rm -f "$old_env"
  echo "env: created again from .env.example"
elif [ ! -f "$ENV_FILE" ]; then
  (umask 077 && cp "$ROOT/.env.example" "$ENV_FILE")
  echo "env: created from .env.example"
else
  echo "env: already there"
fi

step "3: your keys"
uv run --no-project python scripts/env_setup.py --ask "$ENV_FILE"

step "4: Python dependencies"
if [ "${NDR_SKIP_SYNC:-0}" != 1 ]; then
  uv sync --quiet
  echo "python: dependencies in sync"
fi

step "5: database"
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

step "6: database settings, tables and demo data"
uv run --no-sync python scripts/env_setup.py "$ENV_FILE" "postgresql://$PG_USER@localhost:$PG_PORT/$PG_DB"

if [ -f "$ROOT/app/cli.py" ]; then
  NDR_ENV_FILE="$ENV_FILE" uv run --no-sync python -m app.cli migrate
  NDR_ENV_FILE="$ENV_FILE" uv run --no-sync python -m app.cli seed-brands
  NDR_ENV_FILE="$ENV_FILE" uv run --no-sync python -m app.cli seed-demo-users
else
  echo "migrations: skipped, app/cli.py does not exist yet"
fi
step "7: web pages"
build_frontend || die "the frontend did not build (NDR_SKIP_FRONTEND=1 sets up without it)"
echo
echo "setup: done. Start the app with: scripts/server.sh start"
