import time

import pytest

from slicing.config import load_config
from tests.integration.helpers import BE_TCP_PORT, BULK_TCP_PORT, RT_UDP_PORT, Emulation, queue_counters, sample_state

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def emulation():
    instance = Emulation("static")
    instance.start()
    yield instance
    instance.stop()


def test_controller_and_switches_are_ready(emulation):
    state = emulation.client.state()
    assert state["ready"]
    assert state["mode"] == "static"
    assert sorted(state["switches"]) == [1, 2]


def test_all_hosts_reach_each_other(emulation):
    assert emulation.net.pingAll() == 0.0


def test_each_slice_lands_in_its_own_queue(emulation):
    before = queue_counters()
    emulation.net.get("h1").cmd("ping -c 6 -i 0.2 10.0.0.2")
    after_ping = queue_counters()
    assert after_ping[1]["bytes"] - before[1]["bytes"] > 400
    assert after_ping[2]["bytes"] - before[2]["bytes"] < 5000
    assert after_ping[3]["bytes"] - before[3]["bytes"] < 5000

    emulation.server("h4", BE_TCP_PORT)
    time.sleep(0.5)
    emulation.client_flow("h3", "10.0.0.4", BE_TCP_PORT, 3).wait(timeout=15)
    after_besteffort = queue_counters()
    assert after_besteffort[2]["bytes"] - after_ping[2]["bytes"] > 100000
    assert after_besteffort[3]["bytes"] - after_ping[3]["bytes"] < 8000

    emulation.server("h6", BULK_TCP_PORT)
    time.sleep(0.5)
    emulation.client_flow("h5", "10.0.0.6", BULK_TCP_PORT, 3).wait(timeout=15)
    after_bulk = queue_counters()
    assert after_bulk[3]["bytes"] - after_besteffort[3]["bytes"] > 100000
    assert after_bulk[2]["bytes"] - after_besteffort[2]["bytes"] < 8000


def test_static_rates_stay_constant_and_throughput_matches(emulation):
    config = load_config()
    emulation.client.reset()
    emulation.start_saturating_traffic(34)
    time.sleep(6)
    samples = sample_state(emulation.client, 24)
    for sample in samples:
        assert sample["allocation_kbps"] == config.base_kbps
    assert emulation.client.state()["events_count"] == 0

    measured = {name: [] for name in config.slices}
    for sample in samples:
        latest = sample["latest"]
        for name in config.slices:
            measured[name].append(latest["smoothed_kbps"][name])
    for name in config.slices:
        mean = sum(measured[name]) / len(measured[name])
        configured = config.base_kbps[name]
        assert configured * 0.85 <= mean <= configured * 1.12, (name, mean, configured)


def test_inspector_shows_real_rules_queues_and_analysis(emulation):
    from slicing import inspect_tools
    from slicing.config import load_config

    import subprocess

    config = load_config()
    subprocess.run(["pkill", "-9", "-f", "iperf3"], capture_output=True)
    time.sleep(2)
    emulation.client.reset()
    emulation.start_saturating_traffic(14)
    time.sleep(9)
    collected = inspect_tools.collect(config)
    classifying = [flow for flow in collected["flows"] if flow["queue"] is not None]
    assert len(classifying) >= 2 * len(config.slices)
    assert any(flow["packets"] > 100 for flow in classifying)
    queues = {item["queue"]: item for item in collected["classes"]}
    for name in config.slices:
        item = queues[config.queue_ids[name]]
        assert item["rate_bps"] == config.base_kbps[name] * 1000
        assert item["sent_bytes"] > 0
    assert queues[config.queue_ids["realtime"]]["dropped"] > 0
    state = emulation.client.state()
    analysis = state["analysis"]
    assert analysis is not None and analysis["acting"] is False
    assert {row["name"] for row in analysis["slices"]} == set(config.slices)
    assert state["latest"]["host_kbps"]["h1"] > 500
