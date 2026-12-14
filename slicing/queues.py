import re
import subprocess

from slicing.algorithm import allocation_is_valid

UUID_PATTERN = re.compile(r"(\d+)=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


class QueueError(RuntimeError):
    pass


def bits_per_second(kbps):
    return int(kbps) * 1000


def build_create_command(config, allocation_kbps):
    port = config.bottleneck_port
    command = [
        "ovs-vsctl",
        "--",
        "set", "port", port, "qos=@qos",
        "--", "--id=@qos", "create", "qos", "type=linux-htb",
        "other-config:max-rate=%d" % bits_per_second(config.capacity_kbps),
    ]
    for name in config.slices:
        command.append("queues:%d=@q_%s" % (config.queue_ids[name], name))
    for name in config.slices:
        rate = bits_per_second(allocation_kbps[name])
        command.extend([
            "--", "--id=@q_%s" % name, "create", "queue",
            "other-config:min-rate=%d" % rate,
            "other-config:max-rate=%d" % rate,
        ])
    return command


def build_update_command(queue_uuids, allocation_kbps, config):
    command = ["ovs-vsctl"]
    first = True
    for name in config.slices:
        rate = bits_per_second(allocation_kbps[name])
        if not first:
            command.append("--")
        first = False
        command.extend([
            "set", "queue", queue_uuids[name],
            "other-config:min-rate=%d" % rate,
            "other-config:max-rate=%d" % rate,
        ])
    return command


def parse_queue_uuids(text, config):
    by_queue_id = {int(queue_id): uuid for queue_id, uuid in UUID_PATTERN.findall(text)}
    result = {}
    for name in config.slices:
        queue_id = config.queue_ids[name]
        if queue_id not in by_queue_id:
            raise QueueError("queue %d for slice %s not found in '%s'" % (queue_id, name, text.strip()))
        result[name] = by_queue_id[queue_id]
    return result


class QueueManager:
    def __init__(self, config, runner=None):
        self.config = config
        self.runner = runner or self._run
        self.queue_uuids = None

    @staticmethod
    def _run(command):
        completed = subprocess.run(command, capture_output=True, text=True, timeout=15)
        if completed.returncode != 0:
            raise QueueError("%s failed: %s" % (" ".join(command[:3]), completed.stderr.strip()))
        return completed.stdout

    def clear(self):
        port = self.config.bottleneck_port
        try:
            self.runner(["ovs-vsctl", "--if-exists", "clear", "port", port, "qos"])
        except QueueError:
            pass
        self.queue_uuids = None

    def configure(self, allocation_kbps):
        if not allocation_is_valid(allocation_kbps, self.config):
            raise QueueError("refusing to configure invalid allocation %r" % (allocation_kbps,))
        self.clear()
        self.runner(build_create_command(self.config, allocation_kbps))
        port = self.config.bottleneck_port
        qos_uuid = self.runner(["ovs-vsctl", "get", "port", port, "qos"]).strip()
        queues_text = self.runner(["ovs-vsctl", "get", "qos", qos_uuid, "queues"])
        self.queue_uuids = parse_queue_uuids(queues_text, self.config)

    def set_rates(self, allocation_kbps):
        if self.queue_uuids is None:
            raise QueueError("queues are not configured")
        if not allocation_is_valid(allocation_kbps, self.config):
            raise QueueError("refusing to apply invalid allocation %r" % (allocation_kbps,))
        self.runner(build_update_command(self.queue_uuids, allocation_kbps, self.config))

    def read_rates(self):
        if self.queue_uuids is None:
            raise QueueError("queues are not configured")
        rates = {}
        for name in self.config.slices:
            text = self.runner(["ovs-vsctl", "get", "queue", self.queue_uuids[name], "other-config:max-rate"])
            rates[name] = int(text.strip().strip('"')) // 1000
        return rates
