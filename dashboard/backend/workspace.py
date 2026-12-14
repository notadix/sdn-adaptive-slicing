import json
import os
import re
import threading

from emulation import traffic
from slicing.config import DEFAULT_CONFIG_PATH, PROJECT_ROOT, ConfigError, load_raw_config, validate_config
from slicing.network import DEFAULT_NETWORK_PATH, NetworkError, load_raw_network, validate_network

RUNTIME_DIR = os.path.join(PROJECT_ROOT, "runtime")
PROFILE_CONFIG_PATH = os.path.join(RUNTIME_DIR, "slicing.json")
PROFILE_NETWORK_PATH = os.path.join(RUNTIME_DIR, "network.json")
CUSTOM_SCENARIOS_PATH = os.path.join(RUNTIME_DIR, "custom_scenarios.json")
TEMPLATES_PATH = os.path.join(PROJECT_ROOT, "config", "templates.json")
COMPARE_DIR = os.path.join(RUNTIME_DIR, "compare")


class ProfileError(ValueError):
    def __init__(self, messages):
        if isinstance(messages, str):
            messages = [messages]
        super(ProfileError, self).__init__("; ".join(messages))
        self.messages = messages


def write_json(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(payload, handle, indent=2)
    os.replace(temporary, path)


class Profile:
    def __init__(self):
        self.lock = threading.RLock()
        self.apply_environment()

    def config_path(self):
        return PROFILE_CONFIG_PATH if os.path.isfile(PROFILE_CONFIG_PATH) else DEFAULT_CONFIG_PATH

    def network_path(self):
        return PROFILE_NETWORK_PATH if os.path.isfile(PROFILE_NETWORK_PATH) else DEFAULT_NETWORK_PATH

    def apply_environment(self):
        os.environ["SLICING_CONFIG"] = self.config_path()
        os.environ["SLICING_NETWORK"] = self.network_path()

    def customized(self):
        return os.path.isfile(PROFILE_CONFIG_PATH) or os.path.isfile(PROFILE_NETWORK_PATH)

    def raw(self):
        with self.lock:
            return load_raw_config(self.config_path()), load_raw_network(self.network_path())

    def resolved(self):
        raw_config, raw_network = self.raw()
        config = validate_config(raw_config)
        network = validate_network(raw_network, config.slices)
        return config, network

    @staticmethod
    def validate(raw_config, raw_network):
        try:
            config = validate_config(raw_config)
            network = validate_network(raw_network, config.slices)
        except (ConfigError, NetworkError) as problem:
            raise ProfileError(str(problem))
        return config, network

    def save(self, raw_config, raw_network):
        with self.lock:
            self.validate(raw_config, raw_network)
            write_json(PROFILE_CONFIG_PATH, raw_config)
            write_json(PROFILE_NETWORK_PATH, raw_network)
            self.apply_environment()

    def save_config_only(self, raw_config):
        with self.lock:
            validate_config(raw_config)
            write_json(PROFILE_CONFIG_PATH, raw_config)
            if not os.path.isfile(PROFILE_NETWORK_PATH):
                write_json(PROFILE_NETWORK_PATH, load_raw_network(DEFAULT_NETWORK_PATH))
            self.apply_environment()

    def reset(self):
        with self.lock:
            for path in (PROFILE_CONFIG_PATH, PROFILE_NETWORK_PATH):
                if os.path.isfile(path):
                    os.remove(path)
            self.apply_environment()


def slugify(title):
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    if not slug or not slug[0].isalpha():
        slug = "s_" + slug
    return slug[:32].rstrip("_") or "custom"


class ScenarioStore:
    def __init__(self):
        self.lock = threading.RLock()

    def _read(self):
        try:
            with open(CUSTOM_SCENARIOS_PATH) as handle:
                data = json.load(handle)
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def custom(self):
        with self.lock:
            return self._read()

    def builtin(self):
        return traffic.load_scenarios()["scenarios"]

    def everything(self):
        merged = {}
        for name, scenario in self.builtin().items():
            merged[name] = dict(scenario, custom=False)
        for name, scenario in self.custom().items():
            merged[name] = dict(scenario, custom=True)
        return merged

    def find(self, name):
        return self.everything().get(name)

    def save(self, definition, config, network):
        title = definition.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ProfileError("give the scenario a name")
        problems = traffic.validate_scenario(definition, network, config)
        if problems:
            raise ProfileError(problems)
        scenario_id = slugify(title)
        if scenario_id in self.builtin():
            scenario_id = scenario_id + "_custom"
        stored = {
            "id": scenario_id,
            "title": title.strip(),
            "description": str(definition.get("description") or "").strip()[:200],
            "duration_s": definition["duration_s"],
            "flows": definition["flows"],
        }
        if definition.get("probe"):
            stored["probe"] = definition["probe"]
        with self.lock:
            data = self._read()
            data[scenario_id] = stored
            write_json(CUSTOM_SCENARIOS_PATH, data)
        return stored

    def delete(self, scenario_id):
        with self.lock:
            data = self._read()
            if scenario_id not in data:
                return False
            del data[scenario_id]
            write_json(CUSTOM_SCENARIOS_PATH, data)
            return True


def load_templates():
    with open(TEMPLATES_PATH) as handle:
        return json.load(handle)["templates"]


def find_template(template_id):
    for template in load_templates():
        if template["id"] == template_id:
            return template
    return None


def check_bundle(slicing, network, scenario_list):
    config, resolved = Profile.validate(slicing, network)
    problems = []
    if not isinstance(scenario_list, list):
        raise ProfileError("scenarios must be a list")
    for item in scenario_list:
        found = traffic.validate_scenario(item, resolved, config)
        if found:
            problems.append("%s: %s" % (item.get("title", "scenario"), "; ".join(found)))
    if problems:
        raise ProfileError(problems)
    return config, resolved
