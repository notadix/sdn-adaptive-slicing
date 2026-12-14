import json

import pytest

from slicing import layout
from slicing.network import NetworkError, load_network, network_to_dict, validate_network

SLICES = ["realtime", "besteffort", "bulk"]


@pytest.fixture
def raw():
    with open("config/network.json") as handle:
        return json.load(handle)


def test_default_network_layout(raw):
    network = validate_network(raw, SLICES)
    assert [host.name for host in network.left()] == ["h1", "h3", "h5"]
    assert [host.name for host in network.right()] == ["h2", "h4", "h6"]
    assert network.hosts["h1"].port == 1 and network.hosts["h5"].port == 3
    assert network.hosts["h2"].port == 1 and network.hosts["h6"].port == 3
    assert network.hosts["h3"].ip == "10.0.0.3"
    assert network.hosts["h3"].mac == "00:00:00:00:00:03"
    assert network.hosts["h6"].switch == 2


def test_hosts_can_be_added_on_either_side(raw):
    raw["hosts"].append({"name": "h7", "side": "left", "slice": "bulk"})
    raw["hosts"].append({"name": "h12", "side": "right", "slice": "besteffort"})
    network = validate_network(raw, SLICES)
    assert network.hosts["h7"].port == 4
    assert network.hosts["h12"].port == 4
    assert network.hosts["h12"].mac == "00:00:00:00:00:0c"
    assert len(network.hosts) == 8


def test_duplicate_and_malformed_names_rejected(raw):
    raw["hosts"].append({"name": "h1", "side": "right", "slice": "bulk"})
    with pytest.raises(NetworkError, match="duplicate host name h1"):
        validate_network(raw, SLICES)
    raw["hosts"][-1] = {"name": "pc7", "side": "right", "slice": "bulk"}
    with pytest.raises(NetworkError, match="must look like"):
        validate_network(raw, SLICES)


def test_each_side_needs_a_host(raw):
    raw["hosts"] = [host for host in raw["hosts"] if host["side"] == "left"]
    with pytest.raises(NetworkError, match="right side needs at least one host"):
        validate_network(raw, SLICES)


def test_side_capacity_limit(raw):
    for number in range(20, 20 + layout.MAX_HOSTS_PER_SIDE):
        raw["hosts"].append({"name": "h%d" % number, "side": "left", "slice": "bulk"})
    with pytest.raises(NetworkError, match="at most"):
        validate_network(raw, SLICES)


def test_unknown_slice_and_side_rejected(raw):
    raw["hosts"][0]["slice"] = "gold"
    with pytest.raises(NetworkError, match="slice"):
        validate_network(raw, SLICES)
    raw["hosts"][0]["slice"] = "bulk"
    raw["hosts"][0]["side"] = "middle"
    with pytest.raises(NetworkError, match="side"):
        validate_network(raw, SLICES)


def test_host_number_limit(raw):
    raw["hosts"].append({"name": "h251", "side": "left", "slice": "bulk"})
    with pytest.raises(NetworkError, match="at most"):
        validate_network(raw, SLICES)


def test_malformed_definition(raw):
    with pytest.raises(NetworkError, match="hosts"):
        validate_network({"nodes": []}, SLICES)


def test_load_and_serialise_roundtrip():
    network = load_network(slice_names=SLICES)
    document = network_to_dict(network)
    assert [entry["name"] for entry in document["hosts"]] == list(network.hosts)
    assert validate_network({"hosts": [{k: entry[k] for k in ("name", "side", "slice")} for entry in document["hosts"]]}, SLICES).hosts.keys() == network.hosts.keys()


def test_port_blocks_do_not_overlap():
    seen = set()
    for index in range(5):
        for protocol in layout.PROTOCOLS:
            base = layout.port_block_base(index, protocol)
            assert base % layout.PORT_BLOCK_SIZE == 0
            block = range(base, base + layout.PORT_BLOCK_SIZE)
            assert not seen.intersection(block)
            seen.update(block)
    assert max(seen) < 65535


def test_device_type_and_label_are_validated_and_kept(raw):
    raw["hosts"][0]["type"] = "server"
    raw["hosts"][0]["label"] = "  Video server  "
    network = validate_network(raw, SLICES)
    assert network.hosts["h1"].type == "server"
    assert network.hosts["h1"].label == "Video server"
    assert network.hosts["h3"].type == "pc"
    document = network_to_dict(network)
    assert document["hosts"][0]["type"] == "server" and document["hosts"][0]["label"] == "Video server"
    raw["hosts"][0]["type"] = "toaster"
    with pytest.raises(NetworkError, match="type must be one of"):
        validate_network(raw, SLICES)
    raw["hosts"][0]["type"] = "pc"
    raw["hosts"][0]["label"] = "x" * 40
    with pytest.raises(NetworkError, match="label"):
        validate_network(raw, SLICES)
