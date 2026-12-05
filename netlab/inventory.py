from dataclasses import dataclass
from ipaddress import ip_interface
from pathlib import Path

import yaml

from netlab.lab import LABS_DIR, resolve_lab_paths
from netlab.models import (
    ApSpec,
    ApVlanSpec,
    BfdSpec,
    ExpectedAdjacency,
    InterfaceSpec,
    OspfTimersSpec,
    RadioSpec,
    RouterSpec,
    SpfThrottleSpec,
    SsidSpec,
    StaticRouteSpec,
    SubinterfaceSpec,
    SwitchPortSpec,
    SwitchSpec,
    VlanSpec,
)

DEFAULT_INVENTORY_DIR = LABS_DIR / "sample" / "host_vars"
VALID_PLATFORMS = {"frr", "routeros", "openwrt", "cisco_ios"}
VALID_ROLES = {"router", "switch", "ap"}
VALID_PORT_MODES = {"access", "trunk"}


def default_host_vars_dir() -> Path:
    return resolve_lab_paths().host_vars_dir


@dataclass(frozen=True)
class InventoryHost:
    name: str
    ansible_host: str | None = None
    ansible_port: int = 22
    routeros_api_port: int = 8728
    routeros_api_ssl: bool = False


def _parse_bfd_spec(raw: object, path: Path, iface_name: str) -> BfdSpec | None:
    if raw is None or raw is False:
        return None
    if raw is True:
        return BfdSpec()
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid bfd config on interface '{iface_name}' in {path}")
    enabled = bool(raw.get("enabled", True))
    if not enabled:
        return None
    min_rx = int(raw.get("min_rx", raw.get("min_rx_ms", 100)))
    min_tx = int(raw.get("min_tx", raw.get("min_tx_ms", 100)))
    multiplier = int(raw.get("multiplier", 3))
    if min_rx <= 0 or min_tx <= 0 or multiplier <= 0:
        raise ValueError(
            f"BFD timers/multiplier must be positive on interface '{iface_name}' in {path}"
        )
    return BfdSpec(enabled=True, min_rx_ms=min_rx, min_tx_ms=min_tx, multiplier=multiplier)


def _parse_ospf_timers(raw: object, path: Path) -> OspfTimersSpec | None:
    if raw is None or raw is False:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid ospf config in {path}")
    spf_raw = raw.get("spf_throttle")
    spf: SpfThrottleSpec | None = None
    if spf_raw is not None:
        if not isinstance(spf_raw, dict):
            raise ValueError(f"Invalid ospf.spf_throttle config in {path}")
        delay_ms = int(spf_raw.get("delay_ms", 0))
        initial_hold_ms = int(spf_raw.get("initial_hold_ms", 50))
        max_hold_ms = int(spf_raw.get("max_hold_ms", 500))
        if delay_ms < 0 or initial_hold_ms <= 0 or max_hold_ms < initial_hold_ms:
            raise ValueError(f"Invalid ospf.spf_throttle values in {path}")
        spf = SpfThrottleSpec(
            delay_ms=delay_ms,
            initial_hold_ms=initial_hold_ms,
            max_hold_ms=max_hold_ms,
        )
    lsa_min_arrival_ms = (
        int(raw["lsa_min_arrival_ms"]) if raw.get("lsa_min_arrival_ms") is not None else None
    )
    lsa_throttle_ms = (
        int(raw["lsa_throttle_ms"]) if raw.get("lsa_throttle_ms") is not None else None
    )
    if lsa_min_arrival_ms is not None and lsa_min_arrival_ms < 0:
        raise ValueError(f"Invalid ospf.lsa_min_arrival_ms in {path}")
    if lsa_throttle_ms is not None and lsa_throttle_ms < 0:
        raise ValueError(f"Invalid ospf.lsa_throttle_ms in {path}")
    if spf is None and lsa_min_arrival_ms is None and lsa_throttle_ms is None:
        return None
    return OspfTimersSpec(
        spf_throttle=spf,
        lsa_min_arrival_ms=lsa_min_arrival_ms,
        lsa_throttle_ms=lsa_throttle_ms,
    )


def _load_inventory_ospf_default(host_vars_dir: Path) -> object:
    hosts_file = host_vars_dir.parent / "hosts.yml"
    if not hosts_file.is_file():
        return None
    inv = yaml.safe_load(hosts_file.read_text(encoding="utf-8"))
    if not isinstance(inv, dict):
        return None
    all_section = inv.get("all")
    if not isinstance(all_section, dict):
        return None
    vars_section = all_section.get("vars")
    if not isinstance(vars_section, dict):
        return None
    return vars_section.get("ospf")


def load_routers(host_vars_dir: Path | None = None) -> dict[str, RouterSpec]:
    target_dir = host_vars_dir or default_host_vars_dir()
    inv_ospf = _load_inventory_ospf_default(target_dir)
    routers: dict[str, RouterSpec] = {}
    for path in sorted(target_dir.glob("*.yml")):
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
                ospf_area=str(item.get("ospf_area", "0")),
                bfd=_parse_bfd_spec(item.get("bfd"), path, item["name"]),
                trunk_vlans=tuple(int(v) for v in item.get("trunk_vlans", [])),
                subinterfaces=tuple(
                    SubinterfaceSpec(
                        vlan_id=int(sub["vlan_id"]),
                        address=str(sub["address"]),
                        name=str(sub.get("name", "")),
                        passive=bool(sub.get("passive", True)),
                        isolated=bool(sub.get("isolated", False)),
                        ospf_area=str(sub.get("ospf_area", "0")),
                    )
                    for sub in item.get("subinterfaces", [])
                ),
            )
            for item in data.get("interfaces", [])
        )
        static_routes = tuple(
            StaticRouteSpec(prefix=str(sr["prefix"]), next_hop=str(sr["next_hop"]))
            for sr in data.get("static_routes", [])
        )
        raw_ospf = data.get("ospf", inv_ospf)
        routers[path.stem] = RouterSpec(
            name=path.stem,
            router_id=data["router_id"],
            loopback=data["loopback"],
            interfaces=interfaces,
            platform=platform,
            role=role,
            static_routes=static_routes,
            ospf=_parse_ospf_timers(raw_ospf, path),
        )
    return routers


def load_switches(host_vars_dir: Path | None = None) -> dict[str, SwitchSpec]:
    target_dir = host_vars_dir or default_host_vars_dir()
    switches: dict[str, SwitchSpec] = {}
    for path in sorted(target_dir.glob("*.yml")):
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


def load_aps(host_vars_dir: Path | None = None) -> dict[str, ApSpec]:
    target_dir = host_vars_dir or default_host_vars_dir()
    aps: dict[str, ApSpec] = {}
    for path in sorted(target_dir.glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        role = str(data.get("role", "router"))
        if role not in VALID_ROLES:
            raise ValueError(f"Unsupported role '{role}' in {path}")
        if role != "ap":
            continue
        platform = str(data.get("platform", "openwrt"))
        if platform not in VALID_PLATFORMS:
            raise ValueError(f"Unsupported platform '{platform}' in {path}")
        radios = tuple(
            RadioSpec(
                name=str(r["name"]),
                band=str(r["band"]),
                channel=int(r["channel"]),
                htmode=str(r.get("htmode", "HT20")),
            )
            for r in data.get("radios", [])
        )
        vlans = tuple(
            ApVlanSpec(
                id=int(v["id"]),
                name=str(v["name"]),
                bridge=str(v.get("bridge", f"br-vlan{int(v['id'])}")),
                address=str(v["address"]) if v.get("address") else None,
            )
            for v in data.get("vlans", [])
        )
        ssids = tuple(
            SsidSpec(
                name=str(s["name"]),
                vlan_id=int(s["vlan_id"]),
                security=str(s.get("security", "wpa2-psk")),
                passphrase_env=str(s["passphrase_env"]),
                radios=tuple(str(rn) for rn in s.get("radios", [])),
                guest_isolation=bool(s.get("guest_isolation", False)),
                hidden=bool(s.get("hidden", False)),
            )
            for s in data.get("ssids", [])
        )
        mgmt_vlan = data.get("management_vlan")
        aps[path.stem] = ApSpec(
            name=path.stem,
            platform=platform,
            uplink=str(data.get("uplink", "eth1")),
            country=str(data.get("country", "US")),
            radios=radios,
            vlans=vlans,
            ssids=ssids,
            management_vlan=int(mgmt_vlan) if mgmt_vlan is not None else None,
            role=role,
        )
    return aps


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
                ssh_port_val = vars_map.get("ansible_port", 22)
                port_val = vars_map.get("routeros_api_port", 8728)
                ssl_val = vars_map.get("routeros_api_ssl", False)
                hosts[str(name)] = InventoryHost(
                    name=str(name),
                    ansible_host=str(host_val) if host_val else None,
                    ansible_port=int(ssh_port_val)
                    if isinstance(ssh_port_val, int | str) and str(ssh_port_val).isdigit()
                    else 22,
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
