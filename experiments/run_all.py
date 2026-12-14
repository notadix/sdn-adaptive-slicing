import argparse
import json
import os
import signal
import subprocess
import sys
import time

from emulation import traffic
from emulation.cleanup import full_cleanup, leftovers
from emulation.controller_process import ControllerProcess
from slicing.config import PROJECT_ROOT, RESULTS_DIR

RUNS_DIR = os.path.join(RESULTS_DIR, "runs")
LOG_PATH = os.path.join(RESULTS_DIR, "experiment_log.txt")
MODES = ("static", "adaptive")
MAX_RETRIES = 2


class Interrupted(Exception):
    pass


def log(message):
    line = "%s  %s" % (time.strftime("%H:%M:%S"), message)
    print(line, flush=True)
    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(LOG_PATH, "a") as handle:
        handle.write(line + "\n")


def run_directory(scenario, mode, repetition):
    return os.path.join(RUNS_DIR, "%s_%s_rep%d" % (scenario, mode, repetition))


def run_once(scenario, mode, repetition, duration):
    out_dir = run_directory(scenario, mode, repetition)
    command = [
        sys.executable, "-m", "emulation.scenario_runner",
        "--scenario", scenario,
        "--mode", mode,
        "--out-dir", out_dir,
        "--repetition", str(repetition),
    ]
    environment = dict(os.environ)
    environment["PYTHONPATH"] = PROJECT_ROOT + os.pathsep + environment.get("PYTHONPATH", "")
    process = subprocess.Popen(
        command,
        cwd=PROJECT_ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=duration + 120)
    except subprocess.TimeoutExpired:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        process.communicate()
        raise RuntimeError("run timed out after %d s" % (duration + 120))
    except BaseException:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        process.communicate()
        raise
    if process.returncode != 0:
        raise RuntimeError("runner exit %d: %s" % (process.returncode, stderr.strip()[-400:]))
    return json.loads(stdout.strip().splitlines()[-1])


def run_with_retries(scenario, mode, repetition, duration):
    last_problem = None
    for attempt in range(MAX_RETRIES + 1):
        full_cleanup()
        controller = ControllerProcess(mode)
        try:
            controller.start()
            summary = run_once(scenario, mode, repetition, duration)
            return summary
        except KeyboardInterrupt:
            raise
        except Exception as problem:
            last_problem = problem
            log("RETRY %s %s rep%d attempt %d failed: %s" % (scenario, mode, repetition, attempt + 1, problem))
        finally:
            controller.stop()
            full_cleanup()
    raise RuntimeError("giving up on %s %s rep%d: %s" % (scenario, mode, repetition, last_problem))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run all scenarios for static and adaptive slicing")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--scenarios", nargs="*")
    parser.add_argument("--modes", nargs="*", default=list(MODES))
    parser.add_argument("--fresh", action="store_true", help="remove previous results first")
    arguments = parser.parse_args(argv)

    document = traffic.load_scenarios()
    scenario_names = arguments.scenarios or list(document["scenarios"])
    for name in scenario_names:
        if name not in document["scenarios"]:
            parser.error("unknown scenario %s" % name)

    if arguments.fresh and os.path.isdir(RUNS_DIR):
        import shutil

        shutil.rmtree(RUNS_DIR)

    failures = []
    started = time.time()
    try:
        for repetition in range(1, arguments.repetitions + 1):
            for scenario in scenario_names:
                duration = document["scenarios"][scenario]["duration_s"]
                for mode in arguments.modes:
                    log("START %s %s rep%d" % (scenario, mode, repetition))
                    try:
                        summary = run_with_retries(scenario, mode, repetition, duration)
                        log(
                            "DONE  %s %s rep%d rtt_mean=%.1fms p95=%.1fms jitter=%.2fms loss=%.1f%% realloc=%d"
                            % (
                                scenario, mode, repetition, summary["rtt_mean_ms"], summary["rtt_p95_ms"],
                                summary["jitter_ms"], summary["udp_loss_pct"], summary["reallocations"],
                            )
                        )
                    except RuntimeError as problem:
                        failures.append(str(problem))
                        log("FAIL  %s" % problem)
    except KeyboardInterrupt:
        log("interrupted, cleaning up")
        full_cleanup()
        return 130
    finally:
        full_cleanup()

    remaining = leftovers()
    log("finished in %.0f s, failures=%d, leftovers=%s" % (time.time() - started, len(failures), remaining))
    return 1 if failures or remaining else 0


if __name__ == "__main__":
    sys.exit(main())
