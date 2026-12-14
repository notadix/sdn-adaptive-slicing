import pytest

from dashboard.backend.workspace import ProfileError, check_bundle, find_template, load_templates


def test_there_are_several_templates_with_unique_ids():
    templates = load_templates()
    assert len(templates) >= 3
    assert len({item["id"] for item in templates}) == len(templates)


@pytest.mark.parametrize("template", load_templates(), ids=lambda item: item["id"])
def test_every_template_is_fully_valid(template):
    config, network = check_bundle(template["slicing"], template["network"], template.get("scenarios", []))
    assert sum(config.base_kbps.values()) == config.capacity_kbps
    assert len(network.hosts) >= 4
    assert template.get("scenarios")


def test_bundle_with_a_scenario_that_does_not_fit_is_rejected():
    template = find_template("office")
    scenario = dict(template["scenarios"][0])
    scenario["flows"] = [dict(scenario["flows"][0], src="h9")]
    with pytest.raises(ProfileError, match="unknown sender"):
        check_bundle(template["slicing"], template["network"], [scenario])


def test_find_template_returns_none_for_unknown():
    assert find_template("nope") is None
