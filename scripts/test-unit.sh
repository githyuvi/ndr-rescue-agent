#!/usr/bin/env bash
# Suite isolation check, lint, import rules, unit tests, and the frontend tests when installed.
# Needs no database or server.
# Extra arguments go to pytest.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "== test isolation"
uv run python scripts/check_test_isolation.py
echo "== ruff"
uv run ruff check app tests eval_harness scripts/env_setup.py scripts/check_test_isolation.py scripts/lint_imports.py
echo "== import rules"
uv run python scripts/lint_imports.py
echo "== unit tests"
uv run pytest tests/unit "$@"
if [ -d frontend/node_modules ]; then
  command -v npm >/dev/null || { echo "error: frontend/node_modules exists but npm is not found" >&2; exit 1; }
  echo "== frontend tests"
  (cd frontend && npm test)
else
  echo "== frontend tests: skipped, frontend/node_modules is missing (scripts/setup.sh installs it)"
fi
