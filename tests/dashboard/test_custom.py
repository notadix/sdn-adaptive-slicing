import copy
import time

import pytest

from tests.dashboard.conftest import controller_reachable, delete, get, post, wait_for

pytestmark = pytest.mark.dashboard


def four_slice_profile(current):
    slicing = copy.deepcopy(current["slicing"])
    slicing["link_capacity_kbps"] = 20000
    slicing["slices"] = [
        {"name": "voice", "label": "Voice", "color": "#e5322d", "base_share": 0.25, "priority": True},
        {"name": "video", "label": "Video", "color": "#7b3fe4", "base_share": 0.25, "priority": False},
        {"name": "web", "label": "Web", "color": "#0a6cff", "base_share": 0.25, "priority": False},
        {"name": "backup", "label": "Backup", "color": "#e08600", "base_share": 0.25, "priority": False},
    ]
    network = {
        "hosts": [
            {"name": "h1", "side": "left", "slice": "voice"},
            {"name": "h3", "side": "left", "slice": "video"},
            {"name": "h5", "side": "left", "slice": "web"},
            {"name": "h7", "side": "left", "slice": "backup"},
            {"name": "h2", "side": "right", "slice": "voice"},
            {"name": "h4", "side": "right", "slice": "video"},
            {"name": "h6", "side": "right", "slice": "web"},
            {"name": "h8", "side": "right", "slice": "backup"},
        ]
    }
    return {"slicing": slicing, "network": network}


def test_invalid_network_is_rejected_with_all_problems(stack):
    current = get("/api/network")[1]
    broken = four_slice_profile(current)
    broken["network"]["hosts"][0]["name"] = "pc1"
    broken["network"]["hosts"][1]["slice"] = "gold"
    status, body = post("/api/network", broken)
    assert status == 400 and body["ok"] is False
    assert "pc1" in body["error"] and "gold" in body["error"]
    broken = four_slice_profile(current)
    broken["slicing"]["slices"][1]["priority"] = True
    assert post("/api/network", broken)[0] == 400
    assert get("/api/network")[1]["customized"] is False


def test_parameters_can_be_changed_live_and_invalid_values_are_refused(stack):
    status, body = post("/api/params", {"high_threshold": 0.9, "cooldown_s": 1.5})
    assert status == 200
    controller = get("/api/status")[1]["controller"]["state"]
    assert controller["parameters"]["high_threshold"] == 0.9
    assert controller["parameters"]["cooldown_s"] == 1.5
    status, body = post("/api/params", {"low_threshold": 0.95})
    assert status == 400 and "low_threshold" in body["error"]
    assert post("/api/params", {"link_capacity_kbps": 5000})[0] == 400
    assert post("/api/params", {})[0] == 400
    assert post("/api/params", {"high_threshold": 0.85, "cooldown_s": 2.0})[0] == 200


def test_custom_scenarios_can_be_saved_listed_and_deleted(stack):
    definition = {
        "title": "My Test Flow",
        "description": "one udp flow",
        "duration_s": 20,
        "flows": [
            {"id": "f1", "src": "h1", "dst": "h2", "slice": "realtime", "protocol": "udp", "rate_mbps": 2,
             "start": 0, "duration": 15}
        ],
    }
    status, body = post("/api/scenarios/custom", definition)
    assert status == 200
    scenario_id = body["scenario"]["id"]
    assert scenario_id == "my_test_flow"
    listed = {item["id"]: item for item in get("/api/scenarios")[1]["scenarios"]}
    assert listed[scenario_id]["custom"] is True and listed[scenario_id]["valid"] is True
    definition["flows"][0]["src"] = "h2"
    status, body = post("/api/scenarios/custom", definition)
    assert status == 400 and "left side" in body["error"]
    assert delete("/api/scenarios/custom/" + scenario_id)[0] == 200
    assert delete("/api/scenarios/custom/" + scenario_id)[0] == 404


def test_four_slice_eight_host_network_runs_a_custom_scenario_in_both_modes(stack):
    current = get("/api/network")[1]
    status, body = post("/api/network", four_slice_profile(current))
    assert status == 200, body
    assert body["customized"] is True
    assert [slice_["name"] for slice_ in body["slices"]] == ["voice", "video", "web", "backup"]
    assert len(body["hosts"]) == 8
    assert body["capacity_kbps"] == 20000

    assert wait_for(controller_reachable, 30)
    state = get("/api/status")[1]["controller"]["state"]
    assert state["capacity_kbps"] == 20000
    assert [item["name"] for item in state["slices"]] == ["voice", "video", "web", "backup"]
    assert sum(state["allocation_kbps"].values()) == 20000

    builtin_rows = {item["id"]: item for item in get("/api/scenarios")[1]["scenarios"]}
    assert builtin_rows["steady"]["valid"] is False

    definition = {
        "title": "Eight host test",
        "duration_s": 14,
        "probe": {"src": "h7", "dst": "h8"},
        "flows": [
            {"id": "voice1", "src": "h1", "dst": "h4", "slice": "voice", "protocol": "udp", "rate_mbps": 4,
             "start": 0, "duration": 12},
            {"id": "backup1", "src": "h7", "dst": "h8", "slice": "backup", "protocol": "tcp", "rate_mbps": None,
             "start": 0, "duration": 12},
            {"id": "web1", "src": "h5", "dst": "h6", "slice": "web", "protocol": "tcp", "rate_mbps": 3,
             "start": 2, "duration": 8},
        ],
    }
    status, body = post("/api/scenario", {"scenario": "eight_host", "definition": definition, "mode": "both"})
    assert status == 200 and body["modes"] == ["static", "adaptive"]

    seen = {"modes": set(), "running": False}

    def finished():
        snapshot = get("/api/status")[1]
        run = snapshot["run"]
        if run["state"] == "error":
            pytest.fail("run failed: %s" % run["error"])
        if run["state"] == "running":
            seen["running"] = True
            seen["modes"].add(run["live"]["mode"])
            latest = snapshot["controller"]["state"]["latest"]
            if latest and set(latest["throughput_kbps"]) != {"voice", "video", "web", "backup"}:
                pytest.fail("throughput keys %s" % list(latest["throughput_kbps"]))
        return snapshot if (not run["active"]) else None

    final = wait_for(finished, 150, 1.0)
    assert final is not None
    assert seen["running"] and seen["modes"] == {"static", "adaptive"}
    assert final["run"]["state"] == "finished"

    comparison = get("/api/comparison?scenario=adhoc_eight_host")[1]
    assert comparison["available"] is True
    assert set(comparison["modes"]) == {"static", "adaptive"}
    for mode in ("static", "adaptive"):
        assert comparison["modes"][mode]["series"]
        assert comparison["modes"][mode]["rtt_mean_ms"] > 0


def test_reset_restores_the_default_network(stack):
    status, body = post("/api/network/reset", {})
    assert status == 200
    assert body["customized"] is False
    assert len(body["hosts"]) == 6
    assert wait_for(controller_reachable, 30)
    state = get("/api/status")[1]["controller"]["state"]
    assert state["capacity_kbps"] == 10000
    time.sleep(0.5)


def test_template_apply_export_import_roundtrip(stack):
    status, body = post("/api/templates/apply", {"id": "office"})
    assert status == 200, body
    assert [item["name"] for item in body["slices"]] == ["calls", "data"]
    assert [host["type"] for host in body["hosts"]] == ["phone", "laptop", "server", "server"]
    assert body["hosts"][0]["label"] == "Desk phone"
    assert wait_for(controller_reachable, 30)
    titles = {item["title"] for item in get("/api/scenarios")[1]["scenarios"]}
    assert "Call during a download" in titles

    status, exported = get("/api/export")
    assert status == 200 and exported["slicing"]["link_capacity_kbps"] == 6000

    assert post("/api/network/reset", {})[0] == 200
    assert wait_for(controller_reachable, 30)
    status, body = post("/api/import", exported)
    assert status == 200, body
    assert body["capacity_kbps"] == 6000
    assert [host["label"] for host in body["hosts"]][0] == "Desk phone"
    assert wait_for(controller_reachable, 30)

    broken = copy.deepcopy(exported)
    broken["network"]["hosts"][0]["type"] = "toaster"
    status, body = post("/api/import", broken)
    assert status == 400 and "type must be one of" in body["error"]
    for item in get("/api/scenarios")[1]["scenarios"]:
        if item["custom"]:
            delete("/api/scenarios/custom/" + item["id"])
    assert post("/api/network/reset", {})[0] == 200
    assert wait_for(controller_reachable, 30)


def big_profile(current):
    slicing = copy.deepcopy(current["slicing"])
    slicing["link_capacity_kbps"] = 100000
    slicing["slices"] = [
        {"name": "s%d" % index, "label": "Slice %d" % index, "color": "#%02x55aa" % (40 * index + 30),
         "base_share": 0.2, "priority": index == 0}
        for index in range(5)
    ]
    hosts = []
    for position in range(12):
        hosts.append({"name": "h%d" % (position * 2 + 1), "side": "left", "slice": "s%d" % (position % 5), "type": "pc"})
        hosts.append({"name": "h%d" % (position * 2 + 2), "side": "right", "slice": "s%d" % (position % 5), "type": "server"})
    return {"slicing": slicing, "network": {"hosts": hosts}}


def test_largest_supported_network_boots_and_carries_traffic(stack):
    current = get("/api/network")[1]
    status, body = post("/api/network", big_profile(current))
    assert status == 200, body
    assert len(body["hosts"]) == 24 and len(body["slices"]) == 5
    assert wait_for(controller_reachable, 40)

    definition = {
        "title": "Stress",
        "duration_s": 12,
        "flows": [
            {"id": "a%d" % index, "src": "h%d" % (index * 2 + 1), "dst": "h%d" % (index * 2 + 2), "slice": "s%d" % (index % 5),
             "protocol": "udp" if index % 2 == 0 else "tcp", "rate_mbps": 5 if index % 2 == 0 else None,
             "start": 0, "duration": 9}
            for index in range(10)
        ],
    }
    status, body = post("/api/scenario", {"scenario": "stress", "definition": definition, "mode": "adaptive"})
    assert status == 200, body

    seen = {"running": False, "flows": 0, "keys": None}

    def finished():
        snapshot = get("/api/status")[1]
        run = snapshot["run"]
        if run["state"] == "error":
            pytest.fail("stress run failed: %s" % run["error"])
        if run["state"] == "running":
            seen["running"] = True
            seen["flows"] = len(run["live"]["flows"])
            latest = snapshot["controller"]["state"]["latest"]
            if latest:
                seen["keys"] = sorted(latest["throughput_kbps"])
        return snapshot if not run["active"] else None

    final = wait_for(finished, 150, 1.0)
    assert final is not None and final["run"]["state"] == "finished"
    assert seen["running"] and seen["flows"] == 10
    assert seen["keys"] == ["s0", "s1", "s2", "s3", "s4"]
    inspected = get("/api/inspect")[1]
    assert isinstance(inspected["flows"], list)
    assert post("/api/network/reset", {})[0] == 200
    assert wait_for(controller_reachable, 40)
