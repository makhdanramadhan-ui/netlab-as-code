from ipaddress import ip_interface
from pathlib import Path

import yaml

from netlab.models import ExpectedAdjacency, InterfaceSpec, RouterSpec

DEFAULT_INVENTORY_DIR = Path(__file__).resolve().parent.parent / "inventory" / "host_vars"


def load_routers(host_vars_dir: Path = DEFAULT_INVENTORY_DIR) -> dict[str, RouterSpec]:
    routers: dict[str, RouterSpec] = {}
    for path in sorted(host_vars_dir.glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        interfaces = tuple(
            InterfaceSpec(
                name=item["name"],
                address=item["address"],
                ospf_network=item.get("ospf_network"),
                ospf_cost=item.get("ospf_cost"),
                passive=bool(item.get("passive", False)),
            )
            for item in data.get("interfaces", [])
        )
        routers[path.stem] = RouterSpec(
            name=path.stem,
            router_id=data["router_id"],
            loopback=data["loopback"],
            interfaces=interfaces,
        )
    return routers


def expected_adjacencies(routers: dict[str, RouterSpec]) -> list[ExpectedAdjacency]:
    by_network: dict[str, list[tuple[str, str, str, str]]] = {}
    for router in routers.values():
        for iface in router.interfaces:
            if iface.passive:
                continue
            parsed = ip_interface(iface.address)
            net_key = str(parsed.network)
            by_network.setdefault(net_key, []).append(
                (router.name, router.router_id, iface.name, str(parsed.ip))
            )

    adjacencies: list[ExpectedAdjacency] = []
    for endpoints in by_network.values():
        if len(endpoints) != 2:
            continue
        (r_a, id_a, if_a, ip_a), (r_b, id_b, if_b, ip_b) = endpoints
        adjacencies.append(
            ExpectedAdjacency(
                router=r_a,
                interface=if_a,
                peer=r_b,
                peer_router_id=id_b,
                peer_ip=ip_b,
            )
        )
        adjacencies.append(
            ExpectedAdjacency(
                router=r_b,
                interface=if_b,
                peer=r_a,
                peer_router_id=id_a,
                peer_ip=ip_a,
            )
        )
    return adjacencies


def expected_loopbacks(routers: dict[str, RouterSpec]) -> dict[str, str]:
    return {name: router.loopback for name, router in routers.items()}


def expected_lans(routers: dict[str, RouterSpec]) -> list[str]:
    lans: list[str] = []
    for router in routers.values():
        for iface in router.interfaces:
            if iface.passive:
                lans.append(str(ip_interface(iface.address).network))
    return sorted(set(lans))
