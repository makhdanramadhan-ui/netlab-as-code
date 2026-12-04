from netlab.docker import CONTAINER_PREFIX, docker_exec, vtysh_json
from netlab.models import InterfaceState, NextHop, OspfNeighbor, RouteEntry


def get_ospf_neighbors(node: str, prefix: str = CONTAINER_PREFIX) -> list[OspfNeighbor]:
    data = vtysh_json(node, "show ip ospf neighbor", prefix=prefix)
    neighbors: list[OspfNeighbor] = []
    for neighbor_id, entries in data.get("neighbors", {}).items():
        for entry in entries:
            iface_raw = entry.get("ifaceName", "")
            iface = iface_raw.split(":")[0]
            state = entry.get("nbrState") or entry.get("state") or ""
            neighbors.append(
                OspfNeighbor(
                    neighbor_id=neighbor_id,
                    state=state,
                    interface=iface,
                    address=entry.get("ifaceAddress", ""),
                )
            )
    return neighbors


def get_routes(node: str, prefix: str = CONTAINER_PREFIX) -> dict[str, list[RouteEntry]]:
    data = vtysh_json(node, "show ip route", prefix=prefix)
    routes: dict[str, list[RouteEntry]] = {}
    for route_prefix, entries in data.items():
        parsed: list[RouteEntry] = []
        for entry in entries:
            nexthops = tuple(
                NextHop(
                    ip=nh.get("ip"),
                    interface=nh.get("interfaceName", ""),
                    active=bool(nh.get("active", False)),
                )
                for nh in entry.get("nexthops", [])
            )
            parsed.append(
                RouteEntry(
                    prefix=entry.get("prefix", route_prefix),
                    protocol=entry.get("protocol", ""),
                    selected=bool(entry.get("selected", False)),
                    metric=int(entry.get("metric", 0)),
                    nexthops=nexthops,
                )
            )
        routes[route_prefix] = parsed
    return routes


def get_interfaces(node: str, prefix: str = CONTAINER_PREFIX) -> dict[str, InterfaceState]:
    data = vtysh_json(node, "show interface", prefix=prefix)
    interfaces: dict[str, InterfaceState] = {}
    for name, entry in data.items():
        addrs = tuple(item.get("address", "") for item in entry.get("ipAddresses", []))
        interfaces[name] = InterfaceState(
            name=name,
            admin_up=entry.get("administrativeStatus") == "up",
            oper_up=entry.get("operationalStatus") == "up",
            addresses=addrs,
        )
    return interfaces


def set_link_state(
    node: str,
    interface: str,
    up: bool,
    prefix: str = CONTAINER_PREFIX,
) -> None:
    action = "up" if up else "down"
    docker_exec(node, ["ip", "link", "set", interface, action], prefix=prefix)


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
