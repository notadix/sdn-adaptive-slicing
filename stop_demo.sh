#!/bin/bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
QUIET=0
for argument in "$@"; do
    [ "$argument" = "--quiet" ] && QUIET=1
done

. "${RYU_ENV:-$HOME/ryu-env}/bin/activate"
export PYTHONPATH="$HERE"

for name in dashboard controller; do
    if [ -f "runtime/$name.pid" ]; then
        kill "$(cat runtime/$name.pid)" 2>/dev/null
        rm -f "runtime/$name.pid"
    fi
done
pkill -f "dashboard.backend.app" 2>/dev/null
pkill -f "emulation.scenario_runner" 2>/dev/null
sleep 1
python -m emulation.cleanup --full > /tmp/stop_demo_cleanup.txt 2>&1
STATUS=$?
rm -f runtime/live.json
if [ "$QUIET" -eq 0 ]; then
    cat /tmp/stop_demo_cleanup.txt
    if [ "$STATUS" -eq 0 ]; then
        echo "Everything stopped and cleaned."
    else
        echo "Some processes were left behind (see above)."
    fi
fi
exit $STATUS
