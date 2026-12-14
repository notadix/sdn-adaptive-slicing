import json
import math
import os
import sys

import pandas as pd

from slicing.config import RESULTS_DIR, load_config

RUNS_DIR = os.path.join(RESULTS_DIR, "runs")
PER_RUN_CSV = os.path.join(RESULTS_DIR, "per_run.csv")
SUMMARY_CSV = os.path.join(RESULTS_DIR, "summary.csv")
BASE_METRICS = [
    "rtt_mean_ms",
    "rtt_p95_ms",
    "rtt_max_ms",
    "ping_loss_pct",
    "jitter_ms",
    "udp_loss_pct",
    "link_utilization_pct",
    "reallocations",
    "min_priority_alloc_kbps",
]


def slice_names():
    return list(load_config().slices)


def metric_columns(per_run):
    throughput = [column for column in per_run.columns if column.startswith("throughput_mbps_")]
    present = [column for column in BASE_METRICS if column in per_run.columns]
    return present + throughput


def load_runs(runs_dir=None):
    runs_dir = runs_dir or RUNS_DIR
    rows = []
    if not os.path.isdir(runs_dir):
        return pd.DataFrame()
    for name in sorted(os.listdir(runs_dir)):
        path = os.path.join(runs_dir, name, "summary.json")
        if not os.path.isfile(path):
            continue
        with open(path) as handle:
            document = json.load(handle)
        row = {
            "scenario": document["meta"]["scenario"],
            "mode": document["meta"]["mode"],
            "repetition": document["meta"]["repetition"],
            "run_dir": name,
        }
        row.update(document["summary"])
        rows.append(row)
    return pd.DataFrame(rows)


def build_summary(per_run):
    grouped = per_run.groupby(["scenario", "mode"])
    frame = grouped[metric_columns(per_run)].agg(["mean", "std"])
    frame.columns = ["%s_%s" % (metric, stat) for metric, stat in frame.columns]
    frame["runs"] = grouped.size()
    return frame.reset_index().fillna(0.0)


def validate(per_run):
    problems = []
    if per_run.empty:
        return ["no runs found"]
    numeric = per_run[metric_columns(per_run)]
    if numeric.isnull().any().any():
        problems.append("NaN values present")
    if (numeric < 0).any().any():
        problems.append("negative values present")
    for column in ("udp_loss_pct", "ping_loss_pct", "link_utilization_pct"):
        if (per_run[column] > 100.0 + 1e-9).any():
            problems.append("%s above 100" % column)
    if (per_run["rtt_mean_ms"] <= 0).any():
        problems.append("non-positive latency")
    for value in numeric.to_numpy().flatten():
        if isinstance(value, float) and (math.isinf(value) or math.isnan(value)):
            problems.append("non-finite value")
            break
    return problems


def write_tables():
    per_run = load_runs()
    if per_run.empty:
        raise SystemExit("no runs in %s" % RUNS_DIR)
    per_run = per_run.sort_values(["scenario", "mode", "repetition"])
    per_run.to_csv(PER_RUN_CSV, index=False)
    summary = build_summary(per_run)
    summary.to_csv(SUMMARY_CSV, index=False)
    return per_run, summary


def run_timeline(run_dir_name, runs_dir=None):
    return pd.read_csv(os.path.join(runs_dir or RUNS_DIR, run_dir_name, "timeline.csv"))


def run_ping(run_dir_name, runs_dir=None):
    return pd.read_csv(os.path.join(runs_dir or RUNS_DIR, run_dir_name, "ping.csv"))


def run_events(run_dir_name, runs_dir=None):
    return pd.read_csv(os.path.join(runs_dir or RUNS_DIR, run_dir_name, "events.csv"))


def binned_mean(frames, time_column, value_columns, bin_seconds=1.0):
    parts = []
    for frame in frames:
        part = frame.copy()
        part["bin"] = (part[time_column] // bin_seconds) * bin_seconds
        parts.append(part)
    if not parts:
        return pd.DataFrame()
    merged = pd.concat(parts)
    return merged.groupby("bin")[value_columns].mean().reset_index()


def latency_series(scenario, mode, per_run=None, bin_seconds=1.0, runs_dir=None):
    per_run = load_runs(runs_dir) if per_run is None else per_run
    if per_run.empty:
        return []
    runs = per_run[(per_run["scenario"] == scenario) & (per_run["mode"] == mode)]
    frames = [run_ping(name, runs_dir) for name in runs["run_dir"]]
    series = binned_mean(frames, "t_s", ["rtt_ms"], bin_seconds)
    if series.empty:
        return []
    return [[float(row["bin"]), float(row["rtt_ms"])] for _, row in series.iterrows()]


if __name__ == "__main__":
    runs, summary_table = write_tables()
    problems = validate(runs)
    print("runs: %d" % len(runs))
    print(summary_table.to_string(index=False))
    if problems:
        print("VALIDATION PROBLEMS: %s" % problems)
        sys.exit(1)
    print("validation: ok")
