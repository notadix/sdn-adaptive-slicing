# Reducing Latency using Adaptive SDN Slicing compared to Static Slicing in Multi-Service Networks

Working title: Adaptive SDN-Based Network Slicing with Dynamic Bandwidth Reallocation

Team: Aditya Roy, Snigda Chandanala, Rishik Grandhi.

Vellore Institute of Technology (VIT), BITE305L Computer Networks, course-based project.
Domain: Software-Defined Networking (SDN) and QoS management.
Keywords: SDN, Network Slicing, QoS, Dynamic Bandwidth Allocation, OpenFlow, Mininet, Ryu.

## What this project is

A general SDN slicing laboratory. Any number of PCs share one bottleneck link between two OpenFlow switches. Traffic is split into 2 to 5 slices, each with its own Open vSwitch queue. A Ryu controller either keeps the split fixed (**static**) or moves bandwidth from idle slices to congested ones (**adaptive**). You can design the network, define your own traffic, change every algorithm setting, and compare the two modes on exactly the same traffic.

The default design, used for the recorded experiments, has 6 PCs and 3 slices:

| Slice | Typical traffic | Starting share |
| --- | --- | --- |
| Real-time (priority) | UDP and ping, latency sensitive | 30% |
| Best-effort | web-like TCP | 30% |
| Bulk | long heavy TCP | 40% |

Honest scope note: network slicing and static QoS are established techniques. The only contribution here is the dynamic reallocation heuristic (trigger rule, step size, hysteresis and cooldown, floors) and its evaluation against static slicing in an emulated network. All results come from Mininet emulation inside WSL2, not from real hardware.

## What you can customise

Everything below can be done from the **Design** tab of the dashboard, with no code.

| You can change | How | Takes effect |
| --- | --- | --- |
| Devices: add, remove, rename, choose a type (PC, laptop, server, IP phone, camera), choose the slice, move between sender and receiver side, reorder | Network canvas: pick a device in the palette, click the canvas, drag to rearrange or drop it on the other side; click a device to edit it | on Apply (controller restarts) |
| Bottleneck link capacity (1 to 1000 Mbps) | Slices card | on Apply |
| Number of slices (2 to 5), names, colours, starting shares, which one is the priority slice | Slices card | on Apply |
| Whole designs | Templates (campus, small office, game night), Export design, Import design | on Apply |
| Algorithm settings: thresholds, step size, cooldown, smoothing, polling period, floors, smallest move | Algorithm settings card | immediately, while running |
| Traffic: which device sends to which, slice, TCP or UDP, rate, start time, length, bursty on/off | Traffic builder | when you run or save |
| Which pair is used for the latency probe | Traffic builder, Latency probe | per run |
| Run mode | Static, Adaptive, or Compare (runs both on identical traffic and overlays the results) | per run |

Rules the tool enforces, with a clear message when you break one: devices named `h1` to `h250` (the number becomes the IP `10.0.0.N`), at most 12 devices per side, senders on the left and receivers on the right (only left to right traffic crosses the shaped bottleneck), exactly one priority slice, starting shares adding up to 100% and never below the floors, UDP flows need a rate, flows must fit inside the scenario length (5 to 300 s, up to 60 flows).

## See how slicing happens

The **Slicing** tab shows the real system, not a drawing of it:

* **How a packet is sliced**: senders, the OpenFlow classifier on switch s1 (with the port blocks each slice owns), one queue per slice with its limit, usage, waiting packets and drops, and the bottleneck link. A five-step plain-language walk-through below it uses the live numbers.
* **Why the controller does what it does**: for each slice the utilisation against the idle and congested thresholds, its own share and floor, and a sentence explaining the current decision (what it moved, what it is waiting for, or why it cannot move anything). In static mode it says what adaptive would do.
* **Allocation over time**: stacked chart of every reallocation.
* **Classifier**: the actual OpenFlow rules read from the switch with their packet and byte hit counters.
* **Queues**: the actual Linux HTB classes on the bottleneck port: rate limit, bytes sent, packets waiting, drops.
* **Flows of the current run**: each flow, the port it uses, the queue it lands in, and whether it is waiting, sending or finished.

The **Guide** tab explains the architecture and the six steps from emulation to comparison, with live facts.

## How it works

### Slicing
* One shared bottleneck: the link s1-s2 is a plain Mininet link. All shaping is done by Open vSwitch `linux-htb` QoS on the s1 egress port toward s2 (`s1-eth32`), with the link capacity as the parent rate and one queue per slice. No `TCLink` shaping is used, so tc and OVS never conflict.
* Classification: OpenFlow 1.3 flow rules on s1 use the `set_queue` action. ICMP (ping) follows the slice of the PC that sends it, so a latency probe measures the queue of its own slice. Each slice owns a block of 64 UDP ports and a block of 64 TCP ports; matching traffic goes to that slice's queue. Anything else falls back to the slice of its source PC.
* Hard partition: each queue's `min-rate` and `max-rate` are set to the same value, so allocations always add up to exactly the link capacity and an idle slice's bandwidth is genuinely wasted in static mode. That is the problem adaptive mode addresses.
* Reallocation is a runtime change of those queue rates in one atomic `ovs-vsctl` transaction, verified with the kernel HTB classes and by measuring throughput before and after a change.
* Statistics come from standard OpenFlow requests: queue statistics (throughput per slice from `tx_bytes`, congestion from `tx_errors`) and port statistics (throughput per PC).
* OpenFlow meters were not used because OVS queues give per-queue rates that can be changed at runtime and are visible in OVS and in `tc`.
* Datapath: the kernel datapath works in this WSL2 kernel, so the userspace datapath is not needed.

### The adaptive algorithm (`slicing/algorithm.py`)
Every poll (default 1 s) the controller computes each slice's smoothed throughput and its utilisation = throughput / allocated rate. A slice is **congested** above the high threshold (default 85%) or when it is dropping packets, and **idle** below the low threshold (default 40%). Then `decide(state, config)`, a pure function that needs no Mininet, picks at most one move, trying these rules in order:

1. **Take back**: a congested slice that is below its own starting share takes bandwidth from any slice holding more than its own share (even a busy one), never taking that slice below its own share.
2. **Borrow**: a congested slice takes one step (default 20% of the link) from the idle slice with the most headroom; the priority slice is served first.
3. **Priority**: if the priority slice is still congested and no slice is idle, it takes borrowed bandwidth (above their own share) from a busy slice, never below that slice's own share.

Safety: the priority slice never drops below its floor (default 20%), every other slice never below a hard floor (default 5%), the total always equals the link capacity, and no queue is ever set to zero. A cooldown (default 2 s) and the gap between the two thresholds prevent flapping. Every decision carries the rule that fired and a plain-language reason, which the dashboard shows.

## Folder map

| Path | What it holds |
| --- | --- |
| `setup.sh` | installs and verifies everything, prints a pass/fail checklist, safe to run repeatedly |
| `run_demo.sh`, `stop_demo.sh` | start and stop the dashboard (which also starts and supervises the controller) |
| `run_experiments.sh`, `make_graphs.sh`, `run_tests.sh` | experiments, graphs and summary, test suite |
| `slicing/` | `algorithm.py` (pure `decide()` and `evaluate()`), `config.py` (slice and parameter validation), `network.py` (device layout validation), `queues.py` (OVS queue commands), `inspect_tools.py` (parsers for the live flow table and queue statistics), `layout.py` (fixed constants) |
| `controller/` | Ryu apps: `base_controller.py`, `static_controller.py`, `adaptive_controller.py` |
| `emulation/` | Mininet topology builder, traffic scenarios and validation, scenario runner, cleanup |
| `experiments/` | experiment runner, analysis, plotting, results summary |
| `dashboard/backend/` | Flask backend: `app.py` (API), `workspace.py` (saved design and scenarios), `runs.py` (run queue), `supervisor.py` (controller supervisor) |
| `dashboard/frontend/` | `index.html`, `style.css`, `app.js` (live view), `slicing.js` (Slicing and Guide tabs), `designer.js` (Design tab), `canvas.js` (drag-and-drop editor), `devices.js` (device icons), `topology.js` (live Packet Tracer style diagram), bundled Chart.js |
| `config/slicing.json`, `config/network.json`, `config/scenarios.json`, `config/templates.json` | defaults for slices and algorithm, devices, the four built-in scenarios, and three ready-made designs |
| `runtime/` | created on first use: your saved design, saved scenarios, live data, comparison runs |
| `tests/unit`, `tests/integration`, `tests/dashboard` | test suite |
| `results/` | per-run folders, `per_run.csv`, `summary.csv`, `figures/` |

## Running it from Windows

Everything runs inside WSL2 (Ubuntu) as root. Mininet, Open vSwitch and Ryu are never run in PowerShell. The project lives in the Linux filesystem at `/root/sdn-slicing-project`, not under `/mnt/c` or `/mnt/d` (that is slow and breaks permissions).

All commands below are typed in a Windows PowerShell or Command Prompt window. `Ubuntu` is the WSL distribution name shown by `wsl --list`; replace it if yours differs.

### 1. One-time: put the project inside WSL

```powershell
wsl -d Ubuntu -u root -- bash -c "rm -rf /root/sdn-slicing-project && cp -r '/mnt/d/clo sem 5 project/cn project/sdn-slicing-project' /root/sdn-slicing-project && find /root/sdn-slicing-project -name '*.sh' -exec sed -i 's/\r$//' {} + && chmod +x /root/sdn-slicing-project/*.sh"
```

Adjust the `/mnt/d/...` path to wherever the folder is. The `sed` part removes Windows line endings from the shell scripts.

### 2. One-time: install and verify

```powershell
wsl -d Ubuntu -u root --cd /root/sdn-slicing-project -- ./setup.sh
```

It installs Mininet, Open vSwitch, iperf3 and tshark with `apt`, builds a Python 3.9 environment at `~/ryu-env` (Ryu needs an old Python, fetched with `uv`), and prints a checklist. Every line must say `PASS` and the last line must say `SETUP OK`.

### 3. Tests

```powershell
wsl -d Ubuntu -u root --cd /root/sdn-slicing-project -- ./run_tests.sh -v
```

About 8 minutes. Unit tests need no Mininet. Integration and dashboard tests start real emulations (including an 8-PC, 4-slice network), so stop the demo first.

### 4. Experiments, graphs and results

```powershell
wsl -d Ubuntu -u root --cd /root/sdn-slicing-project -- ./run_experiments.sh --repetitions 3 --fresh
wsl -d Ubuntu -u root --cd /root/sdn-slicing-project -- ./make_graphs.sh
```

About 25 minutes (24 runs). They always use the default design in `config/`, never your saved design. Outputs: `results/per_run.csv`, `results/summary.csv`, raw files per run in `results/runs/`, graphs in `results/figures/`, and `RESULTS_SUMMARY.md`.

To copy results back to Windows:

```powershell
wsl -d Ubuntu -u root -- bash -c "cp -r /root/sdn-slicing-project/results '/mnt/d/clo sem 5 project/cn project/sdn-slicing-project/'"
```

### 5. The dashboard

```powershell
wsl -d Ubuntu -u root --cd /root/sdn-slicing-project -- ./run_demo.sh
```

(or double-click `start_demo_from_windows.bat`). When it prints `Demo is ready`, open **http://localhost:5050** in the Windows browser. WSL2 forwards localhost automatically. Press Ctrl+C in that window to stop, or run `./stop_demo.sh` from another terminal; both remove every Mininet, OVS QoS, iperf3, ping and controller process. The dashboard starts the Ryu controller itself and restarts it if it ever crashes. Do not run another controller or `./run_experiments.sh` at the same time.

**Live tab**: topology drawn like a Packet Tracer view (device icons, names, switches, link lights, animated packets). Link rates are measured per switch port and per queue. Also: allocation bar with the priority floor marked, throughput per slice, latency chart, reallocation log, service-quality numbers, and the static-vs-adaptive comparison. Pick Static, Adaptive or Compare, then click a scenario. Saved scenarios show a × to delete them.

**Slicing tab**: how slicing is happening (see above). **Design tab**: templates, network canvas, slices, algorithm settings, traffic builder, controller. **Guide tab**: what was built and how it works.

**Best demo order**

1. Static, then "Real-time burst, bulk idle": the real-time slice hits its wall, latency jumps to a few hundred ms and packet loss appears while bulk sits idle.
2. Adaptive, same scenario: bandwidth visibly moves to real-time and latency stays low.
3. Compare on "Alternating bursts" to get both runs and the overlay automatically.
4. In Design, add two PCs and a fourth slice, Apply, build a traffic flow between the new PCs, and press Compare both modes.
5. Finish with "All slices busy" to show honestly that adaptive cannot help when nothing is idle.

## Custom design from files (optional)

The Design tab writes `runtime/network.json` and `runtime/slicing.json`; you can also edit the defaults in `config/`.

`config/network.json`:

```json
{"hosts": [{"name": "h1", "side": "left", "slice": "realtime"}, {"name": "h2", "side": "right", "slice": "realtime"}]}
```

`config/slicing.json` holds `link_capacity_kbps`, the algorithm settings and the list of slices (`name`, `label`, `color`, `base_share`, `priority`). A scenario is `{"title", "duration_s", "flows": [...], "probe": {"src","dst"}}` where each flow is `{"id","src","dst","slice","protocol","rate_mbps","start","duration","on_off"}`. See `config/scenarios.json` for four complete examples.

## Dashboard API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/status`, `GET /api/stream` | snapshot and Server-Sent Events stream (1 per second) |
| `GET /api/network`, `POST /api/network`, `POST /api/network/reset` | read, apply and restore the design |
| `POST /api/params` | change algorithm settings live |
| `GET /api/inspect` | live OpenFlow rules with hit counters and HTB queue statistics |
| `GET /api/templates`, `POST /api/templates/apply`, `GET /api/export`, `POST /api/import` | templates and design export or import |
| `GET /api/scenarios`, `POST /api/scenarios/custom`, `DELETE /api/scenarios/custom/<id>` | list, save, delete scenarios |
| `POST /api/scenario` | run a scenario (`mode`: static, adaptive or both; by `scenario` id or an inline `definition`) |
| `POST /api/mode`, `POST /api/stop`, `POST /api/reset`, `POST /api/controller` | mode, stop, reset, start/stop/restart controller |
| `GET /api/comparison?scenario=<id>`, `GET /api/results`, `GET /api/history` | comparison series, recorded experiment table, controller history |

## Results at a glance

Recorded experiments with the default design, mean of 3 repetitions per cell (full tables with standard deviations and every other metric are in `RESULTS_SUMMARY.md`, raw data in `results/`).

| Scenario | Mean RTT static | Mean RTT adaptive | UDP loss static | UDP loss adaptive | Reallocations |
| --- | --- | --- | --- | --- | --- |
| Steady load | 0.03 ms | 0.03 ms | 0.0% | 0.0% | 0 |
| Real-time burst, bulk idle | 106.5 ms | 19.3 ms | 30.0% | 1.2% | 11.0 |
| All slices busy | 135.7 ms | 140.1 ms | 17.8% | 17.8% | 1.0 |
| Alternating bursts | 78.2 ms | 20.4 ms | 25.1% | 2.2% | 10.0 |

Adaptive slicing clearly helps when some slice is idle, and makes no measurable difference when every slice is saturated (nothing to take; the small +3% there is noise within the run-to-run spread). With on/off best-effort traffic the controller moves bandwidth back and forth between best-effort and real-time every few seconds; this is visible in the reallocation log. The real-time allocation never fell below its 2 Mbps floor.

## Troubleshooting (problems that actually occurred)

| Symptom | Cause and fix |
| --- | --- |
| `ModuleNotFoundError: oslo` or Ryu reports version 2.2 | pip picked an ancient `ryu` release because the 4.34 sdist failed to build with modern setuptools. `setup.sh` pins `setuptools==58.0.0` and installs `ryu==4.34` with `--no-build-isolation`. |
| Ryu fails on Python 3.12+ | Ryu needs Python 3.8/3.9 and `eventlet==0.30.2`. Ubuntu 26.04 ships Python 3.14, so `setup.sh` downloads Python 3.9 with `uv` into `~/ryu-env`. |
| `AttributeError: 'list' object has no attribute 'put'` in Ryu | a Ryu app attribute named `events` collides with Ryu's own event queue. The project uses `realloc_events`. |
| UDP sender never exceeds the queue rate and shows 0% loss | the sender's socket buffer made it block instead of dropping. The runner raises `net.core.wmem_max` and passes `-w 4M` to iperf3 so the bottleneck, not the local socket, causes loss. |
| `mn -c` stopped the controller | Mininet's cleanup kills `ryu-manager`. Run it only through `./stop_demo.sh`. |
| `Access is denied` writing to `\\wsl$\Ubuntu\root\...` | root-owned folders are not writable from Windows. Edit files on a Windows drive and copy them in with the command in step 1. |
| `bad interpreter: /bin/bash^M` | Windows line endings in `.sh` files. Run the `sed -i 's/\r$//'` part of step 1. |
| `wsl` arguments with `/` paths get rewritten in Git Bash | use PowerShell or Command Prompt, or set `MSYS_NO_PATHCONV=1`. |
| Dashboard processes vanish when the terminal closes | use `./run_demo.sh` (keep the window open) or `./run_demo.sh --detach` (uses `setsid`). |
| Browser cannot reach `http://localhost:5050` | make sure `./run_demo.sh` printed `Demo is ready`. If it still fails, find the WSL address with `wsl hostname -I` and use `http://<that address>:5050`. |
| Hidden panel still showing | CSS `display: grid` overrides the `hidden` attribute; the stylesheet has `[hidden] { display: none !important; }`. |
| Applied design rejected | the message lists every problem (duplicate PC name, shares not 100%, two priority slices, and so on). Fix them and apply again. |
| Leftover interfaces or processes after a crash | `wsl -d Ubuntu -u root --cd /root/sdn-slicing-project -- ./stop_demo.sh` |
| Port 5050 already used | `DASHBOARD_PORT=5051 ./run_demo.sh`; the controller REST port is fixed at 8080 in `slicing/layout.py`. |

## Report and slides

- [Course project report (PDF)](docs/SDN_Slicing_Course_Project_Report.pdf), also as [Word](docs/SDN_Slicing_Course_Project_Report.docx)
- [Presentation (PowerPoint, animated)](docs/SDN_Adaptive_Slicing_Deck.pptx), also as [PDF](docs/SDN_Adaptive_Slicing_Deck.pdf)

## Limitations

* Emulation only: Mininet hosts share one machine, CPU contention in WSL2 can add jitter, and absolute latency depends on queue length (`trunk_txqueuelen`: 100 packets, about 330 ms at 3 Mbps).
* Reaction time is bounded by the 1 s polling interval, smoothing and cooldown, so the first part of every burst is served at the old allocation.
* When all slices are saturated and everyone is at their own share there is nothing to take, and adaptive behaves exactly like static.
* A non-priority slice can only borrow from idle slices or take back its own share; only the priority slice may take borrowed bandwidth from a busy slice.
* With on/off traffic in a lightly loaded slice, bandwidth can move back and forth every few seconds. The floors still hold; this is a limit of the simple threshold rule.
* One bottleneck, two switches, and shaping in one direction (left to right) only. The device canvas edits endpoints, not switches or cables.
* The algorithm settings were tuned once, on the default 6-device design with two of the four built-in scenarios; the recorded adaptive numbers for those two are therefore somewhat favourable.
