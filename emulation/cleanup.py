import os
import re
import subprocess
import sys
import time

from slicing import layout

STALE_INTERFACE = re.compile(r"^(s[12]|h[0-9]+)-eth[0-9]+$")


def _run(command, timeout=30):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def kill_traffic_processes():
    for pattern in ("iperf3", "ping -i", "mininet:"):
        _run(["pkill", "-9", "-f", pattern])


def remove_bridges():
    for name in layout.SWITCH_NAMES.values():
        _run(["ovs-vsctl", "--if-exists", "del-br", name])


def remove_stale_links():
    listing = _run(["ip", "-o", "link", "show"])
    if listing is None:
        return
    for line in listing.stdout.splitlines():
        parts = line.split(": ")
        if len(parts) < 2:
            continue
        name = parts[1].split("@")[0]
        if STALE_INTERFACE.match(name):
            _run(["ip", "link", "delete", name])


def remove_qos_records():
    _run(["ovs-vsctl", "--all", "destroy", "qos"])
    _run(["ovs-vsctl", "--all", "destroy", "queue"])


def cleanup_emulation():
    kill_traffic_processes()
    remove_bridges()
    time.sleep(0.3)
    remove_stale_links()
    remove_qos_records()


def kill_controllers():
    _run(["pkill", "-9", "-f", "ryu-manager"])


def full_cleanup():
    kill_controllers()
    kill_traffic_processes()
    _run(["mn", "-c"], timeout=60)
    cleanup_emulation()


def leftovers():
    found = {}
    checks = {
        "iperf3": ["pgrep", "-f", "iperf3"],
        "ping": ["pgrep", "-f", "ping -i"],
        "mininet": ["pgrep", "-f", "mininet:"],
        "controller": ["pgrep", "-f", "ryu-manager"],
    }
    for label, command in checks.items():
        result = _run(command)
        if result is not None and result.stdout.strip():
            own = {str(os.getpid())}
            pids = [pid for pid in result.stdout.split() if pid not in own]
            if pids:
                found[label] = pids
    bridges = _run(["ovs-vsctl", "list-br"])
    if bridges is not None:
        names = [name for name in bridges.stdout.split() if name in layout.SWITCH_NAMES.values()]
        if names:
            found["bridges"] = names
    qos = _run(["ovs-vsctl", "--bare", "--columns=_uuid", "list", "qos"])
    if qos is not None and qos.stdout.strip():
        found["qos"] = qos.stdout.split()
    return found


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--full":
        full_cleanup()
    else:
        cleanup_emulation()
    remaining = leftovers()
    if remaining:
        print("leftovers: %s" % remaining)
        sys.exit(1)
    print("clean")
