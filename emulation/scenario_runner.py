import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import threading
import time

from emulation import traffic
from emulation.cleanup import cleanup_emulation
from emulation.controller_client import ControllerClient, ControllerUnavailable
from slicing.config import load_config
from slicing.network import load_network


class RunError(RuntimeError):
    pass


class Collector:
    def __init__(self):
        self.lock = threading.Lock()
        self.rtt_samples = []
        self.ping_highest_seq = 0
        self.udp_intervals = []
        self.t0 = None

    def add_ping(self, seq, rtt_ms):
        with self.lock:
            self.rtt_samples.append((round(time.time() - self.t0, 3), rtt_ms))
            self.ping_highest_seq = max(self.ping_highest_seq, seq)

    def add_udp(self, flow_id, interval):
        with self.lock:
            record = dict(interval)
            record["t"] = round(time.time() - self.t0, 3)
            record["flow"] = flow_id
            self.udp_intervals.append(record)

    def snapshot(self):
        with self.lock:
            return list(self.rtt_samples), self.ping_highest_seq, list(self.udp_intervals)


def write_json_atomic(path, payload):
    temporary = path + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(payload, handle)
    os.replace(temporary, path)


def read_stream(stream, handler):
    for line in iter(stream.readline, ""):
        handler(line)


class LiveReporter:
    def __init__(self, path, scenario_name, title, mode, duration, probe):
        self.path = path
        self.scenario_name = scenario_name
        self.title = title
        self.mode = mode
        self.duration = duration
        self.probe = probe
        self.flows = []

    def write(self, state, collector, message="", error=None):
        if not self.path:
            return
        rtts, highest_seq, intervals = collector.snapshot() if collector else ([], 0, [])
        t_rel = (time.time() - collector.t0) if collector and collector.t0 else 0.0
        recent_intervals = [item for item in intervals if t_rel - item["t"] <= 2.0]
        packets = sum(item["packets"] for item in recent_intervals)
        lost = sum(item["lost_packets"] for item in recent_intervals)
        jitter = (
            sum(item["jitter_ms"] * item["packets"] for item in recent_intervals) / packets if packets else 0.0
        )
        all_packets = sum(item["packets"] for item in intervals)
        all_lost = sum(item["lost_packets"] for item in intervals)
        values = [value for _, value in rtts]
        payload = {
            "state": state,
            "scenario": self.scenario_name,
            "title": self.title,
            "mode": self.mode,
            "duration_s": self.duration,
            "probe": self.probe,
            "flows": self.flows,
            "t_rel": max(0.0, t_rel),
            "message": message,
            "error": error,
            "rtt_recent": [[t, v] for t, v in rtts[-80:]],
            "rtt_last_ms": values[-1] if values else None,
            "rtt_mean_ms": sum(values) / len(values) if values else None,
            "rtt_p95_ms": traffic.percentile(values, 0.95) if values else None,
            "jitter_ms": jitter if recent_intervals else None,
            "loss_pct": 100.0 * lost / packets if packets else None,
            "loss_total_pct": 100.0 * all_lost / all_packets if all_packets else None,
            "ping_sent": highest_seq,
            "ping_received": len(values),
            "written_at": time.time(),
        }
        write_json_atomic(self.path, payload)


def write_csv(path, header, rows):
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def config_parameters(config):
    return {
        "capacity_kbps": config.capacity_kbps,
        "base_kbps": config.base_kbps,
        "floor_kbps": config.floor_kbps,
        "high_threshold": config.high_threshold,
        "low_threshold": config.low_threshold,
        "step_kbps": config.step_kbps,
        "cooldown_s": config.cooldown_s,
        "poll_interval_s": config.poll_interval_s,
        "smoothing_window": config.smoothing_window,
        "slices": list(config.slices),
    }


def save_run(out_dir, meta, collector, history, flows, config, summary):
    os.makedirs(out_dir, exist_ok=True)
    rtts, _, intervals = collector.snapshot()
    write_csv(os.path.join(out_dir, "ping.csv"), ["t_s", "rtt_ms"], rtts)
    write_csv(
        os.path.join(out_dir, "udp_intervals.csv"),
        ["t_s", "flow", "packets", "lost_packets", "jitter_ms", "throughput_mbps"],
        [
            [item["t"], item["flow"], item["packets"], item["lost_packets"], item["jitter_ms"], item["throughput_mbps"]]
            for item in intervals
        ],
    )
    header = ["t_s"]
    header += ["thr_%s_kbps" % name for name in config.slices]
    header += ["alloc_%s_kbps" % name for name in config.slices]
    header += ["drops_%s" % name for name in config.slices]
    rows = []
    for sample in history["samples"]:
        row = [round(sample["t"] - collector.t0, 3)]
        row += [round(sample["throughput_kbps"][name], 1) for name in config.slices]
        row += [sample["allocation_kbps"][name] for name in config.slices]
        row += [sample["drops"][name] for name in config.slices]
        rows.append(row)
    write_csv(os.path.join(out_dir, "timeline.csv"), header, rows)
    event_rows = [
        [round(event["t"] - collector.t0, 3), event["source"], event["target"], event["moved_kbps"], event["reason"]]
        + [event["allocation_kbps"][name] for name in config.slices]
        for event in history["events"]
    ]
    write_csv(
        os.path.join(out_dir, "events.csv"),
        ["t_s", "from_slice", "to_slice", "moved_kbps", "reason"] + ["alloc_%s_kbps" % name for name in config.slices],
        event_rows,
    )
    document = {"meta": meta, "summary": summary, "flows": flows, "parameters": config_parameters(config)}
    with open(os.path.join(out_dir, "summary.json"), "w") as handle:
        json.dump(document, handle, indent=2)


class ScenarioRun:
    def __init__(self, scenario_name, mode, out_dir=None, live_path=None, repetition=1, scenario_file=None):
        self.document = traffic.load_scenarios()
        if scenario_file:
            with open(scenario_file, "r") as handle:
                self.scenario = json.load(handle)
            self.scenario_name = self.scenario.get("id") or scenario_name or "custom"
        else:
            if scenario_name not in self.document["scenarios"]:
                raise RunError("unknown scenario '%s'" % scenario_name)
            self.scenario_name = scenario_name
            self.scenario = self.document["scenarios"][scenario_name]
        self.mode = mode
        self.out_dir = out_dir
        self.repetition = repetition
        self.config = load_config()
        self.network = load_network(slice_names=self.config.slices)
        problems = traffic.validate_scenario(self.scenario, self.network, self.config)
        if problems:
            raise RunError("invalid scenario: " + "; ".join(problems))
        self.title = self.scenario.get("title") or self.scenario_name
        self.probe = traffic.choose_probe(self.scenario, self.network, self.config)
        self.client = ControllerClient()
        self.collector = Collector()
        self.reporter = LiveReporter(
            live_path, self.scenario_name, self.title, mode, self.scenario["duration_s"], list(self.probe)
        )
        self.net = None
        self.processes = []
        self.threads = []
        self.failures = []

    def _spawn(self, host_name, command, stream_handler=None):
        host = self.net.get(host_name)
        stdout = subprocess.PIPE if stream_handler else subprocess.DEVNULL
        process = host.popen(command, stdout=stdout, stderr=subprocess.DEVNULL, universal_newlines=True)
        self.processes.append(process)
        if stream_handler:
            thread = threading.Thread(target=read_stream, args=(process.stdout, stream_handler), daemon=True)
            thread.start()
            self.threads.append(thread)
        return process

    def _start_servers(self, flows):
        for flow in flows:
            handler = None
            if flow["protocol"] == "udp":
                def handler(line, flow_id=flow["id"]):
                    interval = traffic.parse_iperf_event(line)
                    if interval is not None:
                        self.collector.add_udp(flow_id, interval)
            self._spawn(flow["receiver"], traffic.server_command(flow), handler)
        time.sleep(0.6)

    def _start_ping(self):
        sender, receiver = self.probe
        command = ["ping", "-i", "0.2", self.network.hosts[receiver].ip]

        def handler(line):
            parsed = traffic.parse_ping_line(line)
            if parsed is not None:
                self.collector.add_ping(parsed[0], parsed[1])

        self._spawn(sender, command, handler)

    def _warm_up(self, flows):
        pairs = {tuple(self.probe)}
        for flow in flows:
            pairs.add((flow["sender"], flow["receiver"]))
        for sender, receiver in sorted(pairs):
            host = self.net.get(sender)
            output = host.cmd("ping -c 2 -W 2 %s" % self.network.hosts[receiver].ip)
            if " 0% packet loss" not in output:
                raise RunError("warm-up ping %s -> %s failed" % (sender, receiver))

    def execute(self):
        from emulation.topology import build_network

        duration = float(self.scenario["duration_s"])
        flows = traffic.expand_flows(self.scenario, self.document["seed"], self.network, self.config)
        self.reporter.flows = [
            {
                "id": flow["id"],
                "src": flow["sender"],
                "dst": flow["receiver"],
                "slice": flow["slice"],
                "queue": self.config.queue_ids[flow["slice"]],
                "protocol": flow["protocol"],
                "port": flow["port"],
                "rate_mbps": flow.get("rate_mbps"),
                "start": flow["start"],
                "duration": flow["duration"],
            }
            for flow in flows
        ]
        cleanup_emulation()
        self.reporter.write("starting", None, "building topology")
        self.net = build_network(config=self.config, network=self.network)
        try:
            self.reporter.write("starting", None, "waiting for controller")
            self.client.wait_ready(timeout=45.0)
            self.client.set_mode(self.mode)
            self.client.reset()
            self._warm_up(flows)
            self.client.reset()
            self._start_servers(flows)
            self.collector.t0 = time.time()
            t0 = self.collector.t0
            self._start_ping()
            pending = list(flows)
            clients = []
            last_report = 0.0
            payload_bytes = self.document["udp_payload_bytes"]
            while True:
                elapsed = time.time() - t0
                while pending and pending[0]["start"] <= elapsed:
                    flow = pending.pop(0)
                    command = traffic.client_command(flow, payload_bytes, self.network)
                    process = self._spawn(flow["sender"], command)
                    clients.append((flow, process))
                if elapsed - last_report >= 0.5:
                    self.reporter.write("running", self.collector, "running %s" % self.title)
                    last_report = elapsed
                if elapsed >= duration + 1.5:
                    break
                time.sleep(0.1)
            for flow, process in clients:
                code = process.poll()
                if code not in (0, None):
                    self.failures.append("iperf3 client %s exited with %s" % (flow["id"], code))
            history = self.client.history(t0 - 0.5)
            samples = [s for s in history["samples"] if s["t"] >= t0]
            events = [e for e in history["events"] if e["t"] >= t0]
            history = {"samples": samples, "events": events}
            rtts, highest_seq, intervals = self.collector.snapshot()
            summary = traffic.summarize_run(rtts, highest_seq, intervals, samples, events, self.config)
            if not rtts:
                raise RunError("no latency samples were collected")
            if not samples:
                raise RunError("controller returned no throughput samples")
            if self.failures:
                raise RunError("; ".join(self.failures))
            if self.out_dir:
                meta = {
                    "scenario": self.scenario_name,
                    "title": self.title,
                    "mode": self.mode,
                    "repetition": self.repetition,
                    "seed": self.document["seed"],
                    "duration_s": duration,
                    "started_at": t0,
                    "probe": list(self.probe),
                }
                save_run(self.out_dir, meta, self.collector, history, flows, self.config, summary)
            self.reporter.write("finished", self.collector, "finished")
            return summary
        finally:
            self.shutdown()

    def shutdown(self):
        for process in self.processes:
            try:
                if process.poll() is None:
                    process.kill()
            except OSError:
                pass
        for thread in self.threads:
            thread.join(timeout=1.0)
        if self.net is not None:
            try:
                self.net.stop()
            except Exception:
                pass
            self.net = None
        cleanup_emulation()


def handle_termination(signum, frame):
    raise KeyboardInterrupt()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run one traffic scenario against the running controller")
    parser.add_argument("--scenario")
    parser.add_argument("--scenario-file")
    parser.add_argument("--mode", required=True, choices=["static", "adaptive"])
    parser.add_argument("--out-dir")
    parser.add_argument("--live-file")
    parser.add_argument("--repetition", type=int, default=1)
    arguments = parser.parse_args(argv)
    if not arguments.scenario and not arguments.scenario_file:
        parser.error("give --scenario or --scenario-file")

    signal.signal(signal.SIGTERM, handle_termination)
    signal.signal(signal.SIGINT, handle_termination)

    from mininet.log import setLogLevel

    setLogLevel("error")

    try:
        run = ScenarioRun(
            arguments.scenario,
            arguments.mode,
            arguments.out_dir,
            arguments.live_file,
            arguments.repetition,
            arguments.scenario_file,
        )
    except Exception as problem:
        print("error: %s" % problem, file=sys.stderr)
        if arguments.live_file:
            write_json_atomic(
                arguments.live_file,
                {"state": "error", "error": str(problem), "scenario": arguments.scenario, "mode": arguments.mode},
            )
        return 2

    try:
        summary = run.execute()
    except KeyboardInterrupt:
        run.reporter.write("stopped", run.collector, "stopped by user")
        print("stopped", file=sys.stderr)
        return 130
    except (RunError, ControllerUnavailable) as problem:
        run.reporter.write("error", run.collector, "run failed", str(problem))
        print("error: %s" % problem, file=sys.stderr)
        return 1
    except Exception as problem:
        run.reporter.write("error", run.collector, "run failed", "%s: %s" % (type(problem).__name__, problem))
        print("error: %s: %s" % (type(problem).__name__, problem), file=sys.stderr)
        return 1
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
