import os
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from netlab import (
    ExpectedAdjacency,
    RouterSpec,
    SwitchSpec,
    expected_adjacencies,
    load_inventory_hosts,
    load_routers,
    load_switches,
)
from netlab.lab import resolve_lab_paths


def wait_until(predicate: Callable[[], bool], timeout: float = 45.0, interval: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


@pytest.fixture(scope="session")
def routers() -> dict[str, RouterSpec]:
    all_routers = load_routers()
    inv_env = os.environ.get("NETLAB_INVENTORY")
    if not inv_env:
        return all_routers
    inv_path = Path(inv_env)
    if not inv_path.exists():
        return all_routers
    inv_hosts = load_inventory_hosts(inv_path)
    return {name: spec for name, spec in all_routers.items() if name in inv_hosts}


@pytest.fixture(scope="session")
def switches() -> dict[str, SwitchSpec]:
    all_switches = load_switches()
    inv_env = os.environ.get("NETLAB_INVENTORY")
    if not inv_env:
        return all_switches
    inv_path = Path(inv_env)
    if not inv_path.exists():
        return all_switches
    inv_hosts = load_inventory_hosts(inv_path)
    return {name: spec for name, spec in all_switches.items() if name in inv_hosts}


@pytest.fixture(scope="session")
def has_lab_hosts() -> bool:
    inv_env = os.environ.get("NETLAB_INVENTORY")
    if not inv_env:
        return True
    return Path(inv_env).resolve() == resolve_lab_paths().inventory_file.resolve()


@pytest.fixture(scope="session")
def adjacencies(routers: dict[str, RouterSpec]) -> list[ExpectedAdjacency]:
    return [
        adj
        for adj in expected_adjacencies(routers)
        if adj.router in routers and adj.peer in routers
    ]
