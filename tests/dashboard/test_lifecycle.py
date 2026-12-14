import subprocess
import time

import pytest

from emulation.cleanup import leftovers
from tests.dashboard.conftest import controller_reachable, get, post, wait_for

pytestmark = pytest.mark.dashboard


def idle():
    snapshot = get("/api/status")[1]
    return snapshot if not snapshot["run"]["active"] else None


def clean_apart_from_controller():
    remaining = leftovers()
    remaining.pop("controller", None)
    return remaining


def test_stop_right_after_start_cleans_up(stack):
    for _ in range(3):
        assert post("/api/scenario", {"scenario": "steady", "mode": "adaptive"})[0] == 200
        time.sleep(0.4)
        assert post("/api/stop", {})[1]["stopped"] is True
        final = wait_for(idle, 40)
        assert final is not None
        assert final["run"]["state"] in ("stopped", "starting", "idle")
        assert wait_for(lambda: not clean_apart_from_controller(), 20)


def test_a_run_can_start_again_after_being_stopped(stack):
    assert post("/api/scenario", {"scenario": "steady", "mode": "static"})[0] == 200

    def running():
        return get("/api/status")[1]["run"]["state"] == "running"

    assert wait_for(running, 60)
    time.sleep(3)
    assert post("/api/stop", {})[0] == 200
    assert wait_for(idle, 40)
    assert wait_for(lambda: not clean_apart_from_controller(), 20)

    assert post("/api/scenario", {"scenario": "steady", "mode": "static"})[0] == 200
    assert wait_for(running, 60)
    latest = get("/api/status")[1]["controller"]["state"]["latest"]
    assert latest is None or latest["throughput_kbps"]["realtime"] >= 0
    assert post("/api/stop", {})[0] == 200
    assert wait_for(idle, 40)


def test_a_killed_runner_is_reported_as_an_error_and_the_next_run_works(stack):
    assert post("/api/scenario", {"scenario": "steady", "mode": "adaptive"})[0] == 200

    def running():
        return get("/api/status")[1]["run"]["state"] == "running"

    assert wait_for(running, 60)
    subprocess.run(["pkill", "-9", "-f", "emulation.scenario_runner"], capture_output=True)
    final = wait_for(idle, 30)
    assert final is not None
    assert final["run"]["state"] == "error"
    assert final["run"]["error"]

    assert post("/api/reset", {})[0] == 200
    assert post("/api/scenario", {"scenario": "steady", "mode": "adaptive"})[0] == 200
    assert wait_for(running, 60)
    assert post("/api/stop", {})[0] == 200
    assert wait_for(idle, 40)
    assert wait_for(lambda: not clean_apart_from_controller(), 20)
    assert controller_reachable()


def test_reset_while_running_stops_the_run(stack):
    assert post("/api/scenario", {"scenario": "steady", "mode": "static"})[0] == 200

    def running():
        return get("/api/status")[1]["run"]["state"] == "running"

    assert wait_for(running, 60)
    assert post("/api/reset", {})[0] == 200
    final = wait_for(idle, 40)
    assert final is not None
    assert final["run"]["active"] is False
    assert wait_for(lambda: not clean_apart_from_controller(), 20)
