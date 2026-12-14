import subprocess
import sys
import time

import pytest

from emulation.cleanup import full_cleanup, leftovers
from emulation.controller_process import ControllerProcess
from tests.integration.helpers import Emulation

pytestmark = pytest.mark.integration


def test_cleanup_after_traffic_leaves_nothing_behind():
    emulation = Emulation("adaptive")
    emulation.start()
    try:
        emulation.start_saturating_traffic(20)
        time.sleep(3)
        assert leftovers()
    finally:
        emulation.stop()
    assert leftovers() == {}


def test_interrupting_the_runner_cleans_up():
    full_cleanup()
    controller = ControllerProcess("adaptive")
    controller.start()
    try:
        process = subprocess.Popen(
            [sys.executable, "-m", "emulation.scenario_runner", "--scenario", "all_busy", "--mode", "adaptive"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + 40
        while time.time() < deadline:
            time.sleep(1)
            found = subprocess.run(["pgrep", "-f", "iperf3 -c"], capture_output=True, text=True).stdout.strip()
            if found:
                break
        assert found, "traffic never started"
        process.send_signal(2)
        process.wait(timeout=40)
        assert process.returncode == 130
    finally:
        controller.stop()
        full_cleanup()
    assert leftovers() == {}
