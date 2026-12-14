#!/bin/bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
DASHBOARD_PORT="${DASHBOARD_PORT:-5050}"
DETACH=0
for argument in "$@"; do
    [ "$argument" = "--detach" ] && DETACH=1
done

if [ "$(id -u)" -ne 0 ]; then
    echo "run_demo.sh must run as root (Mininet needs it). Use: sudo ./run_demo.sh"
    exit 1
fi

. "${RYU_ENV:-$HOME/ryu-env}/bin/activate"
export PYTHONPATH="$HERE"
mkdir -p logs runtime

stop_everything() {
    [ -f runtime/dashboard.pid ] && kill "$(cat runtime/dashboard.pid)" 2>/dev/null
    [ -f runtime/controller.pid ] && kill "$(cat runtime/controller.pid)" 2>/dev/null
    sleep 1
    python -m emulation.cleanup --full >/dev/null 2>&1
    rm -f runtime/dashboard.pid runtime/controller.pid runtime/live.json
}

service openvswitch-switch start >/dev/null 2>&1
echo "Cleaning previous state"
./stop_demo.sh --quiet

setsid nohup python -m dashboard.backend.app --host 0.0.0.0 --port "$DASHBOARD_PORT" > logs/demo_dashboard.log 2>&1 < /dev/null &
echo $! > runtime/dashboard.pid

READY=0
for attempt in $(seq 1 60); do
    if python - "$DASHBOARD_PORT" 2>/dev/null <<'PY'
import json, sys, urllib.request
port = sys.argv[1]
status = json.load(urllib.request.urlopen("http://127.0.0.1:%s/api/status" % port, timeout=2))
sys.exit(0 if status["controller"]["reachable"] else 1)
PY
    then
        READY=1
        break
    fi
    sleep 0.5
done

if [ "$READY" -ne 1 ]; then
    echo "Demo did not become ready. See logs/demo_controller.log and logs/demo_dashboard.log"
    stop_everything
    exit 1
fi

echo
echo "Demo is ready."
echo "Open this address in your Windows browser:  http://localhost:${DASHBOARD_PORT}"
echo "Stop with Ctrl+C here, or run ./stop_demo.sh from another terminal."

if [ "$DETACH" -eq 1 ]; then
    exit 0
fi

trap 'echo; echo "Stopping demo"; stop_everything; exit 0' INT TERM
while true; do
    if ! kill -0 "$(cat runtime/dashboard.pid 2>/dev/null)" 2>/dev/null; then
        echo "Dashboard backend exited, see logs/demo_dashboard.log"
        stop_everything
        exit 1
    fi
    sleep 1
done
