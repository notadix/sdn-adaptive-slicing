import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from experiments import analysis
from emulation import traffic
from slicing.config import load_config

FIGURES_DIR = os.path.join(analysis.RESULTS_DIR, "figures")
COLORS = {"static": "#8e8e93", "adaptive": "#0a84ff"}
CONFIG = load_config()
SLICES = CONFIG.slices
SLICE_COLORS = CONFIG.colors
SLICE_LABELS = CONFIG.labels


def scenario_titles():
    document = traffic.load_scenarios()
    return {name: item["title"] for name, item in document["scenarios"].items()}


def save(figure, name):
    os.makedirs(FIGURES_DIR, exist_ok=True)
    path = os.path.join(FIGURES_DIR, name)
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    plt.close(figure)
    return path


def runs_for(per_run, scenario, mode):
    return per_run[(per_run["scenario"] == scenario) & (per_run["mode"] == mode)]


def plot_latency_over_time(per_run, titles):
    scenarios = list(titles)
    figure, axes = plt.subplots(len(scenarios), 1, figsize=(10, 3.2 * len(scenarios)), sharex=False)
    axes = np.atleast_1d(axes)
    for axis, scenario in zip(axes, scenarios):
        for mode in ("static", "adaptive"):
            series = analysis.latency_series(scenario, mode, per_run)
            if series:
                values = np.array(series)
                axis.plot(values[:, 0], values[:, 1], label=mode.capitalize(), color=COLORS[mode], linewidth=1.8)
        axis.set_title("Real-time ping latency: %s" % titles[scenario])
        axis.set_xlabel("Time since traffic start (s)")
        axis.set_ylabel("RTT (ms)")
        axis.grid(alpha=0.3)
        axis.legend(loc="upper right")
    return save(figure, "latency_over_time.png")


def bar_comparison(per_run, titles, metric, ylabel, title, filename):
    scenarios = list(titles)
    positions = np.arange(len(scenarios))
    width = 0.36
    figure, axis = plt.subplots(figsize=(10, 4.5))
    for offset, mode in ((-width / 2, "static"), (width / 2, "adaptive")):
        means = []
        deviations = []
        for scenario in scenarios:
            values = runs_for(per_run, scenario, mode)[metric]
            means.append(values.mean() if len(values) else 0.0)
            deviations.append(values.std(ddof=1) if len(values) > 1 else 0.0)
        axis.bar(
            positions + offset, means, width, yerr=deviations, capsize=4,
            label=mode.capitalize(), color=COLORS[mode],
        )
    axis.set_xticks(positions)
    axis.set_xticklabels([titles[name] for name in scenarios], rotation=12, ha="right")
    axis.set_ylabel(ylabel)
    axis.set_title(title)
    axis.grid(axis="y", alpha=0.3)
    axis.legend()
    return save(figure, filename)


def plot_throughput(per_run, titles):
    paths = []
    for scenario in titles:
        figure, axes = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True, sharey=True)
        for axis, mode in zip(axes, ("static", "adaptive")):
            runs = runs_for(per_run, scenario, mode)
            frames = [analysis.run_timeline(name) for name in runs["run_dir"]]
            columns = ["thr_%s_kbps" % name for name in SLICES]
            binned = analysis.binned_mean(frames, "t_s", columns)
            for name in SLICES:
                if not binned.empty:
                    axis.plot(
                        binned["bin"], binned["thr_%s_kbps" % name] / 1000.0,
                        label=SLICE_LABELS[name], color=SLICE_COLORS[name], linewidth=1.8,
                    )
            axis.set_title("%s slicing" % mode.capitalize())
            axis.set_ylabel("Throughput (Mbps)")
            axis.grid(alpha=0.3)
            axis.legend(loc="upper right")
        axes[-1].set_xlabel("Time since traffic start (s)")
        figure.suptitle("Per-slice throughput: %s" % titles[scenario])
        paths.append(save(figure, "throughput_%s.png" % scenario))
    return paths


def plot_allocation(per_run, titles):
    paths = []
    for scenario in titles:
        runs = runs_for(per_run, scenario, "adaptive")
        if runs.empty:
            continue
        run_name = runs.sort_values("repetition")["run_dir"].iloc[0]
        timeline = analysis.run_timeline(run_name)
        events = analysis.run_events(run_name)
        figure, axis = plt.subplots(figsize=(10, 4.2))
        axis.stackplot(
            timeline["t_s"],
            [timeline["alloc_%s_kbps" % name] / 1000.0 for name in SLICES],
            labels=[SLICE_LABELS[name] for name in SLICES],
            colors=[SLICE_COLORS[name] for name in SLICES],
            alpha=0.85,
        )
        for moment in events["t_s"]:
            axis.axvline(moment, color="black", linewidth=0.6, alpha=0.5)
        axis.set_xlabel("Time since traffic start (s)")
        axis.set_ylabel("Allocated bandwidth (Mbps)")
        axis.set_ylim(0, 10)
        axis.set_title(
            "Adaptive bandwidth allocation: %s (run %s, %d reallocations)"
            % (titles[scenario], run_name, len(events))
        )
        axis.legend(loc="upper right")
        paths.append(save(figure, "allocation_%s.png" % scenario))
    return paths


def make_all():
    per_run = analysis.load_runs()
    if per_run.empty:
        raise SystemExit("no runs found, run the experiments first")
    titles = scenario_titles()
    titles = {name: title for name, title in titles.items() if name in set(per_run["scenario"])}
    paths = [plot_latency_over_time(per_run, titles)]
    paths.append(
        bar_comparison(
            per_run, titles, "rtt_mean_ms", "Mean RTT (ms)",
            "Mean real-time latency by scenario", "latency_mean_comparison.png",
        )
    )
    paths.append(
        bar_comparison(
            per_run, titles, "rtt_p95_ms", "95th percentile RTT (ms)",
            "95th percentile real-time latency by scenario", "latency_p95_comparison.png",
        )
    )
    paths.append(
        bar_comparison(
            per_run, titles, "jitter_ms", "Jitter (ms)", "Real-time UDP jitter by scenario",
            "jitter_comparison.png",
        )
    )
    paths.append(
        bar_comparison(
            per_run, titles, "udp_loss_pct", "Packet loss (%)", "Real-time UDP packet loss by scenario",
            "packet_loss_comparison.png",
        )
    )
    paths.append(
        bar_comparison(
            per_run, titles, "link_utilization_pct", "Bottleneck utilisation (%)",
            "Bottleneck link utilisation by scenario", "link_utilization_comparison.png",
        )
    )
    paths.extend(plot_throughput(per_run, titles))
    paths.extend(plot_allocation(per_run, titles))
    return paths


if __name__ == "__main__":
    for written in make_all():
        print(written)
    sys.exit(0)
