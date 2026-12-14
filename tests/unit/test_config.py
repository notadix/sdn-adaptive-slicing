import copy
import json

import pytest

from slicing.config import ConfigError, TUNABLE_KEYS, load_config, validate_config


@pytest.fixture
def raw():
    with open("config/slicing.json") as handle:
        return json.load(handle)


def test_shipped_config_is_valid(raw):
    config = validate_config(raw)
    assert sum(config.base_kbps.values()) == config.capacity_kbps
    assert config.floor_kbps["realtime"] == 2000
    assert config.step_kbps == 2000
    assert config.priority_slice == "realtime"
    assert config.default_slice == "besteffort"
    assert config.queue_ids == {"realtime": 1, "besteffort": 2, "bulk": 3}
    assert config.bottleneck_port == "s1-eth32"


def test_four_slice_configuration_is_accepted(raw):
    raw["slices"] = [
        {"name": "voice", "label": "Voice", "color": "#ff0000", "base_share": 0.25, "priority": True},
        {"name": "video", "label": "Video", "color": "#00ff00", "base_share": 0.25, "priority": False},
        {"name": "web", "label": "Web", "color": "#0000ff", "base_share": 0.25, "priority": False},
        {"name": "backup", "label": "Backup", "color": "#aaaaaa", "base_share": 0.25, "priority": False},
    ]
    config = validate_config(raw)
    assert config.slices == ("voice", "video", "web", "backup")
    assert config.queue_ids["backup"] == 4
    assert sum(config.base_kbps.values()) == config.capacity_kbps
    assert config.priority_slice == "voice"


def test_capacity_can_be_changed(raw):
    raw["link_capacity_kbps"] = 50000
    config = validate_config(raw)
    assert config.step_kbps == 10000
    assert sum(config.base_kbps.values()) == 50000


def test_low_threshold_must_be_below_high(raw):
    raw["low_threshold"] = 0.9
    with pytest.raises(ConfigError, match="low_threshold"):
        validate_config(raw)


def test_base_share_must_sum_to_one(raw):
    raw["slices"][2]["base_share"] = 0.5
    with pytest.raises(ConfigError, match="sum to 1.0"):
        validate_config(raw)


def test_missing_key_is_reported(raw):
    del raw["cooldown_s"]
    with pytest.raises(ConfigError, match="missing key 'cooldown_s'"):
        validate_config(raw)


def test_wrong_type_is_reported(raw):
    raw["high_threshold"] = "high"
    with pytest.raises(ConfigError, match="high_threshold"):
        validate_config(raw)


def test_base_below_floor_is_reported(raw):
    raw["slices"][0]["base_share"] = 0.1
    raw["slices"][1]["base_share"] = 0.4
    raw["slices"][2]["base_share"] = 0.5
    with pytest.raises(ConfigError, match="below its floor"):
        validate_config(raw)


def test_too_few_or_too_many_slices_rejected(raw):
    one = copy.deepcopy(raw)
    one["slices"] = one["slices"][:1]
    with pytest.raises(ConfigError, match="slices"):
        validate_config(one)
    many = copy.deepcopy(raw)
    many["slices"] = [
        {"name": "s%d" % index, "label": "S", "color": "#123456", "base_share": 1 / 6, "priority": index == 0}
        for index in range(6)
    ]
    with pytest.raises(ConfigError, match="slices"):
        validate_config(many)


def test_duplicate_slice_names_rejected(raw):
    raw["slices"][1]["name"] = "realtime"
    with pytest.raises(ConfigError, match="duplicate slice name"):
        validate_config(raw)


def test_exactly_one_priority_slice_required(raw):
    raw["slices"][1]["priority"] = True
    with pytest.raises(ConfigError, match="priority"):
        validate_config(raw)
    raw["slices"][1]["priority"] = False
    raw["slices"][0]["priority"] = False
    with pytest.raises(ConfigError, match="priority"):
        validate_config(raw)


def test_bad_slice_name_and_colour_rejected(raw):
    raw["slices"][0]["name"] = "Real Time"
    with pytest.raises(ConfigError, match="name"):
        validate_config(raw)
    raw["slices"][0]["name"] = "realtime"
    raw["slices"][0]["color"] = "red"
    with pytest.raises(ConfigError, match="colour"):
        validate_config(raw)


def test_non_object_rejected():
    with pytest.raises(ConfigError, match="JSON object"):
        validate_config([1, 2, 3])


def test_missing_file_message(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(str(tmp_path / "nope.json"))


def test_bad_json_message(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{ nope")
    with pytest.raises(ConfigError, match="not valid JSON"):
        load_config(str(path))


def test_every_tunable_key_exists_in_shipped_config(raw):
    for key in TUNABLE_KEYS:
        assert key in raw
