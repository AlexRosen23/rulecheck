#!/bin/bash
# Runs both agent versions over all cases with traces sent to Sentry (needs SENTRY_DSN in .env).
set -eu
cd "$(dirname "$0")"
.venv/bin/python -m rulecheck.eval --version v1 --model llama3.2-cpu
.venv/bin/python -m rulecheck.eval --version v2 --model llama3.2-cpu
