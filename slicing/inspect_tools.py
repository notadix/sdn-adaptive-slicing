import re
import subprocess

from slicing import layout

FLOW_PATTERN = re.compile(
    r"n_packets=(?P<packets>\d+),\s*n_bytes=(?P<bytes>\d+),\s*(?:\w+=\S+\s+)*?priority=(?P<priority>\d+)(?P<match>[^ ]*)\s+actions=(?P<actions>\S+)"
)
QUEUE_ACTION = re.compile(r"set_queue:(\d+)")
OUTPUT_ACTION = re.compile(r"output:(\d+)")
CLASS_HEADER = re.compile(r"class htb 1:(?P<minor>[0-9a-f]+)\s+(?:parent \S+\s+)?(?:prio \d+\s+)?rate (?P<rate>\S+) ceil (?P<ceil>\S+)")
SENT = re.compile(r"Sent (\d+) bytes (\d+) pkt \(dropped (\d+), overlimits (\d+)")
BACKLOG = re.compile(r"backlog (\d+)b (\d+)p")
RATE = re.compile(r"^([0-9.]+)([KMG]?)bit$")


def parse_rate_bps(text):
    match = RATE.match(text)
    if not match:
        return 0
    value = float(match.group(1))
    factor = {"": 1, "K": 1000, "M": 1000000, "G": 1000000000}[match.group(2)]
    return int(round(value * factor))


def parse_flows(text):
    flows = []
    for line in text.splitlines():
        match = FLOW_PATTERN.search(line)
        if not match:
            continue
        actions = match.group("actions")
        queue = QUEUE_ACTION.search(actions)
        output = OUTPUT_ACTION.search(actions)
        flows.append(
            {
                "priority": int(match.group("priority")),
                "match": match.group("match").lstrip(","),
                "actions": actions,
                "packets": int(match.group("packets")),
                "bytes": int(match.group("bytes")),
                "queue": int(queue.group(1)) if queue else None,
                "output": int(output.group(1)) if output else None,
            }
        )
    flows.sort(key=lambda item: -item["priority"])
    return flows


def parse_classes(text):
    classes = []
    current = None
    for line in text.splitlines():
        header = CLASS_HEADER.search(line)
        if header:
            current = {
                "class": header.group("minor"),
                "rate_bps": parse_rate_bps(header.group("rate")),
                "ceil_bps": parse_rate_bps(header.group("ceil")),
                "sent_bytes": 0,
                "sent_packets": 0,
                "dropped": 0,
                "overlimits": 0,
                "backlog_packets": 0,
                "backlog_bytes": 0,
            }
            classes.append(current)
            continue
        if current is None:
            continue
        sent = SENT.search(line)
        if sent:
            current["sent_bytes"] = int(sent.group(1))
            current["sent_packets"] = int(sent.group(2))
            current["dropped"] = int(sent.group(3))
            current["overlimits"] = int(sent.group(4))
        backlog = BACKLOG.search(line)
        if backlog:
            current["backlog_bytes"] = int(backlog.group(1))
            current["backlog_packets"] = int(backlog.group(2))
    result = []
    for item in classes:
        if re.fullmatch(r"[0-9]+", item["class"]):
            item["queue"] = int(item["class"], 16) - 1
            result.append(item)
    return sorted(result, key=lambda item: item["queue"])


def _port_text(value):
    if "/" in value:
        base, mask = value.split("/")
        low = int(base, 0)
        high = low | (~int(mask, 0) & 0xFFFF)
        return "ports %d to %d" % (low, high)
    return "port %d" % int(value, 0)


def describe_match(match):
    if not match:
        return "everything else"
    parts = []
    protocol = None
    for token in match.split(","):
        if token in ("udp", "tcp"):
            protocol = token.upper()
        elif token == "arp":
            protocol = "ARP"
        elif token == "icmp":
            protocol = "ICMP"
        elif token == "ip":
            protocol = "IP"
        elif token.startswith("nw_src="):
            parts.append("from %s" % token.split("=", 1)[1])
        elif token.startswith("tp_dst="):
            parts.append("to " + _port_text(token.split("=", 1)[1]))
        elif token.startswith("dl_dst="):
            parts.append("to MAC %s" % token.split("=", 1)[1])
        elif token.startswith("arp_tpa="):
            parts.append("asking for %s" % token.split("=", 1)[1])
    label = protocol or "traffic"
    return (label + " " + " ".join(parts)).strip()


def run_command(command, timeout=8):
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return completed.stdout


def collect(config):
    flow_text = run_command(["ovs-ofctl", "-O", "OpenFlow13", "dump-flows", layout.SWITCH_NAMES[1]])
    class_text = run_command(["tc", "-s", "class", "show", "dev", config.bottleneck_port])
    slice_of_queue = {queue_id: name for name, queue_id in config.queue_ids.items()}
    flows = []
    for flow in parse_flows(flow_text):
        flow["description"] = describe_match(flow["match"])
        flow["slice"] = slice_of_queue.get(flow["queue"])
        flows.append(flow)
    classes = []
    for item in parse_classes(class_text):
        item["slice"] = slice_of_queue.get(item["queue"])
        classes.append(item)
    return {"flows": flows, "classes": classes}
