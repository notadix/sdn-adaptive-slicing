import subprocess
import time

import pytest

from slicing.config import load_config
from slicing.queues import QueueManager
from tests.integration.helpers import BE_TCP_PORT, BULK_TCP_PORT, RT_UDP_PORT, Emulation, sample_state

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def emulation():
    instance = Emulation("adaptive")
    instance.start()
    yield instance
    instance.stop()


def test_realtime_burst_moves_bandwidth_and_throughput_follows(emulation):
    config = load_config()
    emulation.client.set_mode("adaptive")
    emulation.client.reset()
    emulation.server("h2", RT_UDP_PORT)
    time.sleep(0.6)
    emulation.client_flow("h1", "10.0.0.2", RT_UDP_PORT, 30, udp_mbps=5)

    samples = sample_state(emulation.client, 26)
    allocations = [sample["allocation_kbps"]["realtime"] for sample in samples]
    assert allocations[0] == config.base_kbps["realtime"]
    assert max(allocations) > config.base_kbps["realtime"] + config.step_kbps - 1

    for sample in samples:
        assert sample["allocation_kbps"]["realtime"] >= config.floor_kbps["realtime"]
        assert sum(sample["allocation_kbps"].values()) == config.capacity_kbps
        for name in config.slices:
            assert sample["allocation_kbps"][name] >= config.floor_kbps[name]

    early = [s["latest"]["smoothed_kbps"]["realtime"] for s in samples[:3] if s["latest"]]
    late = [s["latest"]["smoothed_kbps"]["realtime"] for s in samples[-4:] if s["latest"]]
    assert sum(late) / len(late) > sum(early) / len(early) * 1.2
    assert sum(late) / len(late) > config.base_kbps["realtime"] * 1.2
    assert emulation.client.state()["events_count"] >= 1


def test_queue_rate_in_ovs_matches_controller_allocation(emulation):
    config = load_config()
    state = emulation.client.state()
    manager = QueueManager(config)
    port = config.bottleneck_port
    qos = subprocess.run(
        ["ovs-vsctl", "get", "port", port, "qos"], capture_output=True, text=True
    ).stdout.strip()
    queues_text = subprocess.run(
        ["ovs-vsctl", "get", "qos", qos, "queues"], capture_output=True, text=True
    ).stdout
    from slicing.queues import parse_queue_uuids

    manager.queue_uuids = parse_queue_uuids(queues_text, config)
    assert manager.read_rates() == state["allocation_kbps"]


def test_static_mode_switch_restores_base_allocation(emulation):
    config = load_config()
    emulation.client.set_mode("static")
    state = emulation.client.state()
    assert state["mode"] == "static"
    assert state["allocation_kbps"] == config.base_kbps
    emulation.client.set_mode("adaptive")
