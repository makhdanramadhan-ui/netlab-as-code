from netlab.docker import CONTAINER_PREFIX, docker_exec
from netlab.drivers import get_driver
from netlab.models import InterfaceState, MacEntry, OspfNeighbor, RouteEntry, VlanEntry


def get_ospf_neighbors(node: str, prefix: str = CONTAINER_PREFIX) -> list[OspfNeighbor]:
    return get_driver(node, prefix=prefix).get_ospf_neighbors()


def get_routes(node: str, prefix: str = CONTAINER_PREFIX) -> dict[str, list[RouteEntry]]:
    return get_driver(node, prefix=prefix).get_routes()


def get_interfaces(node: str, prefix: str = CONTAINER_PREFIX) -> dict[str, InterfaceState]:
    return get_driver(node, prefix=prefix).get_interfaces()


def set_link_state(
    node: str,
    interface: str,
    up: bool,
    prefix: str = CONTAINER_PREFIX,
) -> None:
    get_driver(node, prefix=prefix).set_link_state(interface, up=up)


def get_vlans(node: str, prefix: str = CONTAINER_PREFIX) -> list[VlanEntry]:
    driver = get_driver(node, prefix=prefix)
    if not hasattr(driver, "get_vlans"):
        return []
    return driver.get_vlans()


def get_mac_table(node: str, prefix: str = CONTAINER_PREFIX) -> list[MacEntry]:
    driver = get_driver(node, prefix=prefix)
    if not hasattr(driver, "get_mac_table"):
        return []
    return driver.get_mac_table()


def ping(
    host: str,
    target: str,
    count: int = 3,
    timeout: int = 2,
    prefix: str = CONTAINER_PREFIX,
) -> bool:
    result = docker_exec(
        host,
        ["ping", "-c", str(count), "-W", str(timeout), target],
        prefix=prefix,
        check=False,
    )
    return result.returncode == 0


def traceroute(
    host: str,
    target: str,
    max_hops: int = 10,
    prefix: str = CONTAINER_PREFIX,
) -> str:
    result = docker_exec(
        host,
        ["traceroute", "-n", "-m", str(max_hops), "-w", "1", target],
        prefix=prefix,
        check=False,
    )
    return result.stdout
