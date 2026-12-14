import pytest

from slicing.queues import (
    QueueError,
    QueueManager,
    build_create_command,
    build_update_command,
    parse_queue_uuids,
)

UUIDS = {
    "realtime": "11111111-1111-1111-1111-111111111111",
    "besteffort": "22222222-2222-2222-2222-222222222222",
    "bulk": "33333333-3333-3333-3333-333333333333",
}


def test_create_command_contains_every_queue(config):
    joined = " ".join(build_create_command(config, config.base_kbps))
    assert "type=linux-htb" in joined
    assert "other-config:max-rate=10000000" in joined
    assert "queues:1=@q_realtime" in joined
    assert "other-config:min-rate=3000000" in joined
    assert "other-config:max-rate=4000000" in joined


def test_update_command_is_single_transaction(config):
    command = build_update_command(UUIDS, {"realtime": 5000, "besteffort": 2000, "bulk": 3000}, config)
    assert command[0] == "ovs-vsctl"
    assert command.count("--") == 2
    assert command.count("set") == 3
    assert "other-config:max-rate=5000000" in command


def test_parse_queue_uuids(config):
    text = "{1=%s, 2=%s, 3=%s}" % (UUIDS["realtime"], UUIDS["besteffort"], UUIDS["bulk"])
    assert parse_queue_uuids(text, config) == UUIDS


def test_parse_queue_uuids_missing_queue(config):
    with pytest.raises(QueueError):
        parse_queue_uuids("{1=%s}" % UUIDS["realtime"], config)


def test_manager_refuses_invalid_allocation(config):
    calls = []
    manager = QueueManager(config, runner=lambda command: calls.append(command) or "")
    with pytest.raises(QueueError):
        manager.configure({"realtime": 0, "besteffort": 5000, "bulk": 5000})
    assert calls == []


def test_manager_set_rates_requires_configuration(config):
    manager = QueueManager(config, runner=lambda command: "")
    with pytest.raises(QueueError):
        manager.set_rates(dict(config.base_kbps))


def test_manager_full_flow(config):
    calls = []

    def runner(command):
        calls.append(command)
        if command[:3] == ["ovs-vsctl", "get", "port"]:
            return "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa\n"
        if command[:3] == ["ovs-vsctl", "get", "qos"]:
            return "{1=%s, 2=%s, 3=%s}\n" % (UUIDS["realtime"], UUIDS["besteffort"], UUIDS["bulk"])
        return ""

    manager = QueueManager(config, runner=runner)
    manager.configure(dict(config.base_kbps))
    manager.set_rates({"realtime": 4000, "besteffort": 3000, "bulk": 3000})
    assert manager.queue_uuids == UUIDS
    assert "other-config:max-rate=4000000" in calls[-1]
