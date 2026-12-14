import json
import urllib.error
import urllib.request

import pytest

from tests.dashboard.conftest import BASE, get, post, request_json

pytestmark = pytest.mark.dashboard

BODIES = [
    None,
    [],
    "text",
    123,
    True,
    {},
    {"slicing": [], "network": []},
    {"slicing": None, "network": None},
    {"slicing": {"slices": "x"}, "network": {"hosts": "x"}},
    {"slicing": {"link_capacity_kbps": -5}, "network": {"hosts": [None]}},
    {"definition": [], "mode": "static"},
    {"definition": {"duration_s": "x", "flows": "x"}, "mode": "static", "scenario": "x"},
    {"definition": {"duration_s": 20, "flows": [None, 1, "a"]}, "mode": "both"},
    {"definition": {"duration_s": 20, "flows": [{"id": "a"}]}, "mode": "adaptive"},
    {"scenario": {"nested": True}, "mode": "static"},
    {"scenario": "x" * 10000, "mode": "static"},
    {"mode": {"a": 1}},
    {"id": {"a": 1}},
    {"id": ["campus"]},
    {"title": 5, "duration_s": 20, "flows": []},
    {"title": "t", "duration_s": 1e99, "flows": [{"id": "a", "src": "h1", "dst": "h2", "slice": "realtime", "protocol": "udp", "rate_mbps": 1, "start": 0, "duration": 5}]},
    {"format": "sdn-slicing-design", "slicing": 5, "network": 6, "scenarios": 7},
    {"format": "sdn-slicing-design", "slicing": {}, "network": {}, "scenarios": [None, 5]},
    {"high_threshold": "a"},
    {"high_threshold": None},
    {"cooldown_s": 1e99},
    {"smoothing_window": 2.5},
]

POST_PATHS = [
    "/api/network",
    "/api/params",
    "/api/scenarios/custom",
    "/api/scenario",
    "/api/mode",
    "/api/templates/apply",
    "/api/import",
]


def raw_post(path, body):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(BASE + path, data=data, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as problem:
        return problem.code, problem.read()


@pytest.mark.parametrize("path", POST_PATHS)
def test_malformed_bodies_never_crash_the_server(stack, path):
    for body in BODIES:
        status, payload = raw_post(path, body)
        assert status < 500, (path, body, status, payload[:200])
        if status >= 400:
            parsed = json.loads(payload.decode("utf-8"))
            assert parsed["ok"] is False and parsed["error"]
    assert get("/api/health")[0] == 200


def test_state_is_untouched_by_all_the_bad_requests(stack):
    status, body = get("/api/network")
    assert status == 200 and body["customized"] is False
    assert len(body["hosts"]) == 6 and len(body["slices"]) == 3


def test_garbage_in_query_strings_and_paths(stack):
    for path in ("/api/history?since=", "/api/history?since=nan", "/api/comparison", "/api/comparison?scenario=../../etc/passwd",
                 "/api/comparison?scenario=" + "a" * 500, "/%2e%2e/%2e%2e/etc/passwd", "/api/scenarios/custom/../x"):
        try:
            with urllib.request.urlopen(BASE + path, timeout=10) as response:
                status = response.status
        except urllib.error.HTTPError as problem:
            status = problem.code
        assert status < 500, (path, status)


def test_path_traversal_cannot_read_files_outside_the_frontend(stack):
    for path in ("/../README.md", "/..%2fREADME.md", "/vendor/../../README.md", "/%2e%2e/config/slicing.json"):
        try:
            with urllib.request.urlopen(BASE + path, timeout=10) as response:
                body = response.read(200)
                assert b"link_capacity_kbps" not in body and b"Reducing Latency" not in body
        except urllib.error.HTTPError as problem:
            assert problem.code in (400, 404)
