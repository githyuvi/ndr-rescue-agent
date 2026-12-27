#!/usr/bin/env bash
# Explicit smoke test against the REAL LLM API (the model in LLM_MODEL). Costs a little money.
# Sends about 30 synthetic, masked messages. Needs the key of that model in the environment or .env.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec uv run python scripts/smoke_llm.py
