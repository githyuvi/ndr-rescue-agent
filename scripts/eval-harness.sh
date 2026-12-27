#!/usr/bin/env bash
# Eval harness (requirement G1) over the gold conversations in local/. Creates and drops its own database and
# uses a fake TMS. Without --live there is no network; --live calls the model in .env and is billed.
#   scripts/eval-harness.sh                      all conversations, keyword stand-in for the model
#   scripts/eval-harness.sh --llm none           all conversations, the model down
#   scripts/eval-harness.sh --live --sample 50   stratified sample on the real model
#   scripts/eval-harness.sh simulated chats --live   scripted chats on our own simulated TMS (4,000 NDRs)
#   scripts/eval-harness.sh simulated feed --live    the poller loads all 4,000 and opens every chat
#   scripts/eval-harness.sh simulated serve          the simulated TMS alone, for TMS_BASE_URL
# Exit status 1 when an accuracy target is missed.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

if [ -z "${TEST_DATABASE_ADMIN_URL:-}" ]; then
  require_pg
  cluster_exists || die "no database cluster, run scripts/setup.sh first"
  start_cluster
  export TEST_DATABASE_ADMIN_URL="postgresql://$PG_USER@localhost:$PG_PORT/postgres"
fi
if [ "${1:-}" = simulated ]; then
  shift
  uv run python -m eval_harness.simulated "$@"
else
  uv run python -m eval_harness "$@"
fi
