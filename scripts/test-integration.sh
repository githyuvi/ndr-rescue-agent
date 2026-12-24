#!/usr/bin/env bash
# Integration tests against PostgreSQL 18. Each run creates and drops its own database.
# Extra arguments go to pytest.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

if [ -z "${TEST_DATABASE_ADMIN_URL:-}" ]; then
  require_pg
  cluster_exists || die "no database cluster, run scripts/setup.sh first"
  start_cluster
  export TEST_DATABASE_ADMIN_URL="postgresql://$PG_USER@localhost:$PG_PORT/postgres"
fi
uv run pytest tests/integration "$@"
