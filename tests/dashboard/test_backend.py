import json
import time
import urllib.error
import urllib.request

import pytest

from emulation.cleanup import leftovers
from tests.dashboard.conftest import (
    BASE,
    controller_reachable,
    get,
    post,
    start_backend,
    stop_backend,
    wait_for,
)

pytestmark = pytest.mark.dashboard


def test_static_page_and_assets_are_served(stack):
    for path, marker in (
        ("/", "<title>"),
        ("/app.js", "EventSource"),
        ("/topology.js", "Topology"),
        ("/designer.js", "Designer"),
        ("/slicing.js", "Slicing"),
        ("/canvas.js", "Canvas"),
        ("/devices.js", "Devices"),
        ("/style.css", "--bg"),
    ):
        with urllib.request.urlopen(BASE + path, timeout=5) as response:
            assert response.status == 200
            assert marker in response.read().decode("utf-8")
    with urllib.request.urlopen(BASE + "/vendor/chart.umd.min.js", timeout=5) as response:
        assert response.status == 200


def test_status_schema_when_idle(stack):
    status, body = get("/api/status")
    assert status == 200
    assert body["controller"]["reachable"] is True
    controller = body["controller"]["state"]
    for key in ("mode", "ready", "allocation_kbps", "capacity_kbps", "base_kbps", "floor_kbps", "switches", "slices", "network"):
        assert key in controller
    assert controller["mode"] in ("static", "adaptive")
    assert body["run"]["active"] is False
    assert body["run"]["state"] == "idle"
    assert body["capacity_kbps"] == 10000
    assert set(body["floor_kbps"]) == {"realtime", "besteffort", "bulk"}
    assert body["controller"]["supervisor"]["owned"] is True


def test_network_endpoint_schema(stack):
    status, body = get("/api/network")
    assert status == 200
    assert [slice_["name"] for slice_ in body["slices"]] == ["realtime", "besteffort", "bulk"]
    assert body["slices"][0]["priority"] is True
    assert len(body["hosts"]) == 6
    assert body["limits"]["max_slices"] == 5
    assert "high_threshold" in body["tunable"]
    assert body["customized"] is False


def test_scenarios_endpoint(stack):
    status, body = get("/api/scenarios")
    assert status == 200
    ids = [item["id"] for item in body["scenarios"]]
    assert ids[:4] == ["steady", "realtime_burst", "all_busy", "alternating"]
    for item in body["scenarios"]:
        assert set(item) >= {"id", "title", "description", "duration_s", "custom", "valid", "flows"}
        assert item["valid"] is True
    assert body["modes"] == ["static", "adaptive", "both"]


def test_history_and_results_schema(stack):
    status, body = get("/api/history?since=0")
    assert status == 200
    assert set(body) >= {"samples", "events", "now"}
    status, body = get("/api/results")
    assert status == 200
    assert "available" in body and isinstance(body["rows"], list)
    status, body = get("/api/comparison?scenario=steady")
    assert status == 200
    assert body["scenario"] == "steady"
    assert "available" in body


def test_invalid_requests_are_rejected_cleanly(stack):
    assert post("/api/mode", {"mode": "turbo"})[0] == 400
    assert post("/api/scenario", {"scenario": "nope", "mode": "static"})[0] == 400
    assert post("/api/scenario", {"scenario": "steady", "mode": "warp"})[0] == 400
    status, body = post("/api/scenario", {"mode": "static", "definition": {"duration_s": 20, "flows": []}})
    assert status == 400 and body["ok"] is False and body["errors"]
    for path, code in (("/api/comparison?scenario=nope", 400), ("/api/history?since=abc", 400), ("/api/nothing", 404)):
        try:
            get(path)
        except urllib.error.HTTPError as problem:
            assert problem.code == code
        else:
            status, body = get(path)
            assert status == code


def test_mode_switch_button_action(stack):
    status, body = post("/api/mode", {"mode": "static"})
    assert status == 200 and body["mode"] == "static"
    assert get("/api/status")[1]["controller"]["state"]["mode"] == "static"
    status, body = post("/api/mode", {"mode": "adaptive"})
    assert status == 200 and body["mode"] == "adaptive"


def test_reset_and_stop_actions_when_idle(stack):
    assert post("/api/stop", {})[1] == {"ok": True, "stopped": False}
    status, body = post("/api/reset", {})
    assert status == 200 and body["ok"] is True


def test_stream_delivers_snapshots_and_reconnects_after_restart(stack):
    def read_snapshot():
        with urllib.request.urlopen(BASE + "/api/stream", timeout=10) as response:
            event = None
            for raw in response:
                line = raw.decode("utf-8").strip()
                if line.startswith("event:"):
                    event = line.split(":", 1)[1].strip()
                if line.startswith("data:") and event == "snapshot":
                    return json.loads(line.split(":", 1)[1])
        return None

    first = read_snapshot()
    assert first is not None and "controller" in first and "run" in first

    stop_backend(stack["backend"])
    with pytest.raises((urllib.error.URLError, OSError)):
        urllib.request.urlopen(BASE + "/api/health", timeout=2)
    stack["backend"] = start_backend()
    assert wait_for(controller_reachable, 40)
    second = read_snapshot()
    assert second is not None
    assert second["server_time"] >= first["server_time"]


def test_scenario_start_and_stop_buttons_drive_a_real_run(stack):
    status, body = post("/api/scenario", {"scenario": "steady", "mode": "adaptive"})
    assert status == 200 and body["ok"] is True

    assert post("/api/scenario", {"scenario": "steady", "mode": "adaptive"})[0] == 409
    assert post("/api/mode", {"mode": "static"})[0] == 409
    assert post("/api/network", {"slicing": {}, "network": {}})[0] in (400, 409)

    def running():
        snapshot = get("/api/status")[1]
        return snapshot if snapshot["run"]["state"] == "running" else None

    snapshot = wait_for(running, 60)
    assert snapshot is not None
    assert snapshot["run"]["live"]["scenario"] == "steady"
    assert snapshot["run"]["active"] is True

    time.sleep(6)
    latest = get("/api/status")[1]["controller"]["state"]["latest"]
    assert latest is not None
    assert latest["throughput_kbps"]["realtime"] > 500

    status, body = post("/api/stop", {})
    assert status == 200 and body["stopped"] is True

    def finished():
        current = get("/api/status")[1]
        return current if not current["run"]["active"] else None

    snapshot = wait_for(finished, 40)
    assert snapshot is not None
    assert snapshot["run"]["state"] == "stopped"
    remaining = leftovers()
    remaining.pop("controller", None)
    assert remaining == {}


def test_controller_outage_is_reported_and_recovered(stack):
    assert post("/api/controller", {"action": "stop"})[0] == 200
    status, body = get("/api/status")
    assert status == 200
    assert body["controller"]["reachable"] is False
    assert body["controller"]["error"]
    assert post("/api/scenario", {"scenario": "steady", "mode": "static"})[0] == 503
    assert post("/api/mode", {"mode": "static"})[0] == 503
    assert post("/api/controller", {"action": "start"})[0] == 200
    assert wait_for(controller_reachable, 30)


def test_crashed_controller_is_restarted_by_the_supervisor(stack):
    import subprocess

    subprocess.run(["pkill", "-9", "-f", "ryu-manager"], capture_output=True)
    assert wait_for(lambda: not controller_reachable(), 10, 0.5) or True
    assert wait_for(controller_reachable, 40)
    assert get("/api/status")[1]["controller"]["supervisor"]["restarts"] >= 1


def test_templates_endpoint_and_export_schema(stack):
    status, body = get("/api/templates")
    assert status == 200
    assert {item["id"] for item in body["templates"]} >= {"campus", "office", "gaming"}
    for item in body["templates"]:
        assert set(item) >= {"id", "title", "description", "slices", "hosts", "capacity_kbps", "scenarios"}
    status, exported = get("/api/export")
    assert status == 200
    assert exported["format"] == "sdn-slicing-design" and exported["version"] == 1
    assert "slicing" in exported and "network" in exported and isinstance(exported["scenarios"], list)


def test_inspect_endpoint_schema(stack):
    status, body = get("/api/inspect")
    assert status == 200
    assert "flows" in body and "classes" in body
    assert post("/api/templates/apply", {"id": "nope"})[0] == 404
    assert post("/api/import", {"format": "something else"})[0] == 400
