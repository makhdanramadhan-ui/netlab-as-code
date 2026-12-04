import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from netlab import (
    ExpectedAdjacency,
    RouterSpec,
    SwitchSpec,
    expected_adjacencies,
    get_ospf_neighbors,
    load_inventory_hosts,
    load_routers,
    load_switches,
    set_link_state,
)

LAB_INVENTORY = (Path(__file__).resolve().parent.parent / "inventory" / "hosts.yml").resolve()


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
    return Path(inv_env).resolve() == LAB_INVENTORY


@pytest.fixture(scope="session")
def adjacencies(routers: dict[str, RouterSpec]) -> list[ExpectedAdjacency]:
    return [
        adj
        for adj in expected_adjacencies(routers)
        if adj.router in routers and adj.peer in routers
    ]


@pytest.fixture()
def restore_r1_r2_link(has_lab_hosts: bool) -> Iterator[None]:
    try:
        yield
    finally:
        if has_lab_hosts:
            set_link_state("r1", "eth1", up=True)
            wait_until(
                lambda: any(
                    n.neighbor_id == "10.255.0.2" and n.state.startswith("Full")
                    for n in get_ospf_neighbors("r1")
                ),
                timeout=45.0,
            )
