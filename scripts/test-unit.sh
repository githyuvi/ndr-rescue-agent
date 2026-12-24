#!/usr/bin/env bash
# Suite isolation check, lint, import rules, unit tests. Needs no database or server.
# Extra arguments go to pytest.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "== test isolation"
uv run python scripts/check_test_isolation.py
echo "== ruff"
uv run ruff check app tests scripts/env_setup.py scripts/check_test_isolation.py scripts/lint_imports.py
echo "== import rules"
uv run python scripts/lint_imports.py
echo "== unit tests"
uv run pytest tests/unit "$@"
