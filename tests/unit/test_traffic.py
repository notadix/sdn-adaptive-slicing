import copy

import pytest

from emulation import traffic
from slicing import layout
from slicing.config import load_config
from slicing.network import load_network


@pytest.fixture(scope="module")
def document():
    return traffic.load_scenarios()


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def network(config):
    return load_network(slice_names=config.slices)


def test_all_scenarios_present(document):
    assert set(document["scenarios"]) == {"steady", "realtime_burst", "all_busy", "alternating"}


def test_built_in_scenarios_are_valid_for_the_default_network(document, network, config):
    for name, scenario in document["scenarios"].items():
        assert traffic.validate_scenario(scenario, network, config) == [], name


def test_expansion_is_deterministic(document, network, config):
    scenario = document["scenarios"]["realtime_burst"]
    first = traffic.expand_flows(scenario, document["seed"], network, config)
    second = traffic.expand_flows(scenario, document["seed"], network, config)
    assert first == second
    assert first != traffic.expand_flows(scenario, document["seed"] + 1, network, config)


def test_flows_get_unique_ports_in_their_slice_block(document, network, config):
    for scenario in document["scenarios"].values():
        flows = traffic.expand_flows(scenario, document["seed"], network, config)
        ports = [flow["port"] for flow in flows]
        assert len(ports) == len(set(ports))
        for flow in flows:
            base = layout.port_block_base(config.slices.index(flow["slice"]), flow["protocol"])
            assert base <= flow["port"] < base + layout.PORT_BLOCK_SIZE
            assert flow["start"] + flow["duration"] <= scenario["duration_s"] + 0.5


def custom_scenario():
    return {
        "title": "Mine",
        "duration_s": 30,
        "flows": [
            {"id": "a", "src": "h1", "dst": "h4", "slice": "bulk", "protocol": "tcp", "rate_mbps": None,
             "start": 0, "duration": 20},
            {"id": "b", "src": "h3", "dst": "h2", "slice": "realtime", "protocol": "udp", "rate_mbps": 1.5,
             "start": 5, "duration": 10},
        ],
    }


def test_custom_scenario_with_any_host_pairing_is_valid(network, config):
    assert traffic.validate_scenario(custom_scenario(), network, config) == []


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda s: s["flows"][0].update(src="h2"), "must be on the left side"),
        (lambda s: s["flows"][0].update(dst="h1"), "must be on the right side"),
        (lambda s: s["flows"][0].update(src="h99"), "unknown sender"),
        (lambda s: s["flows"][0].update(slice="gold"), "slice"),
        (lambda s: s["flows"][0].update(protocol="icmp"), "protocol"),
        (lambda s: s["flows"][1].update(rate_mbps=None), "udp flows need a rate"),
        (lambda s: s["flows"][0].update(duration=100), "ends after the scenario"),
        (lambda s: s["flows"][0].update(start=-1), "start"),
        (lambda s: s["flows"][1].update(id="a"), "duplicate flow id"),
        (lambda s: s.update(flows=[]), "at least one"),
        (lambda s: s.update(duration_s=1), "duration_s"),
        (lambda s: s.update(probe={"src": "h2", "dst": "h1"}), "probe"),
    ],
)
def test_invalid_scenarios_are_rejected_with_a_clear_message(network, config, mutate, message):
    scenario = copy.deepcopy(custom_scenario())
    mutate(scenario)
    problems = traffic.validate_scenario(scenario, network, config)
    assert problems and any(message in problem for problem in problems), problems


def test_expand_flows_refuses_invalid_scenario(network, config):
    scenario = custom_scenario()
    scenario["flows"][0]["src"] = "h2"
    with pytest.raises(traffic.ScenarioError):
        traffic.expand_flows(scenario, 1, network, config)


def test_probe_defaults_to_the_priority_slice_flow(network, config):
    scenario = custom_scenario()
    assert traffic.choose_probe(scenario, network, config) == ("h3", "h2")
    scenario["probe"] = {"src": "h5", "dst": "h6"}
    assert traffic.choose_probe(scenario, network, config) == ("h5", "h6")


def test_probe_falls_back_to_first_flow_without_priority_traffic(network, config):
    scenario = custom_scenario()
    scenario["flows"] = scenario["flows"][:1]
    assert traffic.choose_probe(scenario, network, config) == ("h1", "h4")


def test_ping_line_parsing():
    line = "64 bytes from 10.0.0.2: icmp_seq=12 ttl=64 time=3.41 ms"
    assert traffic.parse_ping_line(line) == (12, 3.41)
    assert traffic.parse_ping_line("PING 10.0.0.2") is None


def test_iperf_event_parsing():
    line = (
        '{"event":"interval","data":{"streams":[],"sum":{"packets":100,"lost_packets":5,'
        '"jitter_ms":1.5,"bits_per_second":2000000}}}'
    )
    parsed = traffic.parse_iperf_event(line)
    assert parsed == {"packets": 100, "lost_packets": 5, "jitter_ms": 1.5, "throughput_mbps": 2.0}
    assert traffic.parse_iperf_event('{"event":"start","data":{}}') is None
    assert traffic.parse_iperf_event("garbage") is None


def test_percentile():
    assert traffic.percentile([], 0.95) == 0.0
    assert traffic.percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert traffic.percentile([10], 0.95) == 10


def test_client_command_targets_the_receiver_and_slice_block(document, network, config):
    flows = traffic.expand_flows(document["scenarios"]["steady"], document["seed"], network, config)
    realtime = [flow for flow in flows if flow["slice"] == "realtime"][0]
    command = traffic.client_command(realtime, 1200, network)
    assert "-u" in command and "10.0.0.2" in command
    assert str(layout.port_block_base(0, "udp")) in command


def test_summary_of_empty_run_is_safe(config):
    summary = traffic.summarize_run([], 0, [], [], [], config)
    assert summary["rtt_mean_ms"] == 0.0
    assert summary["udp_loss_pct"] == 0.0
    assert summary["min_priority_alloc_kbps"] == config.floor_kbps[config.priority_slice]
