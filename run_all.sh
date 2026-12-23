#!/bin/bash
# Runs every agent version over all cases with traces sent to Sentry (needs SENTRY_DSN in .env).
set -eu
cd "$(dirname "$0")"
for v in v1 v2 v3 v4; do
  .venv/bin/python -m rulecheck.eval --version "$v" --model llama3.2-cpu
done
