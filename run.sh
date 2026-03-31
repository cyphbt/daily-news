#!/bin/bash
# Daily News Aggregator runner
# Called by launchd at 10:00 AM daily

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="$SCRIPT_DIR/logs/run-$(date +%Y-%m-%d).log"

mkdir -p "$SCRIPT_DIR/logs"

echo "=== News run started at $(date) ===" >> "$LOG_FILE"

cd "$SCRIPT_DIR"

# Use system python3 or venv if present
if [ -f "$SCRIPT_DIR/.venv/bin/python3" ]; then
    PYTHON="$SCRIPT_DIR/.venv/bin/python3"
else
    PYTHON="$(which python3)"
fi

"$PYTHON" main.py --open >> "$LOG_FILE" 2>&1

echo "=== News run finished at $(date) ===" >> "$LOG_FILE"
