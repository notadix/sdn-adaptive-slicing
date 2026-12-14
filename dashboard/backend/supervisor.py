import subprocess
import threading
import time

from emulation.controller_client import ControllerClient, ControllerUnavailable
from emulation.controller_process import ControllerProcess

WATCH_INTERVAL_S = 2.0
RESTART_BACKOFF_S = 3.0


class ControllerSupervisor:
    def __init__(self, app="adaptive"):
        self.app = app
        self.lock = threading.RLock()
        self.process = None
        self.wanted = False
        self.restarts = 0
        self.last_error = None
        self.client = ControllerClient(timeout=1.0)
        self.watcher = threading.Thread(target=self._watch, daemon=True)
        self.watcher.start()

    def _launch(self):
        subprocess.run(["pkill", "-f", "ryu-manager"], capture_output=True)
        time.sleep(0.5)
        process = ControllerProcess(self.app)
        try:
            process.start()
        except ControllerUnavailable as problem:
            self.last_error = str(problem)
            process.stop()
            return False
        self.process = process
        self.last_error = None
        return True

    def start(self):
        with self.lock:
            self.wanted = True
            if self.process is not None and self._alive():
                return True
            return self._launch()

    def stop(self):
        with self.lock:
            self.wanted = False
            if self.process is not None:
                self.process.stop()
                self.process = None
            subprocess.run(["pkill", "-f", "ryu-manager"], capture_output=True)

    def restart(self):
        with self.lock:
            self.wanted = True
            if self.process is not None:
                self.process.stop()
                self.process = None
            return self._launch()

    def _alive(self):
        return self.process is not None and self.process.process is not None and self.process.process.poll() is None

    def _watch(self):
        while True:
            time.sleep(WATCH_INTERVAL_S)
            with self.lock:
                if not self.wanted:
                    continue
                if self.process is not None and self._alive():
                    continue
                self.restarts += 1
                self.process = None
                if not self._launch():
                    time.sleep(RESTART_BACKOFF_S)

    def info(self):
        return {"owned": True, "wanted": self.wanted, "restarts": self.restarts, "last_error": self.last_error}
