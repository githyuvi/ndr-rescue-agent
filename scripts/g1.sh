#!/usr/bin/env bash
# G1 accuracy harness over the gold conversations in local/. Creates and drops its own database and
# uses a fake TMS. Without --live there is no network; --live calls the model in .env and is billed.
#   scripts/g1.sh                      all conversations, keyword stand-in for the model
#   scripts/g1.sh --llm none           all conversations, the model down
#   scripts/g1.sh --live --sample 50   stratified sample on the real model
# Exit status 1 when an accuracy target is missed.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

if [ -z "${TEST_DATABASE_ADMIN_URL:-}" ]; then
  require_pg
  cluster_exists || die "no database cluster, run scripts/setup.sh first"
  start_cluster
  export TEST_DATABASE_ADMIN_URL="postgresql://$PG_USER@localhost:$PG_PORT/postgres"
fi
uv run python -m g1 "$@"
