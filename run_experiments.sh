#!/bin/bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
. "${RYU_ENV:-$HOME/ryu-env}/bin/activate"
export PYTHONPATH="$HERE"
service openvswitch-switch start >/dev/null 2>&1
python -m experiments.run_all "$@"
status=$?
python -m experiments.analysis
exit $status
