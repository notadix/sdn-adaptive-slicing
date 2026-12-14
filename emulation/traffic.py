import json
import os
import random
import re

from slicing import layout
from slicing.config import PROJECT_ROOT

SCENARIOS_PATH = os.path.join(PROJECT_ROOT, "config", "scenarios.json")

PING_PATTERN = re.compile(r"icmp_seq=(\d+)\s+ttl=\d+\s+time=([0-9.]+)\s*ms")
SCENARIO_ID = re.compile(r"^[a-z][a-z0-9_]{1,31}$")

MAX_DURATION_S = 300
MAX_FLOWS = 60
FLOW_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")


class ScenarioError(ValueError):
    pass


def load_scenarios(path=None):
    path = path or SCENARIOS_PATH
    with open(path, "r") as handle:
        document = json.load(handle)
    scenarios = document.get("scenarios")
    if not isinstance(scenarios, dict) or not scenarios:
        raise ScenarioError("scenario file has no scenarios")
    return document


def _number(value, minimum, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if value < minimum:
        return False
    return maximum is None or value <= maximum


def validate_scenario(scenario, network, config):
    errors = []
    if not isinstance(scenario, dict):
        return ["scenario must be an object"]
    duration = scenario.get("duration_s")
    if not _number(duration, 5, MAX_DURATION_S):
        errors.append("duration_s must be between 5 and %d seconds" % MAX_DURATION_S)
        duration = None
    flows = scenario.get("flows")
    if not isinstance(flows, list) or not flows:
        errors.append("add at least one traffic flow")
        return errors
    if len(flows) > MAX_FLOWS:
        errors.append("at most %d flows are allowed" % MAX_FLOWS)
    seen = set()
    for position, flow in enumerate(flows):
        label = "flow #%d" % (position + 1)
        if not isinstance(flow, dict):
            errors.append("%s must be an object" % label)
            continue
        flow_id = flow.get("id")
        if not isinstance(flow_id, str) or not FLOW_ID.match(flow_id):
            errors.append("%s: id must be letters, digits and underscores" % label)
        elif flow_id in seen:
            errors.append("duplicate flow id %s" % flow_id)
        else:
            seen.add(flow_id)
        label = flow_id if isinstance(flow_id, str) else label
        src = network.hosts.get(flow.get("src"))
        dst = network.hosts.get(flow.get("dst"))
        if src is None:
            errors.append("%s: unknown sender %r" % (label, flow.get("src")))
        elif src.side != "left":
            errors.append("%s: sender %s must be on the left side" % (label, src.name))
        if dst is None:
            errors.append("%s: unknown receiver %r" % (label, flow.get("dst")))
        elif dst.side != "right":
            errors.append("%s: receiver %s must be on the right side" % (label, dst.name))
        if flow.get("slice") not in config.slices:
            errors.append("%s: slice %r is not one of %s" % (label, flow.get("slice"), list(config.slices)))
        protocol = flow.get("protocol")
        if protocol not in layout.PROTOCOLS:
            errors.append("%s: protocol must be tcp or udp" % label)
        rate = flow.get("rate_mbps")
        if protocol == "udp" and not _number(rate, 0.05, 1000):
            errors.append("%s: udp flows need a rate between 0.05 and 1000 Mbps" % label)
        if protocol == "tcp" and rate is not None and not _number(rate, 0.05, 1000):
            errors.append("%s: tcp rate must be empty (unlimited) or between 0.05 and 1000 Mbps" % label)
        if not _number(flow.get("start"), 0):
            errors.append("%s: start must be 0 or more" % label)
        if not _number(flow.get("duration"), 1):
            errors.append("%s: duration must be at least 1 second" % label)
        elif duration is not None and _number(flow.get("start"), 0) and flow["start"] + flow["duration"] > duration + 0.5:
            errors.append("%s: it ends after the scenario ends (%s s)" % (label, duration))
        pattern = flow.get("on_off")
        if pattern is not None:
            keys = ("on_min", "on_max", "off_min", "off_max")
            if not isinstance(pattern, dict) or not all(_number(pattern.get(key), 0.5, 60) for key in keys):
                errors.append("%s: on_off needs on_min, on_max, off_min, off_max between 0.5 and 60" % label)
            elif pattern["on_min"] > pattern["on_max"] or pattern["off_min"] > pattern["off_max"]:
                errors.append("%s: on_off minimums must not exceed maximums" % label)
    probe = scenario.get("probe")
    if probe is not None:
        source = network.hosts.get(probe.get("src")) if isinstance(probe, dict) else None
        target = network.hosts.get(probe.get("dst")) if isinstance(probe, dict) else None
        if source is None or target is None or source.side != "left" or target.side != "right":
            errors.append("probe needs a left sender and a right receiver")
    return errors


def expand_flows(scenario, seed, network, config):
    problems = validate_scenario(scenario, network, config)
    if problems:
        raise ScenarioError("; ".join(problems))
    generator = random.Random(seed)
    segments = []
    for flow in scenario["flows"]:
        pattern = flow.get("on_off")
        if not pattern:
            segments.append(dict(flow))
            continue
        cursor = float(flow["start"])
        end = float(flow["start"]) + float(flow["duration"])
        index = 0
        while cursor < end:
            on_length = generator.uniform(pattern["on_min"], pattern["on_max"])
            on_length = min(on_length, end - cursor)
            if on_length >= 1.0:
                piece = dict(flow)
                piece.pop("on_off", None)
                piece["id"] = "%s_%d" % (flow["id"], index)
                piece["start"] = round(cursor, 2)
                piece["duration"] = round(on_length, 2)
                segments.append(piece)
                index += 1
            cursor += on_length + generator.uniform(pattern["off_min"], pattern["off_max"])
    counters = {}
    for segment in segments:
        key = (segment["slice"], segment["protocol"])
        position = counters.get(key, 0)
        if position >= layout.PORT_BLOCK_SIZE:
            raise ScenarioError("too many %s flows in slice %s" % (key[1], key[0]))
        counters[key] = position + 1
        index = config.slices.index(segment["slice"])
        segment["port"] = layout.port_block_base(index, segment["protocol"]) + position
        segment["sender"] = segment["src"]
        segment["receiver"] = segment["dst"]
    segments.sort(key=lambda item: (item["start"], item["id"]))
    return segments


def choose_probe(scenario, network, config):
    probe = scenario.get("probe")
    if probe:
        return probe["src"], probe["dst"]
    for flow in scenario["flows"]:
        if flow["slice"] == config.priority_slice:
            return flow["src"], flow["dst"]
    first = scenario["flows"][0]
    return first["src"], first["dst"]


def client_command(segment, udp_payload_bytes, network):
    receiver_ip = network.hosts[segment["receiver"]].ip
    command = [
        "iperf3", "-c", receiver_ip, "-p", str(segment["port"]),
        "-t", str(max(1, int(round(segment["duration"])))),
        "--connect-timeout", "5000",
    ]
    if segment["protocol"] == "udp":
        command.extend(["-u", "-l", str(udp_payload_bytes), "-w", "4M"])
        command.extend(["-b", "%gM" % segment["rate_mbps"]])
    elif segment.get("rate_mbps"):
        command.extend(["-b", "%gM" % segment["rate_mbps"]])
    return command


def server_command(segment):
    command = ["iperf3", "-s", "-p", str(segment["port"]), "-1"]
    if segment["protocol"] == "udp":
        command.extend(["--json-stream", "-i", "1", "--forceflush"])
    return command


def parse_ping_line(line):
    match = PING_PATTERN.search(line)
    if not match:
        return None
    return int(match.group(1)), float(match.group(2))


def parse_iperf_event(line):
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return None
    if event.get("event") != "interval":
        return None
    total = event.get("data", {}).get("sum", {})
    if "packets" not in total:
        return None
    return {
        "packets": int(total.get("packets", 0)),
        "lost_packets": int(total.get("lost_packets", 0)),
        "jitter_ms": float(total.get("jitter_ms", 0.0)),
        "throughput_mbps": float(total.get("bits_per_second", 0.0)) / 1e6,
    }


def percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def summarize_run(rtt_samples, ping_sent, udp_intervals, timeline, events, config):
    rtts = [value for _, value in rtt_samples]
    packets = sum(item["packets"] for item in udp_intervals)
    lost = sum(item["lost_packets"] for item in udp_intervals)
    weighted_jitter = sum(item["jitter_ms"] * item["packets"] for item in udp_intervals)
    summary = {
        "rtt_mean_ms": sum(rtts) / len(rtts) if rtts else 0.0,
        "rtt_p95_ms": percentile(rtts, 0.95),
        "rtt_max_ms": max(rtts) if rtts else 0.0,
        "ping_sent": ping_sent,
        "ping_received": len(rtts),
        "ping_loss_pct": 100.0 * (ping_sent - len(rtts)) / ping_sent if ping_sent else 0.0,
        "jitter_ms": weighted_jitter / packets if packets else 0.0,
        "udp_packets": packets,
        "udp_lost": lost,
        "udp_loss_pct": 100.0 * lost / packets if packets else 0.0,
        "reallocations": len(events),
    }
    for name in config.slices:
        values = [row["throughput_kbps"][name] / 1000.0 for row in timeline]
        summary["throughput_mbps_" + name] = sum(values) / len(values) if values else 0.0
    if timeline:
        utilization = [
            100.0 * min(1.0, sum(row["throughput_kbps"].values()) / config.capacity_kbps) for row in timeline
        ]
        summary["link_utilization_pct"] = sum(utilization) / len(utilization)
        summary["min_priority_alloc_kbps"] = min(row["allocation_kbps"][config.priority_slice] for row in timeline)
    else:
        summary["link_utilization_pct"] = 0.0
        summary["min_priority_alloc_kbps"] = config.floor_kbps[config.priority_slice]
    return summary
