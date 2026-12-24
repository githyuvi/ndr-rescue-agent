#!/usr/bin/env bash
# Explicit smoke test against the REAL LLM API (the provider in LLM_PROVIDER). Costs a little money.
# Sends five synthetic, masked messages. Needs LLM_API_KEY in the environment or .env.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec uv run python scripts/smoke_llm.py
