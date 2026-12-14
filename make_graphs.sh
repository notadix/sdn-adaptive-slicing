#!/bin/bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
. "${RYU_ENV:-$HOME/ryu-env}/bin/activate"
export PYTHONPATH="$HERE"
python -m experiments.analysis && python -m experiments.plot_results && python -m experiments.results_summary
