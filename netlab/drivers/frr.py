from netlab.docker import CONTAINER_PREFIX, docker_exec, vtysh_json
from netlab.models import BfdPeer, InterfaceState, NextHop, OspfNeighbor, RouteEntry


class FrrDriver:
    def __init__(self, node: str, prefix: str = CONTAINER_PREFIX) -> None:
        self._node = node
        self._prefix = prefix

    def get_ospf_neighbors(self) -> list[OspfNeighbor]:
        data = vtysh_json(self._node, "show ip ospf neighbor", prefix=self._prefix)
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

    def get_routes(self) -> dict[str, list[RouteEntry]]:
        data = vtysh_json(self._node, "show ip route", prefix=self._prefix)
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

    def get_interfaces(self) -> dict[str, InterfaceState]:
        data = vtysh_json(self._node, "show interface", prefix=self._prefix)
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

    def get_bfd_peers(self) -> list[BfdPeer]:
        data = vtysh_json(self._node, "show bfd peers", prefix=self._prefix)
        entries = data if isinstance(data, list) else data.get("peers", [])
        peers: list[BfdPeer] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            peers.append(
                BfdPeer(
                    interface=str(entry.get("interface", "")),
                    peer=str(entry.get("peer", "")),
                    status=str(entry.get("status", "")).lower(),
                )
            )
        return peers

    def set_link_state(self, interface: str, up: bool) -> None:
        action = "up" if up else "down"
        docker_exec(self._node, ["ip", "link", "set", interface, action], prefix=self._prefix)
