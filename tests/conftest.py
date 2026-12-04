import time
from collections.abc import Callable, Iterator

import pytest

from netlab import (
    ExpectedAdjacency,
    RouterSpec,
    expected_adjacencies,
    get_ospf_neighbors,
    load_routers,
    set_link_state,
)


def wait_until(predicate: Callable[[], bool], timeout: float = 45.0, interval: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


@pytest.fixture(scope="session")
def routers() -> dict[str, RouterSpec]:
    return load_routers()


@pytest.fixture(scope="session")
def adjacencies(routers: dict[str, RouterSpec]) -> list[ExpectedAdjacency]:
    return expected_adjacencies(routers)


@pytest.fixture()
def restore_r1_r2_link() -> Iterator[None]:
    try:
        yield
    finally:
        set_link_state("r1", "eth1", up=True)
        wait_until(
            lambda: any(
                n.neighbor_id == "10.255.0.2" and n.state.startswith("Full")
                for n in get_ospf_neighbors("r1")
            ),
            timeout=45.0,
        )
