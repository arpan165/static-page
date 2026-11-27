#!/bin/sh
# Cron wrapper: runs one incremental pipeline pass and appends output to logs/pipeline.log.
# cron starts with a minimal environment, so use absolute paths.
cd "$(dirname "$0")/.." || exit 1
PYTHON="${PYTHON:-/opt/homebrew/bin/python3}"
mkdir -p logs
{
  echo "=== $(date -u '+%Y-%m-%dT%H:%M:%SZ') ==="
  "$PYTHON" -m parser.cli run
  echo "exit=$?"
} >> logs/pipeline.log 2>&1
