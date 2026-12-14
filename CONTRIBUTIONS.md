# Contributions

Project: Reducing Latency using Adaptive SDN Slicing compared to Static Slicing in Multi-Service Networks
Course: BITE305L Computer Networks, Vellore Institute of Technology (VIT)

Fill in the Member and Description columns once the work has been divided. Nothing here is pre-assigned.

| Part | Files / folders | Member | Description |
| --- | --- | --- | --- |
| Environment setup and verification | `setup.sh`, `README.md` | | |
| Network and slice definition, validation | `slicing/network.py`, `slicing/config.py`, `slicing/layout.py`, `config/network.json`, `config/slicing.json` | | |
| Topology and emulation | `emulation/topology.py`, `emulation/cleanup.py` | | |
| Controller and queue configuration | `controller/base_controller.py`, `controller/static_controller.py`, `controller/adaptive_controller.py`, `slicing/queues.py` | | |
| Adaptive algorithm | `slicing/algorithm.py` | | |
| Traffic scenarios and runner | `emulation/traffic.py`, `emulation/scenario_runner.py`, `emulation/controller_client.py`, `emulation/controller_process.py`, `config/scenarios.json` | | |
| Experiments, analysis and graphs | `experiments/run_all.py`, `experiments/analysis.py`, `experiments/plot_results.py`, `experiments/results_summary.py`, `run_experiments.sh`, `make_graphs.sh`, `results/` | | |
| Dashboard backend | `dashboard/backend/app.py`, `dashboard/backend/workspace.py`, `dashboard/backend/runs.py`, `dashboard/backend/supervisor.py` | | |
| Dashboard live view | `dashboard/frontend/index.html`, `dashboard/frontend/style.css`, `dashboard/frontend/app.js`, `dashboard/frontend/topology.js`, `dashboard/frontend/devices.js` | | |
| Dashboard slicing and guide tabs | `dashboard/frontend/slicing.js`, `slicing/inspect_tools.py` | | |
| Dashboard design tab and canvas | `dashboard/frontend/designer.js`, `dashboard/frontend/canvas.js`, `config/templates.json` | | |
| Demo launcher | `run_demo.sh`, `stop_demo.sh`, `start_demo_from_windows.bat` | | |
| Unit tests | `tests/unit/` | | |
| Integration tests | `tests/integration/` | | |
| Dashboard tests | `tests/dashboard/` | | |
| Documentation and results summary | `README.md`, `RESULTS_SUMMARY.md` | | |
