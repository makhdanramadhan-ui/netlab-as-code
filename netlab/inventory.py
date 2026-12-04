from dataclasses import dataclass
from ipaddress import ip_interface
from pathlib import Path

import yaml

from netlab.models import (
    ExpectedAdjacency,
    InterfaceSpec,
    RouterSpec,
    SubinterfaceSpec,
    SwitchPortSpec,
    SwitchSpec,
    VlanSpec,
)

DEFAULT_INVENTORY_DIR = Path(__file__).resolve().parent.parent / "inventory" / "host_vars"
VALID_PLATFORMS = {"frr", "routeros"}
VALID_ROLES = {"router", "switch"}
VALID_PORT_MODES = {"access", "trunk"}


@dataclass(frozen=True)
class InventoryHost:
    name: str
    ansible_host: str | None = None
    routeros_api_port: int = 8728
    routeros_api_ssl: bool = False


def load_routers(host_vars_dir: Path = DEFAULT_INVENTORY_DIR) -> dict[str, RouterSpec]:
    routers: dict[str, RouterSpec] = {}
    for path in sorted(host_vars_dir.glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        role = str(data.get("role", "router"))
        if role not in VALID_ROLES:
            raise ValueError(f"Unsupported role '{role}' in {path}")
        if role != "router":
            continue
        platform = str(data.get("platform", "frr"))
        if platform not in VALID_PLATFORMS:
            raise ValueError(f"Unsupported platform '{platform}' in {path}")
        interfaces = tuple(
            InterfaceSpec(
                name=item["name"],
                address=item.get("address"),
                ospf_network=item.get("ospf_network"),
                ospf_cost=item.get("ospf_cost"),
                passive=bool(item.get("passive", False)),
                trunk_vlans=tuple(int(v) for v in item.get("trunk_vlans", [])),
                subinterfaces=tuple(
                    SubinterfaceSpec(
                        vlan_id=int(sub["vlan_id"]),
                        address=str(sub["address"]),
                        name=str(sub.get("name", "")),
                        passive=bool(sub.get("passive", True)),
                        isolated=bool(sub.get("isolated", False)),
                    )
                    for sub in item.get("subinterfaces", [])
                ),
            )
            for item in data.get("interfaces", [])
        )
        routers[path.stem] = RouterSpec(
            name=path.stem,
            router_id=data["router_id"],
            loopback=data["loopback"],
            interfaces=interfaces,
            platform=platform,
            role=role,
        )
    return routers


def load_switches(host_vars_dir: Path = DEFAULT_INVENTORY_DIR) -> dict[str, SwitchSpec]:
    switches: dict[str, SwitchSpec] = {}
    for path in sorted(host_vars_dir.glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        role = str(data.get("role", "router"))
        if role not in VALID_ROLES:
            raise ValueError(f"Unsupported role '{role}' in {path}")
        if role != "switch":
            continue
        platform = str(data.get("platform", "routeros"))
        if platform not in VALID_PLATFORMS:
            raise ValueError(f"Unsupported platform '{platform}' in {path}")
        vlans = tuple(
            VlanSpec(
                id=int(v["id"]),
                name=str(v["name"]),
                isolated=bool(v.get("isolated", False)),
            )
            for v in data.get("vlans", [])
        )
        ports: list[SwitchPortSpec] = []
        for item in data.get("interfaces", []):
            mode = str(item.get("mode", "access"))
            if mode not in VALID_PORT_MODES:
                raise ValueError(f"Unsupported switch port mode '{mode}' in {path}")
            ports.append(
                SwitchPortSpec(
                    name=str(item["name"]),
                    mode=mode,
                    access_vlan=int(item["access_vlan"])
                    if item.get("access_vlan") is not None
                    else None,
                    allowed_vlans=tuple(int(v) for v in item.get("allowed_vlans", [])),
                )
            )
        switches[path.stem] = SwitchSpec(
            name=path.stem,
            platform=platform,
            vlans=vlans,
            ports=tuple(ports),
            role=role,
        )
    return switches


def load_inventory_hosts(inventory_path: Path) -> dict[str, InventoryHost]:
    data = yaml.safe_load(inventory_path.read_text(encoding="utf-8")) or {}
    all_section = data.get("all", {})
    hosts: dict[str, InventoryHost] = {}

    def _collect(node: dict[str, object]) -> None:
        raw_hosts = node.get("hosts")
        if isinstance(raw_hosts, dict):
            for name, raw_vars in raw_hosts.items():
                vars_map = raw_vars if isinstance(raw_vars, dict) else {}
                host_val = vars_map.get("ansible_host")
                port_val = vars_map.get("routeros_api_port", 8728)
                ssl_val = vars_map.get("routeros_api_ssl", False)
                hosts[str(name)] = InventoryHost(
                    name=str(name),
                    ansible_host=str(host_val) if host_val else None,
                    routeros_api_port=int(port_val)
                    if isinstance(port_val, int | str) and str(port_val).isdigit()
                    else 8728,
                    routeros_api_ssl=bool(ssl_val) if isinstance(ssl_val, bool) else False,
                )
        children = node.get("children")
        if isinstance(children, dict):
            for child in children.values():
                if isinstance(child, dict):
                    _collect(child)

    if isinstance(all_section, dict):
        _collect(all_section)
    return hosts


def expected_adjacencies(routers: dict[str, RouterSpec]) -> list[ExpectedAdjacency]:
    by_network: dict[str, list[tuple[str, str, str, str]]] = {}
    for router in routers.values():
        for iface in router.interfaces:
            if iface.passive or not iface.address:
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
            if iface.passive and iface.address:
                lans.append(str(ip_interface(iface.address).network))
            for sub in iface.subinterfaces:
                if sub.passive and not sub.isolated:
                    lans.append(str(ip_interface(sub.address).network))
    return sorted(set(lans))
