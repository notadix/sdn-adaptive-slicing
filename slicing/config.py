import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, Tuple

from slicing import layout

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "slicing.json")
RESULTS_DIR = os.environ.get("SLICING_RESULTS_DIR") or os.path.join(PROJECT_ROOT, "results")

MIN_SLICES = 2
MAX_SLICES = 5
SLICE_NAME = re.compile(r"^[a-z][a-z0-9_]{1,15}$")
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

TUNABLE_KEYS = (
    "poll_interval_s",
    "smoothing_window",
    "high_threshold",
    "low_threshold",
    "step_fraction",
    "cooldown_s",
    "priority_floor_fraction",
    "hard_floor_fraction",
    "min_move_kbps",
)


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class SlicingConfig:
    capacity_kbps: int
    poll_interval_s: float
    smoothing_window: int
    slices: Tuple[str, ...]
    labels: Dict[str, str]
    colors: Dict[str, str]
    queue_ids: Dict[str, int]
    base_kbps: Dict[str, int]
    floor_kbps: Dict[str, int]
    priority_slice: str
    default_slice: str
    high_threshold: float
    low_threshold: float
    step_kbps: int
    cooldown_s: float
    min_move_kbps: int
    bottleneck_port: str
    trunk_txqueuelen: int
    priority_floor_fraction: float = 0.0
    hard_floor_fraction: float = 0.0
    step_fraction: float = 0.0
    base_share: Dict[str, float] = field(default_factory=dict)


def _require_number(raw, key, errors, minimum=None, maximum=None, integer=False):
    if key not in raw:
        errors.append("missing key '%s'" % key)
        return None
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append("'%s' must be a number, got %r" % (key, value))
        return None
    if integer and int(value) != value:
        errors.append("'%s' must be a whole number, got %r" % (key, value))
        return None
    if minimum is not None and value < minimum:
        errors.append("'%s' must be at least %s, got %r" % (key, minimum, value))
        return None
    if maximum is not None and value > maximum:
        errors.append("'%s' must be at most %s, got %r" % (key, maximum, value))
        return None
    return value


def _validate_slices(entries, errors):
    if not isinstance(entries, list) or not (MIN_SLICES <= len(entries) <= MAX_SLICES):
        errors.append("'slices' must be a list of %d to %d slices" % (MIN_SLICES, MAX_SLICES))
        return None
    names = []
    for position, entry in enumerate(entries):
        label = "slice #%d" % (position + 1)
        if not isinstance(entry, dict):
            errors.append("%s must be an object" % label)
            return None
        name = entry.get("name")
        if not isinstance(name, str) or not SLICE_NAME.match(name):
            errors.append("%s: name %r must be 2 to 16 lowercase letters, digits or underscores" % (label, name))
            return None
        if name in names:
            errors.append("duplicate slice name %s" % name)
            return None
        names.append(name)
        if not isinstance(entry.get("label"), str) or not entry["label"].strip():
            errors.append("slice %s needs a label" % name)
            return None
        if not isinstance(entry.get("color"), str) or not COLOR.match(entry["color"]):
            errors.append("slice %s needs a colour like #1a2b3c" % name)
            return None
        share = entry.get("base_share")
        if isinstance(share, bool) or not isinstance(share, (int, float)) or share <= 0:
            errors.append("slice %s needs a positive base_share" % name)
            return None
    if sum(entry["base_share"] for entry in entries) < 1 - 1e-6 or sum(entry["base_share"] for entry in entries) > 1 + 1e-6:
        errors.append("base shares must sum to 1.0, got %.4f" % sum(entry["base_share"] for entry in entries))
        return None
    priority = [entry["name"] for entry in entries if entry.get("priority") is True]
    if len(priority) != 1:
        errors.append("exactly one slice must be marked as the priority slice")
        return None
    return entries


def validate_config(raw):
    errors = []
    if not isinstance(raw, dict):
        raise ConfigError("configuration must be a JSON object")

    capacity = _require_number(raw, "link_capacity_kbps", errors, minimum=1000, maximum=1000000, integer=True)
    poll = _require_number(raw, "poll_interval_s", errors, minimum=0.2, maximum=10)
    window = _require_number(raw, "smoothing_window", errors, minimum=1, maximum=20, integer=True)
    high = _require_number(raw, "high_threshold", errors, minimum=0.05, maximum=1.0)
    low = _require_number(raw, "low_threshold", errors, minimum=0.0, maximum=0.95)
    step_fraction = _require_number(raw, "step_fraction", errors, minimum=0.01, maximum=0.5)
    cooldown = _require_number(raw, "cooldown_s", errors, minimum=0.0, maximum=120)
    priority_floor = _require_number(raw, "priority_floor_fraction", errors, minimum=0.01, maximum=0.9)
    hard_floor = _require_number(raw, "hard_floor_fraction", errors, minimum=0.01, maximum=0.5)
    min_move = _require_number(raw, "min_move_kbps", errors, minimum=1, integer=True)
    txqueuelen = _require_number(raw, "trunk_txqueuelen", errors, minimum=10, maximum=10000, integer=True)

    entries = _validate_slices(raw.get("slices"), errors)

    if high is not None and low is not None and low >= high:
        errors.append("'low_threshold' (%s) must be below 'high_threshold' (%s)" % (low, high))

    if errors:
        raise ConfigError("invalid configuration: " + "; ".join(errors))

    names = tuple(entry["name"] for entry in entries)
    priority_slice = [entry["name"] for entry in entries if entry["priority"] is True][0]
    non_priority = [name for name in names if name != priority_slice]
    default_slice = non_priority[0]

    floor_kbps = {}
    for name in names:
        fraction = priority_floor if name == priority_slice else hard_floor
        floor_kbps[name] = int(round(capacity * fraction))

    base_share = {entry["name"]: float(entry["base_share"]) for entry in entries}
    base_kbps = {name: int(round(capacity * base_share[name])) for name in names}
    largest = max(names, key=lambda name: base_kbps[name])
    base_kbps[largest] += capacity - sum(base_kbps.values())

    for name in names:
        if base_kbps[name] < floor_kbps[name]:
            errors.append(
                "base allocation of '%s' (%d kbps) is below its floor (%d kbps)"
                % (name, base_kbps[name], floor_kbps[name])
            )
    if sum(floor_kbps.values()) >= capacity:
        errors.append("floors add up to %d kbps which leaves no room to reallocate" % sum(floor_kbps.values()))

    step_kbps = int(round(capacity * step_fraction))
    if step_kbps < min_move:
        errors.append("step (%d kbps) is smaller than 'min_move_kbps' (%d kbps)" % (step_kbps, min_move))

    if errors:
        raise ConfigError("invalid configuration: " + "; ".join(errors))

    return SlicingConfig(
        capacity_kbps=int(capacity),
        poll_interval_s=float(poll),
        smoothing_window=int(window),
        slices=names,
        labels={entry["name"]: entry["label"].strip() for entry in entries},
        colors={entry["name"]: entry["color"] for entry in entries},
        queue_ids={name: index + 1 for index, name in enumerate(names)},
        base_kbps=base_kbps,
        floor_kbps=floor_kbps,
        priority_slice=priority_slice,
        default_slice=default_slice,
        high_threshold=float(high),
        low_threshold=float(low),
        step_kbps=step_kbps,
        cooldown_s=float(cooldown),
        min_move_kbps=int(min_move),
        bottleneck_port=layout.BOTTLENECK_PORT_NAME,
        trunk_txqueuelen=int(txqueuelen),
        priority_floor_fraction=float(priority_floor),
        hard_floor_fraction=float(hard_floor),
        step_fraction=float(step_fraction),
        base_share=base_share,
    )


def load_raw_config(path=None):
    path = path or os.environ.get("SLICING_CONFIG") or DEFAULT_CONFIG_PATH
    try:
        with open(path, "r") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise ConfigError("configuration file not found: %s" % path)
    except json.JSONDecodeError as problem:
        raise ConfigError("configuration file %s is not valid JSON: %s" % (path, problem))


def load_config(path=None):
    return validate_config(load_raw_config(path))
