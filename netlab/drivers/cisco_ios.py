from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from netmiko import ConnectHandler
from netmiko.exceptions import NetmikoBaseException
from ntc_templates.parse import parse_output

from netlab.drivers.base import DriverError
from netlab.models import InterfaceState, MacEntry, NextHop, OspfNeighbor, RouteEntry, VlanEntry

_PROTO_MAP = {
    "O": "ospf",
    "C": "connected",
    "L": "connected",
    "S": "static",
    "B": "bgp",
    "D": "eigrp",
    "R": "rip",
}


def _expand_vlan_list(spec: str) -> list[int]:
    vlans: list[int] = []
    for token in spec.split(","):
        part = token.strip()
        if not part or part.lower() == "none":
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            if lo_s.isdigit() and hi_s.isdigit():
                vlans.extend(range(int(lo_s), int(hi_s) + 1))
        elif part.isdigit():
            vlans.append(int(part))
    return vlans


def _parse_trunk_vlans(raw_trunk: str) -> dict[int, list[str]]:
    tagged_by_vlan: dict[int, list[str]] = {}
    in_section = False
    prefer_active = "Vlans allowed and active in management domain" in raw_trunk
    target_header = (
        "Vlans allowed and active in management domain"
        if prefer_active
        else "Vlans allowed on trunk"
    )
    for line in raw_trunk.splitlines():
        stripped = line.strip()
        if not stripped:
            in_section = False
            continue
        if target_header in stripped:
            in_section = True
            continue
        if not in_section:
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        port, vlan_spec = parts[0], parts[1]
        for vid in _expand_vlan_list(vlan_spec):
            bucket = tagged_by_vlan.setdefault(vid, [])
            if port not in bucket:
                bucket.append(port)
    return tagged_by_vlan


def parse_ospf_neighbors(raw: str) -> list[OspfNeighbor]:
    rows = parse_output(platform="cisco_ios", command="show ip ospf neighbor", data=raw)
    neighbors: list[OspfNeighbor] = []
    for row in rows:
        raw_state = str(row.get("state", "")).strip()
        head = raw_state.split("/")[0].strip().lower()
        state = "Full" if head == "full" else raw_state
        neighbors.append(
            OspfNeighbor(
                neighbor_id=str(row.get("neighbor_id", "")),
                state=state,
                interface=str(row.get("interface", "")),
                address=str(row.get("ip_address", "")),
            )
        )
    return neighbors


def parse_routes(raw: str) -> dict[str, list[RouteEntry]]:
    rows = parse_output(platform="cisco_ios", command="show ip route", data=raw)
    grouped: dict[tuple[str, str, int], list[NextHop]] = {}
    for row in rows:
        network = str(row.get("network", "")).strip()
        prefix_len = str(row.get("prefix_length", "")).strip()
        if not network or not prefix_len:
            continue
        prefix = f"{network}/{prefix_len}"
        raw_proto = str(row.get("protocol", "")).strip().upper()
        protocol = _PROTO_MAP.get(raw_proto, raw_proto.lower() or "unknown")
        metric_raw = str(row.get("metric", "")).strip()
        metric = int(metric_raw) if metric_raw.isdigit() else 0
        nh_ip = str(row.get("nexthop_ip", "")).strip() or None
        nh_if = str(row.get("nexthop_if", "")).strip()
        key = (prefix, protocol, metric)
        grouped.setdefault(key, []).append(NextHop(ip=nh_ip, interface=nh_if, active=True))

    routes: dict[str, list[RouteEntry]] = {}
    for (prefix, protocol, metric), hops in grouped.items():
        routes.setdefault(prefix, []).append(
            RouteEntry(
                prefix=prefix,
                protocol=protocol,
                selected=True,
                metric=metric,
                nexthops=tuple(hops),
            )
        )
    return routes


def parse_interfaces(raw_ifaces: str, raw_brief: str = "") -> dict[str, InterfaceState]:
    interfaces: dict[str, InterfaceState] = {}
    if raw_ifaces.strip():
        rows = parse_output(platform="cisco_ios", command="show interfaces", data=raw_ifaces)
        for row in rows:
            name = str(row.get("interface", "")).strip()
            if not name:
                continue
            link_status = str(row.get("link_status", "")).strip().lower()
            proto_status = str(row.get("protocol_status", "")).strip().lower()
            admin_up = "administratively down" not in link_status
            oper_up = link_status == "up" and proto_status.startswith("up")
            ip_addr = str(row.get("ip_address", "")).strip()
            prefix_len = str(row.get("prefix_length", "")).strip()
            addresses = (f"{ip_addr}/{prefix_len}",) if ip_addr and prefix_len else ()
            interfaces[name] = InterfaceState(
                name=name,
                admin_up=admin_up,
                oper_up=oper_up,
                addresses=addresses,
            )

    if raw_brief.strip():
        brief_rows = parse_output(
            platform="cisco_ios", command="show ip interface brief", data=raw_brief
        )
        for row in brief_rows:
            name = str(row.get("interface", "")).strip()
            if not name or name in interfaces:
                continue
            status = str(row.get("status", "")).strip().lower()
            proto = str(row.get("proto", "")).strip().lower()
            ip_addr = str(row.get("ip_address", "")).strip()
            addresses = (f"{ip_addr}/32",) if ip_addr and ip_addr.lower() != "unassigned" else ()
            interfaces[name] = InterfaceState(
                name=name,
                admin_up="administratively down" not in status,
                oper_up=status == "up" and proto == "up",
                addresses=addresses,
            )

    if "Loopback0" in interfaces and "lo" not in interfaces:
        lo0 = interfaces["Loopback0"]
        interfaces["lo"] = InterfaceState(
            name="lo",
            admin_up=lo0.admin_up,
            oper_up=lo0.oper_up,
            addresses=lo0.addresses,
        )
    return interfaces


def parse_vlans(raw_vlan: str, raw_trunk: str = "") -> list[VlanEntry]:
    rows = parse_output(platform="cisco_ios", command="show vlan", data=raw_vlan)
    tagged_map = _parse_trunk_vlans(raw_trunk) if raw_trunk.strip() else {}
    vlans: list[VlanEntry] = []
    for row in rows:
        vid_raw = str(row.get("vlan_id", "")).strip()
        if not vid_raw.isdigit():
            continue
        vid = int(vid_raw)
        raw_ifaces = row.get("interfaces") or []
        untagged = tuple(sorted(str(p).strip() for p in raw_ifaces if str(p).strip()))
        tagged = tuple(sorted(tagged_map.get(vid, [])))
        vlans.append(
            VlanEntry(
                vlan_id=vid,
                bridge="bridge0",
                tagged=tagged,
                untagged=untagged,
            )
        )
    return sorted(vlans, key=lambda v: v.vlan_id)


def parse_mac_table(raw: str) -> list[MacEntry]:
    rows = parse_output(platform="cisco_ios", command="show mac address-table", data=raw)
    entries: list[MacEntry] = []
    for row in rows:
        mac = str(row.get("destination_address", "")).strip()
        if not mac:
            continue
        vid_raw = str(row.get("vlan_id", "1")).strip()
        vid = int(vid_raw) if vid_raw.isdigit() else 1
        mac_type = str(row.get("type", "")).strip().lower()
        ports = row.get("destination_port") or []
        iface = str(ports[0]).strip() if ports else ""
        entries.append(
            MacEntry(
                mac_address=mac,
                vlan_id=vid,
                interface=iface,
                dynamic=mac_type == "dynamic",
                local=mac_type == "static",
            )
        )
    return entries


class CiscoIosDriver:
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        port: int = 22,
        secret: str = "",
        timeout: float = 10.0,
    ) -> None:
        self._host = host
        self._username = username
        self._password = password
        self._port = port
        self._secret = secret or password
        self._timeout = timeout

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @contextmanager
    def _ssh(self) -> Iterator[Any]:
        try:
            conn = ConnectHandler(
                device_type="cisco_ios",
                host=self._host,
                port=self._port,
                username=self._username,
                password=self._password,
                secret=self._secret,
                conn_timeout=int(self._timeout),
            )
        except (NetmikoBaseException, OSError) as exc:
            raise DriverError(f"Cisco IOS SSH connection failed for {self._host}: {exc}") from exc
        try:
            yield conn
        except NetmikoBaseException as exc:
            raise DriverError(f"Cisco IOS SSH command failed for {self._host}: {exc}") from exc
        finally:
            conn.disconnect()

    def get_ospf_neighbors(self) -> list[OspfNeighbor]:
        with self._ssh() as conn:
            raw = conn.send_command("show ip ospf neighbor")
        return parse_ospf_neighbors(raw)

    def get_routes(self) -> dict[str, list[RouteEntry]]:
        with self._ssh() as conn:
            raw = conn.send_command("show ip route")
        return parse_routes(raw)

    def get_interfaces(self) -> dict[str, InterfaceState]:
        with self._ssh() as conn:
            raw_ifaces = conn.send_command("show interfaces")
            raw_brief = conn.send_command("show ip interface brief")
        return parse_interfaces(raw_ifaces, raw_brief)

    def set_link_state(self, interface: str, up: bool) -> None:
        cmd = "no shutdown" if up else "shutdown"
        with self._ssh() as conn:
            conn.enable()
            conn.send_config_set([f"interface {interface}", cmd])

    def get_vlans(self) -> list[VlanEntry]:
        with self._ssh() as conn:
            raw_vlan = conn.send_command("show vlan")
            raw_trunk = conn.send_command("show interfaces trunk")
        return parse_vlans(raw_vlan, raw_trunk)

    def get_mac_table(self) -> list[MacEntry]:
        with self._ssh() as conn:
            raw = conn.send_command("show mac address-table")
        return parse_mac_table(raw)
