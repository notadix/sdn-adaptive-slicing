import argparse
import atexit
import copy
import json
import os
import re
import signal
import threading
import time

from flask import Flask, Response, jsonify, request, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from dashboard.backend.runs import LIVE_PATH, RunManager, compare_runs_dir, read_live
from dashboard.backend.supervisor import ControllerSupervisor
from dashboard.backend.workspace import (
    Profile,
    ProfileError,
    ScenarioStore,
    check_bundle,
    find_template,
    load_templates,
)
from emulation import traffic
from emulation.controller_client import ControllerClient, ControllerUnavailable
from slicing import layout
from slicing.config import MAX_SLICES, MIN_SLICES, PROJECT_ROOT, TUNABLE_KEYS, ConfigError, validate_config
from slicing.network import network_to_dict

FRONTEND_DIR = os.path.join(PROJECT_ROOT, "dashboard", "frontend")
VALID_MODES = ("static", "adaptive")
RUN_MODES = ("static", "adaptive", "both")
STREAM_INTERVAL_S = 1.0

LIMITS = {
    "min_slices": MIN_SLICES,
    "max_slices": MAX_SLICES,
    "max_hosts_per_side": layout.MAX_HOSTS_PER_SIDE,
    "max_host_number": layout.MAX_HOST_NUMBER,
    "max_duration_s": traffic.MAX_DURATION_S,
    "max_flows": traffic.MAX_FLOWS,
}


class BadRequest(Exception):
    pass


def read_body():
    data = request.get_json(silent=True)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise BadRequest("send a JSON object, for example {\"mode\": \"static\"}")
    return data


def create_app(manage_controller=True):
    app = Flask(__name__, static_folder=None)
    CORS(app)
    profile = Profile()
    store = ScenarioStore()
    runs = RunManager()
    client = ControllerClient(timeout=1.5)
    supervisor = ControllerSupervisor("adaptive")
    app.config["RUN_MANAGER"] = runs
    app.config["SUPERVISOR"] = supervisor
    change_lock = threading.Lock()

    if manage_controller:
        threading.Thread(target=supervisor.start, daemon=True).start()

    def fail(message, status, errors=None):
        response = jsonify({"ok": False, "error": message, "errors": errors or [message]})
        response.status_code = status
        return response

    @app.errorhandler(BadRequest)
    def handle_bad_request(problem):
        return fail(str(problem), 400)

    @app.errorhandler(HTTPException)
    def handle_http_error(problem):
        return fail(problem.description or problem.name, problem.code or 500)

    @app.errorhandler(Exception)
    def handle_unexpected(problem):
        app.logger.exception("unexpected error")
        return fail("unexpected server error: %s" % type(problem).__name__, 500)

    def scenario_rows():
        config, network = profile.resolved()
        rows = []
        for name, scenario in store.everything().items():
            problems = traffic.validate_scenario(scenario, network, config)
            rows.append({
                "id": name,
                "title": scenario.get("title", name),
                "description": scenario.get("description", ""),
                "duration_s": scenario["duration_s"],
                "custom": bool(scenario.get("custom")),
                "valid": not problems,
                "problems": problems,
                "flows": scenario["flows"],
                "probe": scenario.get("probe"),
            })
        return rows

    def network_payload():
        raw_config, raw_network = profile.raw()
        config, network = profile.resolved()
        return {
            "ok": True,
            "customized": profile.customized(),
            "slicing": raw_config,
            "network": raw_network,
            "hosts": network_to_dict(network)["hosts"],
            "slices": [
                {
                    "name": name,
                    "label": config.labels[name],
                    "color": config.colors[name],
                    "priority": name == config.priority_slice,
                    "base_kbps": config.base_kbps[name],
                    "floor_kbps": config.floor_kbps[name],
                    "queue": config.queue_ids[name],
                    "udp_ports": [
                        layout.port_block_base(index, "udp"),
                        layout.port_block_base(index, "udp") + layout.PORT_BLOCK_SIZE - 1,
                    ],
                    "tcp_ports": [
                        layout.port_block_base(index, "tcp"),
                        layout.port_block_base(index, "tcp") + layout.PORT_BLOCK_SIZE - 1,
                    ],
                }
                for index, name in enumerate(config.slices)
            ],
            "capacity_kbps": config.capacity_kbps,
            "step_kbps": config.step_kbps,
            "limits": LIMITS,
            "tunable": list(TUNABLE_KEYS),
        }

    def run_block():
        live = read_live()
        active = runs.is_active()
        requested = runs.requested
        state = "idle"
        error = None
        if live is not None:
            state = live.get("state", "idle")
            error = live.get("error")
        if active and state not in ("starting", "running"):
            state = "starting"
        if not active and state in ("starting", "running"):
            state = "error"
            error = error or "run ended unexpectedly: %s" % runs.runner_log_tail()
        if not active and runs.final_error and state != "stopped":
            state = "error"
            error = error or runs.final_error
        if not active and live is None and requested is not None and runs.final_error:
            state = "error"
            error = runs.final_error
        return {
            "active": active,
            "state": state,
            "error": error,
            "requested": requested,
            "queue": runs.queue_info(),
            "live": live,
        }

    def snapshot():
        try:
            controller = client.state()
            reachable = True
            problem = None
        except ControllerUnavailable as failure:
            controller = None
            reachable = False
            problem = str(failure)
        config, _ = profile.resolved()
        return {
            "server_time": time.time(),
            "controller": {
                "reachable": reachable,
                "error": problem,
                "state": controller,
                "supervisor": supervisor.info(),
            },
            "run": run_block(),
            "capacity_kbps": config.capacity_kbps,
            "floor_kbps": config.floor_kbps,
            "base_kbps": config.base_kbps,
            "customized": profile.customized(),
        }

    @app.route("/api/health")
    def health():
        return jsonify({"ok": True})

    @app.route("/api/status")
    def status():
        return jsonify(snapshot())

    @app.route("/api/stream")
    def stream():
        def generate():
            yield "retry: 1500\n\n"
            while True:
                try:
                    payload = json.dumps(snapshot())
                except Exception as problem:
                    payload = json.dumps({"stream_error": str(problem)})
                yield "event: snapshot\ndata: %s\n\n" % payload
                time.sleep(STREAM_INTERVAL_S)

        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return Response(generate(), mimetype="text/event-stream", headers=headers)

    @app.route("/api/network")
    def get_network():
        return jsonify(network_payload())

    @app.route("/api/network", methods=["POST"])
    def set_network():
        body = read_body()
        raw_config = body.get("slicing")
        raw_network = body.get("network")
        if not isinstance(raw_config, dict) or not isinstance(raw_network, dict):
            return fail("send both 'slicing' and 'network'", 400)
        if runs.is_active():
            return fail("stop the running scenario before changing the network", 409)
        try:
            profile.validate(raw_config, raw_network)
        except ProfileError as problem:
            return fail(str(problem), 400, problem.messages)
        with change_lock:
            profile.save(raw_config, raw_network)
            if not supervisor.restart():
                return fail("controller did not restart: %s" % supervisor.last_error, 500)
        return jsonify(network_payload())

    @app.route("/api/network/reset", methods=["POST"])
    def reset_network():
        if runs.is_active():
            return fail("stop the running scenario first", 409)
        with change_lock:
            profile.reset()
            if not supervisor.restart():
                return fail("controller did not restart: %s" % supervisor.last_error, 500)
        return jsonify(network_payload())

    def install_bundle(slicing, network, scenario_list):
        if runs.is_active():
            return fail("stop the running scenario first", 409)
        try:
            config, resolved = check_bundle(slicing, network, scenario_list)
        except ProfileError as problem:
            return fail(str(problem), 400, problem.messages)
        with change_lock:
            profile.save(slicing, network)
            for item in scenario_list:
                store.save(item, config, resolved)
            if not supervisor.restart():
                return fail("controller did not restart: %s" % supervisor.last_error, 500)
        return jsonify(network_payload())

    @app.route("/api/templates")
    def templates():
        rows = []
        for item in load_templates():
            rows.append({
                "id": item["id"],
                "title": item["title"],
                "description": item["description"],
                "slices": [{"label": s["label"], "color": s["color"], "priority": s["priority"]} for s in item["slicing"]["slices"]],
                "hosts": len(item["network"]["hosts"]),
                "capacity_kbps": item["slicing"]["link_capacity_kbps"],
                "scenarios": [s["title"] for s in item.get("scenarios", [])],
            })
        return jsonify({"templates": rows})

    @app.route("/api/templates/apply", methods=["POST"])
    def apply_template():
        body = read_body()
        template = find_template(body.get("id"))
        if template is None:
            return fail("unknown template %r" % body.get("id"), 404)
        return install_bundle(template["slicing"], template["network"], template.get("scenarios", []))

    @app.route("/api/export")
    def export_design():
        raw_config, raw_network = profile.raw()
        custom = list(store.custom().values())
        return jsonify({"format": "sdn-slicing-design", "version": 1, "slicing": raw_config, "network": raw_network, "scenarios": custom})

    @app.route("/api/import", methods=["POST"])
    def import_design():
        body = read_body()
        if body.get("format") != "sdn-slicing-design":
            return fail("this file is not an exported design", 400)
        listed = body.get("scenarios", [])
        if not isinstance(listed, list):
            return fail("scenarios must be a list", 400)
        scenario_list = [{k: v for k, v in item.items() if k != "id"} for item in listed if isinstance(item, dict)]
        return install_bundle(body.get("slicing"), body.get("network"), scenario_list)

    @app.route("/api/params", methods=["POST"])
    def set_params():
        body = read_body()
        if not isinstance(body, dict) or not body:
            return fail("send the settings to change", 400)
        unknown = [key for key in body if key not in TUNABLE_KEYS]
        if unknown:
            return fail("unknown settings: %s" % unknown, 400)
        raw_config, _ = profile.raw()
        candidate = copy.deepcopy(raw_config)
        candidate.update(body)
        try:
            validate_config(candidate)
        except ConfigError as problem:
            return fail(str(problem), 400)
        try:
            client.set_params(body)
        except ControllerUnavailable as failure:
            return fail(str(failure), 503)
        profile.save_config_only(candidate)
        return jsonify(network_payload())

    @app.route("/api/controller", methods=["POST"])
    def controller_action():
        body = read_body()
        action = body.get("action")
        if action not in ("start", "stop", "restart"):
            return fail("action must be start, stop or restart", 400)
        if runs.is_active():
            return fail("stop the running scenario first", 409)
        if action == "stop":
            supervisor.stop()
            return jsonify({"ok": True, "action": action})
        done = supervisor.restart() if action == "restart" else supervisor.start()
        if not done:
            return fail("controller did not start: %s" % supervisor.last_error, 500)
        return jsonify({"ok": True, "action": action})

    @app.route("/api/scenarios")
    def list_scenarios():
        return jsonify({"scenarios": scenario_rows(), "modes": list(RUN_MODES), "limits": LIMITS})

    @app.route("/api/scenarios/custom", methods=["POST"])
    def save_scenario():
        body = read_body()
        config, network = profile.resolved()
        try:
            stored = store.save(body, config, network)
        except ProfileError as problem:
            return fail(str(problem), 400, problem.messages)
        return jsonify({"ok": True, "scenario": stored})

    @app.route("/api/scenarios/custom/<scenario_id>", methods=["DELETE"])
    def delete_scenario(scenario_id):
        if not store.delete(scenario_id):
            return fail("no custom scenario named %s" % scenario_id, 404)
        return jsonify({"ok": True})

    @app.route("/api/scenario", methods=["POST"])
    def start_scenario():
        body = read_body()
        mode = body.get("mode")
        if mode not in RUN_MODES:
            return fail("mode must be one of %s" % list(RUN_MODES), 400)
        config, network = profile.resolved()
        definition = body.get("definition")
        builtin = False
        if definition is not None:
            problems = traffic.validate_scenario(definition, network, config)
            if problems:
                return fail("; ".join(problems), 400, problems)
            name = "adhoc_" + (str(body.get("scenario") or "run"))[:20]
            name = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name.lower())
            scenario_id = name
        else:
            scenario_id = body.get("scenario")
            if not isinstance(scenario_id, str):
                return fail("scenario must be the id of a scenario", 400)
            definition = store.find(scenario_id)
            if definition is None:
                return fail("unknown scenario %r" % scenario_id, 400)
            problems = traffic.validate_scenario(definition, network, config)
            if problems:
                return fail("this scenario does not fit the current network: " + "; ".join(problems), 400, problems)
            builtin = scenario_id in store.builtin()
        try:
            client.state()
        except ControllerUnavailable as failure:
            return fail("controller is not running: %s" % failure, 503)
        modes = list(VALID_MODES) if mode == "both" else [mode]
        try:
            runs.start(scenario_id, definition, builtin, modes, record=(mode == "both"))
        except RuntimeError as failure:
            return fail(str(failure), 409)
        return jsonify({"ok": True, "scenario": scenario_id, "mode": mode, "modes": modes})

    @app.route("/api/mode", methods=["POST"])
    def set_mode():
        body = read_body()
        mode = body.get("mode")
        if mode not in VALID_MODES:
            return fail("mode must be one of %s" % list(VALID_MODES), 400)
        if runs.is_active():
            return fail("stop the running scenario before changing the mode", 409)
        try:
            state = client.set_mode(mode)
        except ControllerUnavailable as failure:
            return fail(str(failure), 503)
        return jsonify({"ok": True, "mode": state["mode"]})

    @app.route("/api/stop", methods=["POST"])
    def stop():
        stopped = runs.stop()
        return jsonify({"ok": True, "stopped": stopped})

    @app.route("/api/reset", methods=["POST"])
    def reset():
        runs.stop()
        if os.path.exists(LIVE_PATH):
            os.remove(LIVE_PATH)
        runs.requested = None
        runs.final_error = None
        try:
            client.reset()
        except ControllerUnavailable as failure:
            return fail(str(failure), 503)
        return jsonify({"ok": True})

    @app.route("/api/inspect")
    def inspect():
        try:
            return jsonify(client.inspect())
        except ControllerUnavailable:
            return jsonify({"flows": [], "classes": [], "controller_unavailable": True})

    @app.route("/api/history")
    def history():
        try:
            since = float(request.args.get("since", "0"))
        except ValueError:
            return fail("since must be a number", 400)
        try:
            return jsonify(client.history(since))
        except ControllerUnavailable:
            return jsonify({"samples": [], "events": [], "now": time.time(), "controller_unavailable": True})

    @app.route("/api/comparison")
    def comparison():
        from experiments import analysis

        name = request.args.get("scenario")
        if not re.fullmatch(r"[a-z0-9_]{1,40}", str(name)):
            return fail("unknown scenario %r" % name, 400)
        if name not in store.everything() and not os.path.isdir(compare_runs_dir(str(name))):
            return fail("unknown scenario %r" % name, 400)
        for runs_dir in (compare_runs_dir(name), analysis.RUNS_DIR):
            per_run = analysis.load_runs(runs_dir)
            if per_run.empty:
                continue
            subset = per_run[per_run["scenario"] == name]
            if set(subset["mode"]) < set(VALID_MODES):
                continue
            result = {"available": True, "scenario": name, "source": "this run" if runs_dir != analysis.RUNS_DIR else "recorded experiments", "modes": {}}
            for mode in VALID_MODES:
                rows = subset[subset["mode"] == mode]
                result["modes"][mode] = {
                    "runs": int(len(rows)),
                    "series": analysis.latency_series(name, mode, per_run, runs_dir=runs_dir),
                    "rtt_mean_ms": float(rows["rtt_mean_ms"].mean()),
                    "rtt_p95_ms": float(rows["rtt_p95_ms"].mean()),
                    "jitter_ms": float(rows["jitter_ms"].mean()),
                    "udp_loss_pct": float(rows["udp_loss_pct"].mean()),
                    "reallocations": float(rows["reallocations"].mean()),
                }
            return jsonify(result)
        return jsonify({"available": False, "scenario": name})

    @app.route("/api/results")
    def results():
        from experiments import analysis

        per_run = analysis.load_runs()
        if per_run.empty:
            return jsonify({"available": False, "rows": []})
        table = analysis.build_summary(per_run)
        return jsonify({"available": True, "rows": json.loads(table.to_json(orient="records"))})

    @app.route("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.route("/<path:path>")
    def static_files(path):
        if path.startswith("api/"):
            return fail("not found", 404)
        return send_from_directory(FRONTEND_DIR, path)

    def shutdown_everything():
        runs.stop()
        supervisor.stop()

    atexit.register(shutdown_everything)
    return app


def main():
    parser = argparse.ArgumentParser(description="Dashboard backend")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5050)
    arguments = parser.parse_args()
    app = create_app()

    def shutdown(signum, frame):
        app.config["RUN_MANAGER"].stop()
        app.config["SUPERVISOR"].stop()
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    app.run(host=arguments.host, port=arguments.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
