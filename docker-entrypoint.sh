#!/usr/bin/env bash
set -euo pipefail

SERVER_PORT=8765
UI_PORT=8080

SERVER_PID=""
UI_PID=""

cleanup() {
    local pid
    for pid in "$UI_PID" "$SERVER_PID"; do
        if [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null || true
        fi
    done
    wait 2>/dev/null || true
}

trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

python -m routa.server --host 0.0.0.0 --port "$SERVER_PORT" &
SERVER_PID=$!

routa ui --host 0.0.0.0 --port "$UI_PORT" --no-browser &
UI_PID=$!

STATUS=0
wait -n "$SERVER_PID" "$UI_PID" || STATUS=$?
if [ "$STATUS" -eq 0 ]; then
    STATUS=1
fi
exit "$STATUS"
