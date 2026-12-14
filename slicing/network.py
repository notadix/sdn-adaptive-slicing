import json
import os
import re
from dataclasses import dataclass
from typing import Dict, Tuple

from slicing import layout
from slicing.config import PROJECT_ROOT

DEFAULT_NETWORK_PATH = os.path.join(PROJECT_ROOT, "config", "network.json")
HOST_NAME = re.compile(r"^h([1-9][0-9]{0,2})$")
HOST_TYPES = ("pc", "laptop", "server", "phone", "camera")
MAX_LABEL_LENGTH = 24


class NetworkError(ValueError):
    pass


@dataclass(frozen=True)
class Host:
    name: str
    number: int
    ip: str
    mac: str
    side: str
    switch: int
    port: int
    slice: str
    type: str = "pc"
    label: str = ""


@dataclass(frozen=True)
class NetworkSpec:
    hosts: Dict[str, Host]

    def on_side(self, side):
        return [host for host in self.hosts.values() if host.side == side]

    def left(self):
        return self.on_side("left")

    def right(self):
        return self.on_side("right")

    def names(self):
        return list(self.hosts)


def validate_network(raw, slice_names=None):
    errors = []
    if not isinstance(raw, dict) or not isinstance(raw.get("hosts"), list):
        raise NetworkError("network definition must be an object with a 'hosts' list")
    entries = raw["hosts"]
    if len(entries) < 2:
        errors.append("at least two hosts are needed")
    seen_names = set()
    seen_numbers = set()
    prepared = []
    for position, entry in enumerate(entries):
        label = "host #%d" % (position + 1)
        if not isinstance(entry, dict):
            errors.append("%s must be an object" % label)
            continue
        name = entry.get("name")
        match = HOST_NAME.match(name) if isinstance(name, str) else None
        if not match:
            errors.append("%s: name %r must look like h1, h2, h17" % (label, name))
            continue
        number = int(match.group(1))
        if number > layout.MAX_HOST_NUMBER:
            errors.append("%s: number must be at most %d" % (name, layout.MAX_HOST_NUMBER))
            continue
        if name in seen_names:
            errors.append("duplicate host name %s" % name)
            continue
        seen_names.add(name)
        seen_numbers.add(number)
        side = entry.get("side")
        if side not in layout.SIDE_SWITCH:
            errors.append("%s: side must be 'left' or 'right'" % name)
            continue
        slice_name = entry.get("slice")
        if slice_names is not None and slice_name not in slice_names:
            errors.append("%s: slice %r is not one of %s" % (name, slice_name, list(slice_names)))
            continue
        device = entry.get("type", "pc")
        if device not in HOST_TYPES:
            errors.append("%s: type must be one of %s" % (name, list(HOST_TYPES)))
            continue
        label = entry.get("label", "")
        if not isinstance(label, str) or len(label.strip()) > MAX_LABEL_LENGTH:
            errors.append("%s: label must be text of at most %d characters" % (name, MAX_LABEL_LENGTH))
            continue
        prepared.append((name, number, side, slice_name, device, label.strip()))

    counts = {"left": 0, "right": 0}
    for _, _, side, _, _, _ in prepared:
        counts[side] += 1
    for side, count in counts.items():
        if count == 0:
            errors.append("the %s side needs at least one host" % side)
        if count > layout.MAX_HOSTS_PER_SIDE:
            errors.append("the %s side supports at most %d hosts" % (side, layout.MAX_HOSTS_PER_SIDE))

    if errors:
        raise NetworkError("invalid network: " + "; ".join(errors))

    hosts = {}
    next_port = {"left": 1, "right": 1}
    for name, number, side, slice_name, device, label in prepared:
        hosts[name] = Host(
            name=name,
            number=number,
            ip="10.0.0.%d" % number,
            mac="00:00:00:00:00:%02x" % number,
            side=side,
            switch=layout.SIDE_SWITCH[side],
            port=next_port[side],
            slice=slice_name,
            type=device,
            label=label,
        )
        next_port[side] += 1
    return NetworkSpec(hosts=hosts)


def load_raw_network(path=None):
    path = path or os.environ.get("SLICING_NETWORK") or DEFAULT_NETWORK_PATH
    try:
        with open(path, "r") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise NetworkError("network file not found: %s" % path)
    except json.JSONDecodeError as problem:
        raise NetworkError("network file %s is not valid JSON: %s" % (path, problem))


def load_network(path=None, slice_names=None):
    return validate_network(load_raw_network(path), slice_names)


def network_to_dict(spec):
    return {
        "hosts": [
            {
                "name": host.name,
                "ip": host.ip,
                "side": host.side,
                "port": host.port,
                "slice": host.slice,
                "type": host.type,
                "label": host.label,
            }
            for host in spec.hosts.values()
        ]
    }
