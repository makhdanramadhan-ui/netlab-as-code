from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from netlab.lab import LABS_DIR

PKT_FORMAT_VERSION = "3.1.1"
PKT_FORMAT_PIP_SPEC = (
    "packet-tracer-pkt-format @ "
    "git+https://github.com/aacanadaa/packet-tracer-pkt-format.git@v3.1.1"
)
PKT_INSTALL_COMMAND = f'uv tool install "{PKT_FORMAT_PIP_SPEC}"'

_HOST_IMAGE = (
    "ghcr.io/hellt/network-multitool:latest"
    "@sha256:a8d96c19e593e227d7b16d320a04256ba00434028f0adb9f7da206bf098c7140"
)
_FRR_IMAGE = "quay.io/frrouting/frr:10.7.1"
_ROUTEROS_IMAGE = "vrnetlab/mikrotik_routeros:7.18.2"

_DAEMONS_TEXT = """bgpd=no
ospfd=yes
ospf6d=no
ripd=no
ripngd=no
isisd=no
pimd=no
ldpd=no
nhrpd=no
eigrpd=no
babeld=no
sharpd=no
pbrd=no
bfdd=no
fabricd=no
vrrpd=no
pathd=no
"""

_VALID_LAB_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
_CTRL_BYTES_RE = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_BENIGN_GLOBAL_PREFIXES = (
    "!",
    "version ",
    "service ",
    "no service ",
    "no ip domain-lookup",
    "no ip domain lookup",
    "ip domain-lookup",
    "ip cef",
    "no ip cef",
    "ipv6 unicast-routing",
    "spanning-tree mode ",
    "spanning-tree extend ",
    "boot-start-marker",
    "boot-end-marker",
    "enable ",
    "username ",
    "line con",
    "line aux",
    "line vty",
    "login",
    "transport input",
    "exec-timeout",
    "logging synchronous",
    "password ",
    "banner ",
    "end",
    "building configuration",
    "current configuration",
)

_BENIGN_IFACE_LINES = (
    "no ip address",
    "no shutdown",
    "duplex ",
    "speed ",
    "media-type ",
    "negotiation ",
    "fair-queue",
    "clock rate ",
    "bandwidth ",
    "description ",
    "switchport trunk encapsulation ",
)

_WELL_KNOWN_PORTS = {
    "ftp": "21",
    "ssh": "22",
    "telnet": "23",
    "smtp": "25",
    "domain": "53",
    "www": "80",
    "http": "80",
    "https": "443",
    "pop3": "110",
    "snmp": "161",
}


class ImportInputError(ValueError):
    pass


@dataclass(frozen=True)
class UnsupportedEntry:
    device: str
    line_no: int | None
    line: str
    reason: str


@dataclass
class ParsedInterface:
    name: str
    address: str | None = None
    shutdown: bool = False
    ospf_cost: int | None = None
    ospf_network: str | None = None
    ospf_area: str | None = None
    encapsulation_vlan: int | None = None
    switchport_mode: str | None = None
    access_vlan: int | None = None
    allowed_vlans: list[int] = field(default_factory=list)
    access_groups: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class ParsedOspfNetwork:
    network: str
    wildcard: str
    area: str


@dataclass
class ParsedStaticRoute:
    prefix: str
    next_hop: str


@dataclass
class ParsedAclRule:
    acl_name: str
    action: str
    protocol: str
    src: str
    dst: str
    port: str | None = None


@dataclass
class ParsedDeviceConfig:
    hostname: str
    source_name: str
    role: str
    vlans: dict[int, str] = field(default_factory=dict)
    interfaces: dict[str, ParsedInterface] = field(default_factory=dict)
    ospf_pid: str | None = None
    ospf_router_id: str | None = None
    ospf_networks: list[ParsedOspfNetwork] = field(default_factory=list)
    ospf_passive_default: bool = False
    ospf_passive_ifaces: set[str] = field(default_factory=set)
    ospf_no_passive_ifaces: set[str] = field(default_factory=set)
    static_routes: list[ParsedStaticRoute] = field(default_factory=list)
    acl_rules: list[ParsedAclRule] = field(default_factory=list)
    unsupported: list[UnsupportedEntry] = field(default_factory=list)


@dataclass
class PktHostInfo:
    name: str
    role: str
    ip_cidr: str | None
    gateway: str | None
    position: tuple[float, float] | None


@dataclass
class PktLinkInfo:
    a_device: str
    a_port: str
    b_device: str
    b_port: str


@dataclass
class ImportResult:
    lab_name: str
    lab_dir: Path
    report_path: Path
    devices_mapped: int
    routers: list[str]
    switches: list[str]
    hosts: list[str]
    unsupported_count: int


def _normalize_node_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip()).strip("-_").lower()
    if not cleaned or not cleaned[0].isalnum():
        cleaned = f"node-{cleaned}" if cleaned else "node"
    return cleaned


def _iface_sort_key(name: str) -> tuple[int, tuple[int, ...], str]:
    lower = name.lower()
    if lower.startswith("loopback"):
        rank = 0
    elif lower.startswith(("gigabitethernet", "gi")):
        rank = 1
    elif lower.startswith(("fastethernet", "fa")):
        rank = 2
    elif lower.startswith(("ethernet", "eth")):
        rank = 3
    elif lower.startswith(("serial", "se")):
        rank = 4
    elif lower.startswith("vlan"):
        rank = 5
    else:
        rank = 6
    nums = tuple(int(m) for m in re.findall(r"\d+", name))
    return (rank, nums, lower)


def _expand_vlan_list(raw: str) -> list[int]:
    vlans: list[int] = []
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            start_s, end_s = token.split("-", 1)
            start_v, end_v = int(start_s), int(end_s)
            vlans.extend(range(start_v, end_v + 1))
        else:
            vlans.append(int(token))
    return sorted(set(vlans))


def _wildcard_to_cidr(ip_str: str, wildcard_str: str) -> str:
    ip_int = int(ipaddress.IPv4Address(ip_str))
    wc_int = int(ipaddress.IPv4Address(wildcard_str))
    mask_int = (~wc_int) & 0xFFFFFFFF
    net = ipaddress.IPv4Network(
        (ip_int & mask_int, str(ipaddress.IPv4Address(mask_int))), strict=False
    )
    return str(net)


def _ip_in_wildcard(ip_str: str, net_str: str, wildcard_str: str) -> bool:
    ip_int = int(ipaddress.IPv4Address(ip_str))
    net_int = int(ipaddress.IPv4Address(net_str))
    wc_int = int(ipaddress.IPv4Address(wildcard_str))
    mask_int = (~wc_int) & 0xFFFFFFFF
    return (ip_int & mask_int) == (net_int & mask_int)


def _parse_acl_endpoint(tokens: list[str], idx: int) -> tuple[str | None, int]:
    if idx >= len(tokens):
        return None, idx
    tok = tokens[idx].lower()
    if tok == "any":
        return "any", idx + 1
    if tok == "host" and idx + 1 < len(tokens):
        try:
            ipaddress.IPv4Address(tokens[idx + 1])
            return f"{tokens[idx + 1]}/32", idx + 2
        except ValueError:
            return None, idx
    try:
        ipaddress.IPv4Address(tokens[idx])
    except ValueError:
        return None, idx
    if idx + 1 < len(tokens):
        try:
            ipaddress.IPv4Address(tokens[idx + 1])
            return _wildcard_to_cidr(tokens[idx], tokens[idx + 1]), idx + 2
        except ValueError:
            pass
    return f"{tokens[idx]}/32", idx + 1


def _parse_acl_statement(acl_name: str, stmt: str, extended: bool) -> ParsedAclRule | None:
    tokens = stmt.split()
    if len(tokens) < 2:
        return None
    action_raw = tokens[0].lower()
    if action_raw not in ("permit", "deny"):
        return None
    action = "accept" if action_raw == "permit" else "drop"

    if not extended:
        src, next_idx = _parse_acl_endpoint(tokens, 1)
        if src is None or next_idx != len(tokens):
            return None
        return ParsedAclRule(acl_name=acl_name, action=action, protocol="any", src=src, dst="any")

    if len(tokens) < 4:
        return None
    proto = tokens[1].lower()
    if proto == "ip":
        proto = "any"
    if proto not in ("any", "tcp", "udp", "icmp", "ospf"):
        return None
    src, idx = _parse_acl_endpoint(tokens, 2)
    if src is None:
        return None
    dst, idx = _parse_acl_endpoint(tokens, idx)
    if dst is None:
        return None

    port: str | None = None
    if idx < len(tokens):
        if tokens[idx].lower() == "eq" and idx + 1 < len(tokens) and idx + 2 == len(tokens):
            raw_port = tokens[idx + 1].lower()
            port = _WELL_KNOWN_PORTS.get(raw_port, raw_port)
            if not port.isdigit():
                return None
        else:
            return None
    return ParsedAclRule(
        acl_name=acl_name,
        action=action,
        protocol=proto,
        src=src,
        dst=dst,
        port=port,
    )


def parse_cisco_config(text: str, source_name: str) -> ParsedDeviceConfig:
    hostname = Path(source_name).stem
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("hostname "):
            hostname = stripped.split(None, 1)[1].strip()
            break

    cfg = ParsedDeviceConfig(hostname=hostname, source_name=source_name, role="router")
    mode = "global"
    current_iface: ParsedInterface | None = None
    current_vlan_id: int | None = None
    current_acl_name: str | None = None
    current_acl_extended = False
    unsupported_block: str | None = None

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        is_indented = raw_line[:1].isspace()
        lower = stripped.lower()

        if stripped == "!":
            mode = "global"
            current_iface = None
            current_vlan_id = None
            current_acl_name = None
            unsupported_block = None
            continue

        if not is_indented and mode != "global":
            mode = "global"
            current_iface = None
            current_vlan_id = None
            current_acl_name = None
            unsupported_block = None

        if unsupported_block is not None and is_indented:
            cfg.unsupported.append(
                UnsupportedEntry(hostname, line_no, stripped, f"Unsupported {unsupported_block}")
            )
            continue

        if mode == "interface" and current_iface is not None and is_indented:
            if lower in _BENIGN_IFACE_LINES or any(
                lower.startswith(p) for p in _BENIGN_IFACE_LINES
            ):
                continue
            if lower == "shutdown":
                current_iface.shutdown = True
                continue
            m = re.match(r"^ip\s+address\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)$", lower)
            if m:
                net = ipaddress.IPv4Interface(f"{m.group(1)}/{m.group(2)}")
                current_iface.address = str(net)
                continue
            m = re.match(r"^encapsulation\s+dot1q\s+(\d+)$", lower)
            if m:
                current_iface.encapsulation_vlan = int(m.group(1))
                continue
            m = re.match(r"^ip\s+ospf\s+cost\s+(\d+)$", lower)
            if m:
                current_iface.ospf_cost = int(m.group(1))
                continue
            m = re.match(r"^ip\s+ospf\s+network\s+(\S+)$", lower)
            if m:
                current_iface.ospf_network = m.group(1)
                continue
            m = re.match(r"^ip\s+ospf\s+(\d+)\s+area\s+(\S+)$", lower)
            if m:
                current_iface.ospf_area = m.group(2)
                continue
            if lower == "switchport mode access":
                current_iface.switchport_mode = "access"
                continue
            if lower == "switchport mode trunk":
                current_iface.switchport_mode = "trunk"
                continue
            m = re.match(r"^switchport\s+access\s+vlan\s+(\d+)$", lower)
            if m:
                current_iface.switchport_mode = current_iface.switchport_mode or "access"
                current_iface.access_vlan = int(m.group(1))
                continue
            m = re.match(r"^switchport\s+trunk\s+allowed\s+vlan\s+(?:add\s+)?(.+)$", lower)
            if m:
                current_iface.switchport_mode = "trunk"
                vids = _expand_vlan_list(m.group(1))
                current_iface.allowed_vlans = sorted(set(current_iface.allowed_vlans + vids))
                continue
            m = re.match(r"^ip\s+access-group\s+(\S+)\s+(in|out)$", stripped, re.IGNORECASE)
            if m:
                current_iface.access_groups.append((m.group(1), m.group(2).lower()))
                continue
            cfg.unsupported.append(
                UnsupportedEntry(
                    hostname,
                    line_no,
                    stripped,
                    f"Unsupported interface command ({current_iface.name})",
                )
            )
            continue

        if mode == "vlan" and current_vlan_id is not None and is_indented:
            if lower.startswith("name "):
                cfg.vlans[current_vlan_id] = stripped.split(None, 1)[1].strip()
            else:
                cfg.unsupported.append(
                    UnsupportedEntry(hostname, line_no, stripped, "Unsupported VLAN subcommand")
                )
            continue

        if mode == "ospf" and is_indented:
            m = re.match(r"^router-id\s+(\d+\.\d+\.\d+\.\d+)$", lower)
            if m:
                cfg.ospf_router_id = m.group(1)
                continue
            m = re.match(
                r"^network\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+area\s+(\S+)$",
                lower,
            )
            if m:
                cfg.ospf_networks.append(
                    ParsedOspfNetwork(network=m.group(1), wildcard=m.group(2), area=m.group(3))
                )
                continue
            if lower == "passive-interface default":
                cfg.ospf_passive_default = True
                continue
            if lower.startswith("passive-interface "):
                cfg.ospf_passive_ifaces.add(stripped.split(None, 1)[1].strip())
                continue
            if lower.startswith("no passive-interface "):
                cfg.ospf_no_passive_ifaces.add(stripped.split(None, 2)[2].strip())
                continue
            cfg.unsupported.append(
                UnsupportedEntry(hostname, line_no, stripped, "Unsupported OSPF command")
            )
            continue

        if mode == "acl" and current_acl_name is not None and is_indented:
            if lower.startswith("remark "):
                continue
            rule = _parse_acl_statement(current_acl_name, stripped, current_acl_extended)
            if rule is not None:
                cfg.acl_rules.append(rule)
            else:
                cfg.unsupported.append(
                    UnsupportedEntry(
                        hostname, line_no, stripped, f"Unsupported ACL rule ({current_acl_name})"
                    )
                )
            continue

        if mode == "line" and is_indented:
            continue

        if lower.startswith("hostname "):
            continue
        if lower.startswith(("line con", "line aux", "line vty")):
            mode = "line"
            continue
        if any(lower.startswith(p) for p in _BENIGN_GLOBAL_PREFIXES):
            continue

        m = re.match(r"^interface\s+(.+)$", stripped, re.IGNORECASE)
        if m:
            ifname = m.group(1).strip()
            current_iface = cfg.interfaces.setdefault(ifname, ParsedInterface(name=ifname))
            mode = "interface"
            continue

        m = re.match(r"^vlan\s+([0-9,-]+)$", lower)
        if m:
            vids = _expand_vlan_list(m.group(1))
            for vid in vids:
                cfg.vlans.setdefault(vid, f"vlan{vid}")
            if len(vids) == 1:
                current_vlan_id = vids[0]
                mode = "vlan"
            continue

        m = re.match(r"^router\s+ospf\s+(\d+)$", lower)
        if m:
            if cfg.ospf_pid is not None:
                cfg.unsupported.append(
                    UnsupportedEntry(
                        hostname, line_no, stripped, "Multiple OSPF processes not supported"
                    )
                )
                unsupported_block = "extra OSPF process"
                continue
            cfg.ospf_pid = m.group(1)
            mode = "ospf"
            continue

        m = re.match(
            r"^ip\s+route\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)(?:\s+\d+)?$",
            lower,
        )
        if m:
            prefix = str(ipaddress.IPv4Network(f"{m.group(1)}/{m.group(2)}", strict=False))
            cfg.static_routes.append(ParsedStaticRoute(prefix=prefix, next_hop=m.group(3)))
            continue

        m = re.match(r"^ip\s+access-list\s+(standard|extended)\s+(\S+)$", stripped, re.IGNORECASE)
        if m:
            current_acl_extended = m.group(1).lower() == "extended"
            current_acl_name = m.group(2)
            mode = "acl"
            continue

        m = re.match(r"^access-list\s+(\d+)\s+(.+)$", stripped, re.IGNORECASE)
        if m:
            acl_num = int(m.group(1))
            stmt = m.group(2).strip()
            if stmt.lower().startswith("remark "):
                continue
            extended = (100 <= acl_num <= 199) or (2000 <= acl_num <= 2699)
            rule = _parse_acl_statement(str(acl_num), stmt, extended)
            if rule is not None:
                cfg.acl_rules.append(rule)
            else:
                cfg.unsupported.append(
                    UnsupportedEntry(hostname, line_no, stripped, f"Unsupported ACL {acl_num}")
                )
            continue

        if lower.startswith(("router eigrp", "router bgp", "router rip", "ip dhcp pool")):
            unsupported_block = stripped
            cfg.unsupported.append(
                UnsupportedEntry(hostname, line_no, stripped, f"Unsupported feature: {stripped}")
            )
            continue

        cfg.unsupported.append(
            UnsupportedEntry(hostname, line_no, stripped, "Unsupported global command")
        )

    has_routed_phys = any(
        iface.address is not None and not iface.name.lower().startswith("vlan")
        for iface in cfg.interfaces.values()
    )
    has_switchports = any(iface.switchport_mode is not None for iface in cfg.interfaces.values())
    if has_switchports and not has_routed_phys:
        cfg.role = "switch"
    return cfg


def pkt_cli_installed() -> bool:
    if os.environ.get("NETLAB_PKT_BIN", "").strip():
        return True
    return shutil.which("pkt") is not None


def _find_pkt_command() -> list[str]:
    env_bin = os.environ.get("NETLAB_PKT_BIN", "").strip()
    if env_bin:
        return [env_bin]
    pkt_bin = shutil.which("pkt")
    if pkt_bin:
        return [pkt_bin]
    uv_bin = shutil.which("uv")
    if uv_bin:
        return [uv_bin, "run", "--with", PKT_FORMAT_PIP_SPEC, "pkt"]
    raise ImportInputError(
        "Packet Tracer reader 'pkt' not found on PATH and 'uv' is unavailable. "
        f"Install with: {PKT_INSTALL_COMMAND}"
    )


def unpack_pkt(pkt_path: Path, out_dir: Path, timeout_seconds: int = 60) -> Path:
    if not pkt_path.exists() or not pkt_path.is_file():
        raise ImportInputError(f"Input .pkt file not found: {pkt_path}")
    cmd = [*_find_pkt_command(), "unpack", str(pkt_path), "-o", str(out_dir)]
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, check=False, timeout=timeout_seconds
        )
    except subprocess.TimeoutExpired as exc:
        raise ImportInputError(f"Timed out unpacking {pkt_path} after {timeout_seconds}s") from exc
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()
        raise ImportInputError(f"Failed to unpack {pkt_path}: {detail}")
    return out_dir


def _extract_pkt_xml_hosts(xml_path: Path) -> dict[str, tuple[str | None, str | None]]:
    raw = _CTRL_BYTES_RE.sub(b"", xml_path.read_bytes())
    root = ET.fromstring(raw)
    hosts: dict[str, tuple[str | None, str | None]] = {}
    for dev in root.findall(".//DEVICE"):
        name = (dev.findtext("ENGINE/NAME") or "").strip()
        if not name:
            continue
        ip_str = (dev.findtext(".//PORT/IP") or "").strip()
        mask_str = (dev.findtext(".//PORT/SUBNET") or "").strip()
        gw_str = (
            dev.findtext(".//PORT/PORT_GATEWAY") or dev.findtext(".//ENGINE/GATEWAY") or ""
        ).strip()
        ip_cidr: str | None = None
        if ip_str and mask_str:
            try:
                ip_cidr = str(ipaddress.IPv4Interface(f"{ip_str}/{mask_str}"))
            except ValueError:
                ip_cidr = None
        hosts[name] = (ip_cidr, gw_str or None)
    return hosts


def _build_interface_map(
    cisco_ifaces: list[str],
    target_prefix: str,
    start_index: int,
) -> dict[str, str]:
    physical = sorted(
        {
            name.split(".", 1)[0]
            for name in cisco_ifaces
            if not name.lower().startswith(("loopback", "vlan"))
        },
        key=_iface_sort_key,
    )
    mapping: dict[str, str] = {}
    for idx, src in enumerate(physical, start=start_index):
        mapping[src] = f"{target_prefix}{idx}"
    return mapping


def _apply_ospf_intent(
    cfg: ParsedDeviceConfig, iface_name: str, parsed: ParsedInterface
) -> tuple[str, bool]:
    area = parsed.ospf_area or "0"
    if parsed.address and cfg.ospf_networks:
        ip_only = parsed.address.split("/", 1)[0]
        for net in cfg.ospf_networks:
            if _ip_in_wildcard(ip_only, net.network, net.wildcard):
                area = net.area
                break
    passive = cfg.ospf_passive_default
    if iface_name in cfg.ospf_passive_ifaces:
        passive = True
    if iface_name in cfg.ospf_no_passive_ifaces:
        passive = False
    return area, passive


def _build_firewall_yaml(
    routers: dict[str, ParsedDeviceConfig],
    node_names: dict[str, str],
) -> dict[str, Any]:
    rules: list[dict[str, Any]] = [
        {
            "id": "allow-mgmt-admin-ssh",
            "chain": "input",
            "src_zone": "any",
            "dst_zone": "self",
            "protocol": "tcp",
            "port": "22",
            "src_addrs": ["172.20.20.0/24", "172.17.0.1/32", "192.168.0.0/16"],
            "action": "accept",
            "description": "Allow management SSH from admin subnets",
        },
        {
            "id": "allow-mgmt-admin-ros-api",
            "chain": "input",
            "src_zone": "any",
            "dst_zone": "self",
            "protocol": "tcp",
            "port": "8728",
            "src_addrs": ["172.20.20.0/24", "172.17.0.1/32", "192.168.0.0/16"],
            "action": "accept",
            "description": "Allow RouterOS API from admin subnets",
        },
        {
            "id": "allow-core-ospf",
            "chain": "input",
            "src_zone": "any",
            "dst_zone": "self",
            "protocol": "ospf",
            "action": "accept",
            "description": "Allow OSPF control plane",
        },
    ]

    rule_idx = 1
    for raw_name, cfg in routers.items():
        node = node_names[raw_name]
        for acl_rule in cfg.acl_rules:
            entry: dict[str, Any] = {
                "id": f"acl-{node}-{acl_rule.acl_name}-{rule_idx}".lower(),
                "chain": "forward",
                "src_zone": "any",
                "dst_zone": "any",
                "protocol": acl_rule.protocol,
                "action": acl_rule.action,
                "description": f"Imported from {raw_name} ACL {acl_rule.acl_name}",
            }
            if acl_rule.src != "any":
                entry["src_addrs"] = [acl_rule.src]
            if acl_rule.dst != "any":
                entry["dst_addrs"] = [acl_rule.dst]
            if acl_rule.port is not None:
                entry["port"] = acl_rule.port
            rules.append(entry)
            rule_idx += 1

    return {
        "admin_hosts": ["172.20.20.0/24", "172.17.0.1/32", "192.168.0.0/16"],
        "management_ports": [
            {"protocol": "tcp", "port": "22"},
            {"protocol": "tcp", "port": "8728"},
        ],
        "default_policy": {
            "input": "drop",
            "forward": "accept",
            "established_related": True,
        },
        "zones": {},
        "rules": rules,
    }


def _acl_blocks_icmp(src_ip: str, dst_ip: str, acl_rules: list[ParsedAclRule]) -> bool:
    s_addr = ipaddress.IPv4Address(src_ip)
    d_addr = ipaddress.IPv4Address(dst_ip)
    for rule in acl_rules:
        if rule.protocol not in ("any", "icmp"):
            continue
        src_match = rule.src == "any" or s_addr in ipaddress.IPv4Network(rule.src, strict=False)
        dst_match = rule.dst == "any" or d_addr in ipaddress.IPv4Network(rule.dst, strict=False)
        if src_match and dst_match:
            return rule.action == "drop"
    return False


def _generate_lab_files(
    lab_name: str,
    labs_dir: Path,
    source_desc: str,
    router_platform: str,
    configs: dict[str, ParsedDeviceConfig],
    hosts_info: dict[str, PktHostInfo],
    links: list[PktLinkInfo],
    skipped_devices: list[UnsupportedEntry],
) -> ImportResult:
    if not _VALID_LAB_NAME_RE.match(lab_name):
        raise ImportInputError(f"Invalid lab name '{lab_name}'. Use letters, digits, '-' or '_'.")
    if router_platform not in ("frr", "routeros"):
        raise ImportInputError(f"Unsupported router platform '{router_platform}'")

    lab_dir = labs_dir / lab_name
    host_vars_dir = lab_dir / "host_vars"
    host_vars_dir.mkdir(parents=True, exist_ok=True)

    node_names: dict[str, str] = {}
    used_names: set[str] = set()
    for raw_name in list(configs.keys()) + list(hosts_info.keys()):
        base = _normalize_node_name(raw_name)
        cand = base
        suffix = 2
        while cand in used_names:
            cand = f"{base}-{suffix}"
            suffix += 1
        used_names.add(cand)
        node_names[raw_name] = cand

    iface_maps: dict[str, dict[str, str]] = {}
    synthesized_notes: list[str] = []
    router_nodes: list[str] = []
    switch_nodes: list[str] = []
    host_nodes: list[str] = []
    router_configs: dict[str, ParsedDeviceConfig] = {}

    topo_nodes: dict[str, Any] = {}
    router_idx = 1

    for raw_name, cfg in configs.items():
        node = node_names[raw_name]
        cabled_ports = [
            lnk.a_port if lnk.a_device == raw_name else lnk.b_port
            for lnk in links
            if lnk.a_device == raw_name or lnk.b_device == raw_name
        ]
        all_ifaces = list(cfg.interfaces.keys()) + cabled_ports

        if cfg.role == "switch":
            switch_nodes.append(node)
            imap = _build_interface_map(all_ifaces, "ether", 2)
            iface_maps[raw_name] = imap
            vlans_map = dict(cfg.vlans)
            sw_ifaces: list[dict[str, Any]] = []
            for src_if, dst_if in imap.items():
                parsed = cfg.interfaces.get(src_if)
                if parsed and parsed.switchport_mode == "trunk":
                    allowed = parsed.allowed_vlans or sorted(vlans_map.keys()) or [1]
                    for v in allowed:
                        vlans_map.setdefault(v, f"vlan{v}")
                    sw_ifaces.append({"name": dst_if, "mode": "trunk", "allowed_vlans": allowed})
                else:
                    vid = parsed.access_vlan if parsed and parsed.access_vlan else 1
                    vlans_map.setdefault(vid, f"vlan{vid}")
                    sw_ifaces.append({"name": dst_if, "mode": "access", "access_vlan": vid})

            sw_yaml = {
                "role": "switch",
                "platform": "routeros",
                "vlans": [
                    {"id": vid, "name": vname, "isolated": False}
                    for vid, vname in sorted(vlans_map.items())
                ],
                "interfaces": sw_ifaces,
            }
            (host_vars_dir / f"{node}.yml").write_text(
                yaml.safe_dump(sw_yaml, sort_keys=False), encoding="utf-8"
            )
            topo_nodes[node] = {"kind": "mikrotik_ros", "image": _ROUTEROS_IMAGE}
            continue

        router_nodes.append(node)
        router_configs[raw_name] = cfg
        prefix = "eth" if router_platform == "frr" else "ether"
        start_idx = 1 if router_platform == "frr" else 2
        imap = _build_interface_map(all_ifaces, prefix, start_idx)
        iface_maps[raw_name] = imap

        loopback_cidr: str | None = None
        for src_if in sorted(cfg.interfaces.keys(), key=_iface_sort_key):
            if src_if.lower().startswith("loopback") and cfg.interfaces[src_if].address:
                loopback_cidr = cfg.interfaces[src_if].address
                break

        router_id = cfg.ospf_router_id
        if not router_id and loopback_cidr:
            router_id = loopback_cidr.split("/", 1)[0]
        if not router_id:
            for src_if in sorted(cfg.interfaces.keys(), key=_iface_sort_key):
                if cfg.interfaces[src_if].address:
                    router_id = cfg.interfaces[src_if].address.split("/", 1)[0]
                    break
        if not router_id:
            router_id = f"10.255.0.{router_idx}"
            synthesized_notes.append(f"{raw_name} ({node}): synthesized router_id {router_id}")
        elif not cfg.ospf_router_id:
            synthesized_notes.append(f"{raw_name} ({node}): derived router_id {router_id}")

        if not loopback_cidr:
            loopback_cidr = f"{router_id}/32"
            synthesized_notes.append(f"{raw_name} ({node}): synthesized loopback {loopback_cidr}")

        subifs_by_parent: dict[str, list[dict[str, Any]]] = {}
        for src_if, parsed in cfg.interfaces.items():
            if "." not in src_if or src_if.lower().startswith("loopback"):
                continue
            parent = src_if.split(".", 1)[0]
            vid = parsed.encapsulation_vlan or int(src_if.split(".", 1)[1])
            if not parsed.address:
                continue
            area, passive = _apply_ospf_intent(cfg, src_if, parsed)
            subifs_by_parent.setdefault(parent, []).append(
                {
                    "vlan_id": vid,
                    "name": f"vlan{vid}",
                    "address": parsed.address,
                    "subnet": str(ipaddress.IPv4Interface(parsed.address).network),
                    "passive": passive,
                    "isolated": False,
                    "ospf_area": area,
                }
            )

        r_ifaces: list[dict[str, Any]] = []
        for src_if, dst_if in imap.items():
            parsed = cfg.interfaces.get(src_if)
            subs = sorted(subifs_by_parent.get(src_if, []), key=lambda s: s["vlan_id"])
            item: dict[str, Any] = {"name": dst_if}
            if parsed and parsed.address:
                area, passive = _apply_ospf_intent(cfg, src_if, parsed)
                item["address"] = parsed.address
                item["ospf_area"] = area
                item["passive"] = passive
                if parsed.ospf_network:
                    item["ospf_network"] = parsed.ospf_network
                if parsed.ospf_cost is not None:
                    item["ospf_cost"] = parsed.ospf_cost
            if subs:
                item["trunk_vlans"] = [s["vlan_id"] for s in subs]
                item["subinterfaces"] = subs
            r_ifaces.append(item)

        r_yaml: dict[str, Any] = {
            "platform": router_platform,
            "router_id": router_id,
            "loopback": loopback_cidr,
            "interfaces": r_ifaces,
        }
        if cfg.static_routes:
            r_yaml["static_routes"] = [
                {"prefix": sr.prefix, "next_hop": sr.next_hop} for sr in cfg.static_routes
            ]
        (host_vars_dir / f"{node}.yml").write_text(
            yaml.safe_dump(r_yaml, sort_keys=False), encoding="utf-8"
        )
        if router_platform == "frr":
            topo_nodes[node] = {
                "kind": "linux",
                "image": _FRR_IMAGE,
                "binds": ["daemons:/etc/frr/daemons:ro"],
            }
        else:
            topo_nodes[node] = {"kind": "mikrotik_ros", "image": _ROUTEROS_IMAGE}
        router_idx += 1

    for raw_name, hinfo in hosts_info.items():
        node = node_names[raw_name]
        host_nodes.append(node)
        iface_maps[raw_name] = {"FastEthernet0": "eth1"}
        exec_cmds: list[str] = []
        if hinfo.ip_cidr:
            exec_cmds.append(f"ip addr add {hinfo.ip_cidr} dev eth1")
        if hinfo.gateway:
            exec_cmds.append(f"ip route replace default via {hinfo.gateway}")
        node_spec: dict[str, Any] = {"kind": "linux", "image": _HOST_IMAGE}
        if exec_cmds:
            node_spec["exec"] = exec_cmds
        topo_nodes[node] = node_spec

    clab_links: list[dict[str, list[str]]] = []
    cabled_endpoints: set[tuple[str, str]] = set()
    for lnk in links:
        a_node = node_names.get(lnk.a_device)
        b_node = node_names.get(lnk.b_device)
        if not a_node or not b_node:
            continue
        a_if = iface_maps.get(lnk.a_device, {}).get(lnk.a_port, "eth1")
        b_if = iface_maps.get(lnk.b_device, {}).get(lnk.b_port, "eth1")
        clab_links.append({"endpoints": [f"{a_node}:{a_if}", f"{b_node}:{b_if}"]})
        cabled_endpoints.add((a_node, a_if))
        cabled_endpoints.add((b_node, b_if))

    if router_platform == "frr":
        for raw_name in router_configs:
            node = node_names[raw_name]
            exec_cmds = topo_nodes[node].setdefault("exec", [])
            for dst_if in iface_maps.get(raw_name, {}).values():
                if (node, dst_if) not in cabled_endpoints:
                    exec_cmds.append(
                        f"sh -c 'ip link show {dst_if} >/dev/null 2>&1 || "
                        f"ip link add {dst_if} type dummy'"
                    )
                    exec_cmds.append(f"ip link set {dst_if} up")
            if not exec_cmds:
                topo_nodes[node].pop("exec", None)

    if router_platform == "frr" and router_nodes:
        (lab_dir / "daemons").write_text(_DAEMONS_TEXT, encoding="utf-8")

    topology_doc = {
        "name": lab_name,
        "topology": {
            "nodes": topo_nodes,
            "links": clab_links,
        },
    }
    (lab_dir / "topology.clab.yml").write_text(
        yaml.safe_dump(topology_doc, sort_keys=False), encoding="utf-8"
    )

    children: dict[str, Any] = {}
    if router_nodes:
        children["routers"] = {"hosts": {n: None for n in router_nodes}}
    if switch_nodes:
        children["switches"] = {"hosts": {n: None for n in switch_nodes}}
    hosts_doc = {
        "all": {
            "children": children,
            "vars": {
                "ansible_connection": "local",
                "container_prefix": f"clab-{lab_name}",
            },
        }
    }
    (lab_dir / "hosts.yml").write_text(yaml.safe_dump(hosts_doc, sort_keys=False), encoding="utf-8")

    fw_doc = _build_firewall_yaml(router_configs, node_names)
    (lab_dir / "firewall.yml").write_text(yaml.safe_dump(fw_doc, sort_keys=False), encoding="utf-8")

    all_acls = [rule for cfg in router_configs.values() for rule in cfg.acl_rules]
    exp_hosts = {
        node_names[raw_name]: hinfo.ip_cidr
        for raw_name, hinfo in hosts_info.items()
        if hinfo.ip_cidr
    }
    positions: dict[str, dict[str, float]] = {}
    for raw_name, hinfo in hosts_info.items():
        if hinfo.position:
            positions[node_names[raw_name]] = {
                "x": round(hinfo.position[0], 1),
                "y": round(hinfo.position[1], 1),
            }

    reachability: list[dict[str, Any]] = []
    host_items = [
        (node_names[rn], hi) for rn, hi in hosts_info.items() if hi.ip_cidr and hi.gateway
    ]
    for src_name, src_hi in host_items:
        src_ip = src_hi.ip_cidr.split("/", 1)[0]
        for dst_name, dst_hi in host_items:
            if src_name == dst_name:
                continue
            dst_ip = dst_hi.ip_cidr.split("/", 1)[0]
            expect = "deny" if _acl_blocks_icmp(src_ip, dst_ip, all_acls) else "allow"
            reachability.append(
                {"src": src_name, "dst": dst_name, "expect": expect, "protocol": "icmp"}
            )

    vlan_exps: list[dict[str, Any]] = []
    for lnk in links:
        for host_raw, sw_raw, sw_port in (
            (lnk.a_device, lnk.b_device, lnk.b_port),
            (lnk.b_device, lnk.a_device, lnk.a_port),
        ):
            if host_raw in hosts_info and sw_raw in configs and configs[sw_raw].role == "switch":
                sw_cfg = configs[sw_raw]
                p_iface = sw_cfg.interfaces.get(sw_port)
                vid = p_iface.access_vlan if p_iface and p_iface.access_vlan else 1
                entry: dict[str, Any] = {
                    "host": node_names[host_raw],
                    "switch": node_names[sw_raw],
                    "port": iface_maps[sw_raw].get(sw_port, sw_port),
                    "vlan_id": vid,
                }
                if hosts_info[host_raw].gateway:
                    entry["gateway"] = hosts_info[host_raw].gateway
                vlan_exps.append(entry)

    exp_doc: dict[str, Any] = {
        "hosts": exp_hosts,
        "positions": positions,
        "reachability": reachability,
        "paths": [],
        "failover": [],
        "vlans": vlan_exps,
    }
    (lab_dir / "expectations.yml").write_text(
        yaml.safe_dump(exp_doc, sort_keys=False), encoding="utf-8"
    )

    all_unsupported = list(skipped_devices)
    for cfg in configs.values():
        all_unsupported.extend(cfg.unsupported)

    report_lines = [
        f"# Import Report: {lab_name}",
        "",
        f"- Source: `{source_desc}`",
        f"- Router platform: `{router_platform}`",
        f"- Routers: {', '.join(router_nodes) if router_nodes else 'none'}",
        f"- Switches: {', '.join(switch_nodes) if switch_nodes else 'none'}",
        f"- Hosts: {', '.join(host_nodes) if host_nodes else 'none'}",
        "",
        "## Interface Mapping",
        "",
        "| Device | Source Interface | Target Interface |",
        "| --- | --- | --- |",
    ]
    for raw_name, imap in iface_maps.items():
        node = node_names[raw_name]
        for src_if, dst_if in imap.items():
            report_lines.append(f"| `{node}` (`{raw_name}`) | `{src_if}` | `{dst_if}` |")

    if synthesized_notes:
        report_lines.extend(["", "## Synthesized Defaults", ""])
        for note in synthesized_notes:
            report_lines.append(f"- {note}")

    report_lines.extend(["", "## Unsupported Features and Lines", ""])
    if not all_unsupported:
        report_lines.append("None.")
    else:
        report_lines.extend(
            [
                "| Device | Line | Content | Reason |",
                "| --- | --- | --- | --- |",
            ]
        )
        for item in all_unsupported:
            ln = str(item.line_no) if item.line_no is not None else "-"
            safe_line = item.line.replace("|", "\\|")
            report_lines.append(f"| `{item.device}` | {ln} | `{safe_line}` | {item.reason} |")

    report_path = lab_dir / "IMPORT_REPORT.md"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

    return ImportResult(
        lab_name=lab_name,
        lab_dir=lab_dir,
        report_path=report_path,
        devices_mapped=len(router_nodes) + len(switch_nodes) + len(host_nodes),
        routers=router_nodes,
        switches=switch_nodes,
        hosts=host_nodes,
        unsupported_count=len(all_unsupported),
    )


def import_pkt(
    pkt_file: Path,
    lab_name: str,
    labs_dir: Path = LABS_DIR,
    router_platform: str = "frr",
) -> ImportResult:
    with tempfile.TemporaryDirectory(prefix="netlab-pkt-") as tmp:
        tmp_dir = Path(tmp)
        unpack_pkt(pkt_file, tmp_dir)

        topo_json_path = tmp_dir / "topology.json"
        if not topo_json_path.exists():
            raise ImportInputError(f"Unpacked .pkt missing topology.json: {pkt_file}")
        topo_data = json.loads(topo_json_path.read_text(encoding="utf-8"))

        xml_files = list(tmp_dir.glob("*.xml"))
        xml_hosts = _extract_pkt_xml_hosts(xml_files[0]) if xml_files else {}

        configs_dir = tmp_dir / "configs"
        cfg_by_name: dict[str, ParsedDeviceConfig] = {}
        if configs_dir.exists():
            for cfg_file in sorted(configs_dir.glob("*.cfg")):
                parsed = parse_cisco_config(
                    cfg_file.read_text(encoding="utf-8", errors="replace"),
                    cfg_file.name,
                )
                cfg_by_name[parsed.hostname] = parsed
                cfg_by_name.setdefault(cfg_file.stem, parsed)

        configs: dict[str, ParsedDeviceConfig] = {}
        hosts_info: dict[str, PktHostInfo] = {}
        skipped: list[UnsupportedEntry] = []

        for dev in topo_data.get("devices", []):
            name = str(dev.get("name", ""))
            role = str(dev.get("device_role", "")).lower()
            pos_raw = dev.get("position") or {}
            pos = (
                (float(pos_raw["x"]), float(pos_raw["y"]))
                if "x" in pos_raw and "y" in pos_raw
                else None
            )
            if role in ("router", "switch", "multilayerswitch"):
                parsed = cfg_by_name.get(name) or ParsedDeviceConfig(
                    hostname=name,
                    source_name=f"{name}.cfg",
                    role="switch" if role == "switch" else "router",
                )
                if role == "switch":
                    parsed.role = "switch"
                configs[name] = parsed
            elif role in ("pc", "server", "laptop"):
                ip_cidr, gw = xml_hosts.get(name, (None, None))
                hosts_info[name] = PktHostInfo(
                    name=name,
                    role=role,
                    ip_cidr=ip_cidr,
                    gateway=gw,
                    position=pos,
                )
            else:
                skipped.append(
                    UnsupportedEntry(name, None, f"role={role}", "Non-network device skipped")
                )

        links: list[PktLinkInfo] = []
        raw_links = topo_data.get("cables") or topo_data.get("links") or []
        for lnk in raw_links:
            a = lnk.get("a") or {}
            b = lnk.get("b") or {}
            if a.get("device") and b.get("device"):
                links.append(
                    PktLinkInfo(
                        a_device=str(a["device"]),
                        a_port=str(a.get("port", "")),
                        b_device=str(b["device"]),
                        b_port=str(b.get("port", "")),
                    )
                )

        return _generate_lab_files(
            lab_name=lab_name,
            labs_dir=labs_dir,
            source_desc=str(pkt_file),
            router_platform=router_platform,
            configs=configs,
            hosts_info=hosts_info,
            links=links,
            skipped_devices=skipped,
        )


def _infer_links_from_configs(configs: dict[str, ParsedDeviceConfig]) -> list[PktLinkInfo]:
    by_subnet: dict[str, list[tuple[str, str]]] = {}
    for dev_name, cfg in configs.items():
        for ifname, iface in cfg.interfaces.items():
            if not iface.address or ifname.lower().startswith(("loopback", "vlan")):
                continue
            net = str(ipaddress.IPv4Interface(iface.address).network)
            by_subnet.setdefault(net, []).append((dev_name, ifname.split(".", 1)[0]))

    links: list[PktLinkInfo] = []
    seen_pairs: set[tuple[str, str, str, str]] = set()
    for endpoints in by_subnet.values():
        if len(endpoints) == 2:
            (a_dev, a_port), (b_dev, b_port) = sorted(endpoints)
            key = (a_dev, a_port, b_dev, b_port)
            if key not in seen_pairs:
                seen_pairs.add(key)
                links.append(PktLinkInfo(a_dev, a_port, b_dev, b_port))
    return links


def import_config_dir(
    config_dir: Path,
    lab_name: str,
    labs_dir: Path = LABS_DIR,
    router_platform: str = "frr",
) -> ImportResult:
    if not config_dir.exists() or not config_dir.is_dir():
        raise ImportInputError(f"Config directory not found: {config_dir}")
    files = sorted(
        p
        for p in config_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".cfg", ".txt", ".conf")
    )
    if not files:
        raise ImportInputError(f"No .cfg/.txt/.conf files found in: {config_dir}")

    configs: dict[str, ParsedDeviceConfig] = {}
    for fpath in files:
        parsed = parse_cisco_config(fpath.read_text(encoding="utf-8", errors="replace"), fpath.name)
        configs[parsed.hostname] = parsed

    links = _infer_links_from_configs(configs)
    return _generate_lab_files(
        lab_name=lab_name,
        labs_dir=labs_dir,
        source_desc=str(config_dir),
        router_platform=router_platform,
        configs=configs,
        hosts_info={},
        links=links,
        skipped_devices=[],
    )
