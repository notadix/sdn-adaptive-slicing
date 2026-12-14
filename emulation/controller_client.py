import json
import time
import urllib.error
import urllib.request

from slicing import layout


class ControllerUnavailable(RuntimeError):
    pass


class ControllerClient:
    def __init__(self, host=None, port=None, timeout=5.0):
        self.base = "http://%s:%d" % (host or layout.CONTROLLER_REST_HOST, port or layout.CONTROLLER_REST_PORT)
        self.timeout = timeout

    def _request(self, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as problem:
            detail = problem.read().decode("utf-8", "replace")
            raise ControllerUnavailable("controller returned %d: %s" % (problem.code, detail))
        except (urllib.error.URLError, OSError, ValueError) as problem:
            raise ControllerUnavailable("controller not reachable at %s: %s" % (self.base, problem))

    def state(self):
        return self._request("/slicing/state")

    def history(self, since=0.0):
        return self._request("/slicing/history?since=%f" % since)

    def set_mode(self, mode):
        return self._request("/slicing/mode", {"mode": mode})

    def reset(self):
        return self._request("/slicing/reset", {})

    def inspect(self):
        return self._request("/slicing/inspect")

    def set_params(self, changes):
        return self._request("/slicing/params", changes)

    def wait_ready(self, timeout=60.0, interval=0.5):
        deadline = time.time() + timeout
        last_problem = "no response"
        while time.time() < deadline:
            try:
                state = self.state()
                if state.get("ready"):
                    return state
                last_problem = "switches=%s qos_ready=%s qos_error=%s" % (
                    state.get("switches"), state.get("qos_ready"), state.get("qos_error")
                )
            except ControllerUnavailable as problem:
                last_problem = str(problem)
            time.sleep(interval)
        raise ControllerUnavailable("controller not ready after %.0fs (%s)" % (timeout, last_problem))
