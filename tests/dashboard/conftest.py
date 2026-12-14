import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from emulation.cleanup import full_cleanup
from slicing.config import PROJECT_ROOT

PORT = 5057
BASE = "http://127.0.0.1:%d" % PORT


def start_backend():
    environment = dict(os.environ)
    environment["PYTHONPATH"] = PROJECT_ROOT + os.pathsep + environment.get("PYTHONPATH", "")
    log = open(os.path.join(PROJECT_ROOT, "logs", "test_dashboard.log"), "a")
    process = subprocess.Popen(
        [sys.executable, "-m", "dashboard.backend.app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=PROJECT_ROOT,
        env=environment,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    log.close()
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1).read()
            return process
        except (urllib.error.URLError, OSError):
            time.sleep(0.3)
    process.kill()
    raise RuntimeError("backend did not start")


def stop_backend(process):
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)


def request_json(method, path, payload=None, timeout=60):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as problem:
        return problem.code, json.loads(problem.read().decode("utf-8"))


def get(path):
    return request_json("GET", path)


def post(path, payload):
    return request_json("POST", path, payload)


def delete(path):
    return request_json("DELETE", path)


def wait_for(predicate, timeout, interval=1.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def controller_reachable():
    try:
        return get("/api/status")[1]["controller"]["reachable"]
    except (urllib.error.URLError, OSError):
        return False


@pytest.fixture(scope="module")
def stack():
    os.makedirs(os.path.join(PROJECT_ROOT, "logs"), exist_ok=True)
    full_cleanup()
    backend = start_backend()
    holder = {"backend": backend}
    assert wait_for(controller_reachable, 40), "controller never came up"
    yield holder
    try:
        post("/api/stop", {})
        post("/api/network/reset", {})
    except (urllib.error.URLError, OSError):
        pass
    stop_backend(holder["backend"])
    full_cleanup()
