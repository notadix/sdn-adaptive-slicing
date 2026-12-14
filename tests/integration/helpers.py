import re
import subprocess
import time

from emulation.cleanup import cleanup_emulation, full_cleanup
from emulation.controller_client import ControllerClient
from emulation.controller_process import ControllerProcess
from emulation.topology import build_network
from slicing import layout

RT_UDP_PORT = layout.port_block_base(0, "udp")
BE_TCP_PORT = layout.port_block_base(1, "tcp")
BULK_TCP_PORT = layout.port_block_base(2, "tcp")

QUEUE_LINE = re.compile(r"queue (\d+): bytes=(\d+), pkts=(\d+), errors=(\d+)")


class Emulation:
    def __init__(self, app):
        self.app = app
        self.controller = ControllerProcess(app)
        self.client = ControllerClient(timeout=3.0)
        self.net = None
        self.processes = []

    def start(self):
        full_cleanup()
        self.controller.start()
        self.net = build_network()
        self.client.wait_ready(timeout=45.0)
        self.client.reset()

    def stop(self):
        for process in self.processes:
            try:
                if process.poll() is None:
                    process.kill()
            except OSError:
                pass
        self.processes = []
        if self.net is not None:
            try:
                self.net.stop()
            except Exception:
                pass
            self.net = None
        self.controller.stop()
        full_cleanup()

    def server(self, host, port, udp=False):
        command = ["iperf3", "-s", "-p", str(port), "-1"]
        process = self.net.get(host).popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.processes.append(process)
        return process

    def client_flow(self, host, target_ip, port, seconds, udp_mbps=None, tcp_mbps=None):
        command = ["iperf3", "-c", target_ip, "-p", str(port), "-t", str(seconds)]
        if udp_mbps is not None:
            command += ["-u", "-l", "1200", "-w", "4M", "-b", "%gM" % udp_mbps]
        elif tcp_mbps is not None:
            command += ["-b", "%gM" % tcp_mbps]
        process = self.net.get(host).popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.processes.append(process)
        return process

    def start_saturating_traffic(self, seconds, realtime=True, besteffort=True, bulk=True):
        if realtime:
            self.server("h2", RT_UDP_PORT)
        if besteffort:
            self.server("h4", BE_TCP_PORT)
        if bulk:
            self.server("h6", BULK_TCP_PORT)
        time.sleep(0.6)
        if realtime:
            self.client_flow("h1", "10.0.0.2", RT_UDP_PORT, seconds, udp_mbps=6)
        if besteffort:
            self.client_flow("h3", "10.0.0.4", BE_TCP_PORT, seconds)
        if bulk:
            self.client_flow("h5", "10.0.0.6", BULK_TCP_PORT, seconds)


def queue_counters(switch="s1", port=layout.TRUNK_PORT):
    output = subprocess.run(
        ["ovs-ofctl", "-O", "OpenFlow13", "queue-stats", switch, str(port)],
        capture_output=True,
        text=True,
        timeout=10,
    ).stdout
    return {
        int(queue): {"bytes": int(b), "packets": int(p), "errors": int(e)}
        for queue, b, p, e in QUEUE_LINE.findall(output)
    }


def sample_state(client, seconds, interval=1.0):
    samples = []
    end = time.time() + seconds
    while time.time() < end:
        samples.append(client.state())
        time.sleep(interval)
    return samples
