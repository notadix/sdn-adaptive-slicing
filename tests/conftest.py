import os

import pytest

from slicing.config import load_config


@pytest.fixture(scope="session")
def config():
    return load_config()


def pytest_collection_modifyitems(config, items):
    if os.geteuid() == 0:
        return
    skip = pytest.mark.skip(reason="needs root")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
