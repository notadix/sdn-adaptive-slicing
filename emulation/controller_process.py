import os
import signal
import subprocess
import sys
import time

from emulation.controller_client import ControllerClient, ControllerUnavailable
from slicing import layout
from slicing.config import PROJECT_ROOT

APPS = {
    "static": "controller/static_controller.py",
    "adaptive": "controller/adaptive_controller.py",
}


def ryu_manager_path():
    return os.path.join(os.path.dirname(sys.executable), "ryu-manager")


class ControllerProcess:
    def __init__(self, app, log_path=None):
        if app not in APPS:
            raise ValueError("app must be one of %s" % list(APPS))
        self.app = app
        self.log_path = log_path or os.path.join(PROJECT_ROOT, "logs", "controller_%s.log" % app)
        self.process = None

    def start(self, timeout=30.0):
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        environment = dict(os.environ)
        environment["PYTHONPATH"] = PROJECT_ROOT + os.pathsep + environment.get("PYTHONPATH", "")
        command = [
            ryu_manager_path(),
            "--wsapi-host", layout.CONTROLLER_REST_HOST,
            "--wsapi-port", str(layout.CONTROLLER_REST_PORT),
            os.path.join(PROJECT_ROOT, APPS[self.app]),
        ]
        log = open(self.log_path, "w")
        self.process = subprocess.Popen(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=PROJECT_ROOT,
            env=environment,
            start_new_session=True,
        )
        log.close()
        client = ControllerClient(timeout=1.0)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.process.poll() is not None:
                raise ControllerUnavailable("controller exited early, see %s" % self.log_path)
            try:
                client.state()
                return
            except ControllerUnavailable:
                time.sleep(0.3)
        self.stop()
        raise ControllerUnavailable("controller did not answer within %.0fs" % timeout)

    def stop(self):
        if self.process is None:
            return
        try:
            os.killpg(os.getpgid(self.process.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(self.process.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            self.process.wait(timeout=5)
        self.process = None
