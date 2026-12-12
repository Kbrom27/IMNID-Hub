#!/usr/bin/env bash
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

DATA_ROOT="${DATA_DIR:-${HOME}/.imnid-hub/data}"
LOG_DIR="${DATA_ROOT}/logs"
PID_FILE="${HOME}/.imnid-hub/imnid-hub.pid"
LOG_FILE="${LOG_DIR}/imnid-hub-service.log"

_find_exec() {
    if [ -f "./imnid-hub" ]; then
        echo "./imnid-hub"
    elif command -v python3 &>/dev/null; then
        echo "python3 run_hub.py"
    else
        echo ""
    fi
}

case "${1:-}" in
  --stop)
    if [ -f "$PID_FILE" ]; then
      PID="$(cat "$PID_FILE" 2>/dev/null || true)"
      if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
        kill "$PID" && echo "Stopped IMNID Hub background service (PID $PID)."
      else
        echo "IMNID Hub background PID $PID is not running."
      fi
      rm -f "$PID_FILE"
    else
      echo "No PID file found at $PID_FILE."
    fi
    exit 0
    ;;
  --status)
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE" 2>/dev/null)" 2>/dev/null; then
      echo "IMNID Hub is running in background (PID $(cat "$PID_FILE"))."
    else
      echo "IMNID Hub background daemon is not running via $PID_FILE."
    fi
    exit 0
    ;;
  --background|-d)
    EXEC_CMD="$(_find_exec)"
    if [ -z "$EXEC_CMD" ]; then
      echo "Python 3 or bundled imnid-hub binary is required to start IMNID Hub."
      exit 1
    fi
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE" 2>/dev/null)" 2>/dev/null; then
      echo "IMNID Hub is already running in background (PID $(cat "$PID_FILE")). Open http://localhost:8085"
      exit 0
    fi
    mkdir -p "$LOG_DIR" "$(dirname "$PID_FILE")"
    nohup $EXEC_CMD --no-browser --no-tray --host 0.0.0.0 --port 8085 > "$LOG_FILE" 2>&1 &
    NEW_PID=$!
    echo "$NEW_PID" > "$PID_FILE"
    echo "Started IMNID Hub in background (PID $NEW_PID). Log: $LOG_FILE"
    echo "Web interface: http://localhost:8085"
    exit 0
    ;;
esac

echo "================================================================"
echo "  Starting IMNID Hub..."
echo "  Open your browser to: http://localhost:8085"
echo "  Tip: pass --background to detach and keep cron schedulers active"
echo "================================================================"

if [ -f "./imnid-hub" ]; then
    ./imnid-hub "$@"
elif command -v python3 &>/dev/null; then
    python3 run_hub.py "$@"
else
    echo "Python 3 or bundled imnid-hub binary is required to start IMNID Hub."
    exit 1
fi
