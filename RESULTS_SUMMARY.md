# Results summary

Every number below comes from `results/per_run.csv` and `results/summary.csv`, produced by `./run_experiments.sh`. Values are mean ± standard deviation over 3 repetitions.

## Steady load

| Mode | Mean RTT (ms) | p95 RTT (ms) | Jitter (ms) | UDP loss (%) | Ping loss (%) | Real-time thr (Mbps) | Best-effort thr (Mbps) | Bulk thr (Mbps) | Link util (%) | Reallocations |
|---|---|---|---|---|---|---|---|---|---|---|
| static | 0.03 ± 0.00 | 0.05 ± 0.00 | 0.02 ± 0.00 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.01 ± 0.00 | 2.05 ± 0.00 | 3.06 ± 0.00 | 71.2 ± 0.1 | 0.0 ± 0.0 |
| adaptive | 0.03 ± 0.00 | 0.05 ± 0.00 | 0.01 ± 0.00 | 0.0 ± 0.0 | 0.0 ± 0.0 | 2.01 ± 0.00 | 2.04 ± 0.00 | 3.06 ± 0.00 | 71.1 ± 0.1 | 0.0 ± 0.0 |

Mean RTT changed from 0.03 ms (static) to 0.03 ms (adaptive), +4.0%. UDP loss changed from 0.0% to 0.0%.

## Real-time burst, bulk idle

| Mode | Mean RTT (ms) | p95 RTT (ms) | Jitter (ms) | UDP loss (%) | Ping loss (%) | Real-time thr (Mbps) | Best-effort thr (Mbps) | Bulk thr (Mbps) | Link util (%) | Reallocations |
|---|---|---|---|---|---|---|---|---|---|---|
| static | 106.48 ± 8.07 | 331.00 ± 0.00 | 0.52 ± 0.01 | 30.0 ± 0.0 | 30.5 ± 2.4 | 2.55 ± 0.00 | 0.66 ± 0.00 | 0.00 ± 0.00 | 32.0 ± 0.0 | 0.0 ± 0.0 |
| adaptive | 19.30 ± 0.98 | 162.70 ± 26.15 | 0.33 ± 0.01 | 1.2 ± 0.0 | 1.0 ± 0.3 | 3.60 ± 0.00 | 0.66 ± 0.00 | 0.00 ± 0.00 | 42.5 ± 0.0 | 11.0 ± 0.0 |

Mean RTT changed from 106.48 ms (static) to 19.30 ms (adaptive), -81.9%. UDP loss changed from 30.0% to 1.2%.

## All slices busy

| Mode | Mean RTT (ms) | p95 RTT (ms) | Jitter (ms) | UDP loss (%) | Ping loss (%) | Real-time thr (Mbps) | Best-effort thr (Mbps) | Bulk thr (Mbps) | Link util (%) | Reallocations |
|---|---|---|---|---|---|---|---|---|---|---|
| static | 135.74 ± 6.88 | 331.00 ± 0.00 | 0.71 ± 0.02 | 17.8 ± 0.0 | 24.2 ± 2.7 | 2.77 ± 0.00 | 2.99 ± 0.00 | 3.96 ± 0.00 | 96.1 ± 0.1 | 0.0 ± 0.0 |
| adaptive | 140.08 ± 2.11 | 331.00 ± 0.00 | 0.72 ± 0.03 | 17.8 ± 0.0 | 22.6 ± 0.8 | 2.77 ± 0.00 | 2.99 ± 0.00 | 3.96 ± 0.00 | 96.2 ± 0.1 | 1.0 ± 0.0 |

Mean RTT changed from 135.74 ms (static) to 140.08 ms (adaptive), +3.2%. UDP loss changed from 17.8% to 17.8%.

## Alternating bursts

| Mode | Mean RTT (ms) | p95 RTT (ms) | Jitter (ms) | UDP loss (%) | Ping loss (%) | Real-time thr (Mbps) | Best-effort thr (Mbps) | Bulk thr (Mbps) | Link util (%) | Reallocations |
|---|---|---|---|---|---|---|---|---|---|---|
| static | 78.23 ± 2.77 | 330.67 ± 0.58 | 0.49 ± 0.03 | 25.1 ± 0.0 | 21.5 ± 0.8 | 2.43 ± 0.00 | 0.65 ± 0.00 | 0.84 ± 0.00 | 39.2 ± 0.1 | 0.0 ± 0.0 |
| adaptive | 20.43 ± 0.89 | 195.03 ± 0.25 | 0.19 ± 0.01 | 2.2 ± 0.1 | 2.6 ± 0.5 | 3.17 ± 0.00 | 0.73 ± 0.01 | 0.79 ± 0.00 | 46.9 ± 0.1 | 10.0 ± 0.0 |

Mean RTT changed from 78.23 ms (static) to 20.43 ms (adaptive), -73.9%. UDP loss changed from 25.1% to 2.2%.

## Safety checks

- Lowest priority-slice allocation seen in any adaptive run: 3000 kbps.
- Runs recorded: 24 (12 static, 12 adaptive).
