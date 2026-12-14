import os

from experiments import analysis
from slicing.config import PROJECT_ROOT, load_config

OUTPUT_PATH = os.path.join(PROJECT_ROOT, "RESULTS_SUMMARY.md")

CONFIG = load_config()

COLUMNS = (
    [
        ("rtt_mean_ms", "Mean RTT (ms)", 2),
        ("rtt_p95_ms", "p95 RTT (ms)", 2),
        ("jitter_ms", "Jitter (ms)", 2),
        ("udp_loss_pct", "UDP loss (%)", 1),
        ("ping_loss_pct", "Ping loss (%)", 1),
    ]
    + [("throughput_mbps_" + name, CONFIG.labels[name] + " thr (Mbps)", 2) for name in CONFIG.slices]
    + [
        ("link_utilization_pct", "Link util (%)", 1),
        ("reallocations", "Reallocations", 1),
    ]
)


def format_cell(summary_row, column, digits):
    mean = summary_row[column + "_mean"]
    deviation = summary_row[column + "_std"]
    return "%.*f ± %.*f" % (digits, mean, digits, deviation)


def build_markdown(summary, per_run, titles):
    lines = ["# Results summary", ""]
    lines.append(
        "Every number below comes from `results/per_run.csv` and `results/summary.csv`, "
        "produced by `./run_experiments.sh`. Values are mean ± standard deviation over %d repetitions."
        % int(summary["runs"].min())
    )
    lines.append("")
    for scenario in titles:
        rows = summary[summary["scenario"] == scenario]
        if rows.empty:
            continue
        lines.append("## %s" % titles[scenario])
        lines.append("")
        header = ["Mode"] + [label for _, label, _ in COLUMNS]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "|".join(["---"] * len(header)) + "|")
        for mode in ("static", "adaptive"):
            subset = rows[rows["mode"] == mode]
            if subset.empty:
                continue
            row = subset.iloc[0]
            cells = [mode] + [format_cell(row, column, digits) for column, _, digits in COLUMNS]
            lines.append("| " + " | ".join(cells) + " |")
        static = rows[rows["mode"] == "static"]
        adaptive = rows[rows["mode"] == "adaptive"]
        if not static.empty and not adaptive.empty:
            before = static.iloc[0]["rtt_mean_ms_mean"]
            after = adaptive.iloc[0]["rtt_mean_ms_mean"]
            loss_before = static.iloc[0]["udp_loss_pct_mean"]
            loss_after = adaptive.iloc[0]["udp_loss_pct_mean"]
            if before > 0:
                change = 100.0 * (after - before) / before
                lines.append("")
                lines.append(
                    "Mean RTT changed from %.2f ms (static) to %.2f ms (adaptive), %+.1f%%. "
                    "UDP loss changed from %.1f%% to %.1f%%." % (before, after, change, loss_before, loss_after)
                )
        lines.append("")
    minimum = per_run[per_run["mode"] == "adaptive"]["min_priority_alloc_kbps"].min()
    lines.append("## Safety checks")
    lines.append("")
    lines.append("- Lowest priority-slice allocation seen in any adaptive run: %d kbps." % minimum)
    lines.append("- Runs recorded: %d (%d static, %d adaptive)." % (
        len(per_run),
        int((per_run["mode"] == "static").sum()),
        int((per_run["mode"] == "adaptive").sum()),
    ))
    lines.append("")
    return "\n".join(lines)


def main():
    per_run = analysis.load_runs()
    summary = analysis.build_summary(per_run)
    from experiments.plot_results import scenario_titles

    titles = scenario_titles()
    with open(OUTPUT_PATH, "w") as handle:
        handle.write(build_markdown(summary, per_run, titles))
    print(OUTPUT_PATH)


if __name__ == "__main__":
    main()
