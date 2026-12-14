import json
import os
import signal
import subprocess
import sys
import threading
import time

from dashboard.backend.workspace import COMPARE_DIR, RUNTIME_DIR, write_json
from slicing.config import PROJECT_ROOT

LIVE_PATH = os.path.join(RUNTIME_DIR, "live.json")
RUNNER_LOG_PATH = os.path.join(RUNTIME_DIR, "runner.log")
JOB_FILE_DIR = os.path.join(RUNTIME_DIR, "jobs")


def compare_runs_dir(scenario_id):
    return os.path.join(COMPARE_DIR, scenario_id, "runs")


def read_live():
    try:
        with open(LIVE_PATH) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


class RunManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.driver = None
        self.process = None
        self.jobs = []
        self.index = 0
        self.stop_requested = False
        self.requested = None
        self.final_error = None

    def is_active(self):
        return self.driver is not None and self.driver.is_alive()

    def start(self, scenario_id, definition, builtin, modes, record):
        with self.lock:
            if self.is_active():
                raise RuntimeError("a scenario is already running")
            os.makedirs(RUNTIME_DIR, exist_ok=True)
            os.makedirs(JOB_FILE_DIR, exist_ok=True)
            if os.path.exists(LIVE_PATH):
                os.remove(LIVE_PATH)
            scenario_file = None
            if not builtin:
                scenario_file = os.path.join(JOB_FILE_DIR, scenario_id + ".json")
                write_json(scenario_file, dict(definition, id=scenario_id))
            self.jobs = []
            for mode in modes:
                job = {"scenario": scenario_id, "mode": mode, "scenario_file": scenario_file, "out_dir": None}
                if record:
                    job["out_dir"] = os.path.join(compare_runs_dir(scenario_id), "%s_%s_rep1" % (scenario_id, mode))
                self.jobs.append(job)
            self.index = 0
            self.stop_requested = False
            self.final_error = None
            self.requested = {
                "scenario": scenario_id,
                "mode": modes[0],
                "modes": list(modes),
                "started_at": time.time(),
            }
            self.driver = threading.Thread(target=self._drive, daemon=True)
            self.driver.start()

    def _command(self, job):
        command = [sys.executable, "-m", "emulation.scenario_runner", "--mode", job["mode"], "--live-file", LIVE_PATH]
        if job["scenario_file"]:
            command.extend(["--scenario-file", job["scenario_file"]])
        else:
            command.extend(["--scenario", job["scenario"]])
        if job["out_dir"]:
            command.extend(["--out-dir", job["out_dir"]])
        return command

    def _drive(self):
        environment = dict(os.environ)
        environment["PYTHONPATH"] = PROJECT_ROOT + os.pathsep + environment.get("PYTHONPATH", "")
        for position, job in enumerate(self.jobs):
            if self.stop_requested:
                break
            self.index = position
            self.requested = dict(self.requested, mode=job["mode"])
            if position > 0 and os.path.exists(LIVE_PATH):
                os.remove(LIVE_PATH)
            log = open(RUNNER_LOG_PATH, "w")
            process = subprocess.Popen(
                self._command(job),
                cwd=PROJECT_ROOT,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            log.close()
            self.process = process
            code = process.wait()
            if code != 0:
                if not self.stop_requested:
                    self.final_error = self.runner_log_tail() or "runner exited with code %s" % code
                break
        self.process = None

    def stop(self, wait=True):
        with self.lock:
            driver = self.driver
            if driver is None or not driver.is_alive():
                return False
            self.stop_requested = True
            process = self.process
            if process is not None and process.poll() is None:
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
        if wait:
            driver.join(timeout=30)
            process = self.process
            if driver.is_alive() and process is not None:
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                driver.join(timeout=5)
        return True

    def runner_log_tail(self):
        try:
            with open(RUNNER_LOG_PATH) as handle:
                return handle.read()[-400:].strip()
        except OSError:
            return ""

    def queue_info(self):
        return {"index": self.index, "total": len(self.jobs), "modes": [job["mode"] for job in self.jobs]}
