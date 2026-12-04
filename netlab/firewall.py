import argparse
import sys
from dataclasses import dataclass
from ipaddress import ip_network
from pathlib import Path
from typing import Any

import yaml

from netlab.inventory import DEFAULT_INVENTORY_DIR, default_host_vars_dir, load_routers
from netlab.lab import resolve_lab_paths
from netlab.models import RouterSpec

DEFAULT_FIREWALL_FILE = DEFAULT_INVENTORY_DIR.parent / "firewall.yml"
VALID_CHAINS = {"input", "forward"}
VALID_ACTIONS = {"accept", "drop", "reject"}
VALID_PROTOCOLS = {"tcp", "udp", "icmp", "ospf", "any"}


def default_firewall_file() -> Path:
    return resolve_lab_paths().firewall_file


class LockoutError(ValueError):
    pass


@dataclass(frozen=True)
class FirewallZone:
    name: str
    subnets: tuple[str, ...]
    interfaces: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class ManagementPort:
    protocol: str
    port: str


@dataclass(frozen=True)
class FirewallDefaultPolicy:
    input: str = "drop"
    forward: str = "drop"
    established_related: bool = True


@dataclass(frozen=True)
class FirewallRule:
    id: str
    chain: str
    src_zone: str
    dst_zone: str
    protocol: str
    action: str
    port: str | None = None
    src_addrs: tuple[str, ...] = ()
    dst_addrs: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class FirewallPolicy:
    zones: dict[str, FirewallZone]
    admin_hosts: tuple[str, ...]
    management_ports: tuple[ManagementPort, ...]
    default_policy: FirewallDefaultPolicy
    rules: tuple[FirewallRule, ...]


def load_firewall_policy(path: Path | None = None) -> FirewallPolicy:
    target_path = path or default_firewall_file()
    data = yaml.safe_load(target_path.read_text(encoding="utf-8")) or {}
    zones: dict[str, FirewallZone] = {}
    for name, raw in (data.get("zones") or {}).items():
        ifaces_raw = raw.get("interfaces") or {}
        ifaces = {str(k): tuple(str(i) for i in v) for k, v in ifaces_raw.items()}
        subnets = tuple(str(s) for s in (raw.get("subnets") or []))
        zones[str(name)] = FirewallZone(name=str(name), subnets=subnets, interfaces=ifaces)

    admin_hosts = tuple(str(h) for h in (data.get("admin_hosts") or []))
    mgmt_ports = tuple(
        ManagementPort(protocol=str(p["protocol"]), port=str(p["port"]))
        for p in (data.get("management_ports") or [])
    )
    raw_def = data.get("default_policy") or {}
    default_policy = FirewallDefaultPolicy(
        input=str(raw_def.get("input", "drop")),
        forward=str(raw_def.get("forward", "drop")),
        established_related=bool(raw_def.get("established_related", True)),
    )
    if default_policy.input not in VALID_ACTIONS or default_policy.forward not in VALID_ACTIONS:
        raise ValueError("Default policy actions must be accept, drop, or reject")

    rules: list[FirewallRule] = []
    for raw_rule in data.get("rules") or []:
        chain = str(raw_rule["chain"])
        action = str(raw_rule["action"])
        protocol = str(raw_rule.get("protocol", "any"))
        if chain not in VALID_CHAINS:
            raise ValueError(f"Unsupported chain '{chain}' in rule '{raw_rule.get('id')}'")
        if action not in VALID_ACTIONS:
            raise ValueError(f"Unsupported action '{action}' in rule '{raw_rule.get('id')}'")
        if protocol not in VALID_PROTOCOLS:
            raise ValueError(f"Unsupported protocol '{protocol}' in rule '{raw_rule.get('id')}'")
        port_val = raw_rule.get("port")
        rules.append(
            FirewallRule(
                id=str(raw_rule["id"]),
                chain=chain,
                src_zone=str(raw_rule.get("src_zone", "any")),
                dst_zone=str(raw_rule.get("dst_zone", "any")),
                protocol=protocol,
                action=action,
                port=str(port_val) if port_val is not None else None,
                src_addrs=tuple(str(a) for a in (raw_rule.get("src_addrs") or [])),
                dst_addrs=tuple(str(a) for a in (raw_rule.get("dst_addrs") or [])),
                description=str(raw_rule.get("description", "")),
            )
        )

    return FirewallPolicy(
        zones=zones,
        admin_hosts=admin_hosts,
        management_ports=mgmt_ports,
        default_policy=default_policy,
        rules=tuple(rules),
    )


def _port_range(spec: str | None) -> tuple[int, int] | None:
    if spec is None:
        return None
    if "-" in spec:
        lo, hi = spec.split("-", 1)
        return int(lo), int(hi)
    val = int(spec)
    return val, val


def _port_matches(rule_port: str | None, target_port: int) -> bool:
    rng = _port_range(rule_port)
    if rng is None:
        return True
    return rng[0] <= target_port <= rng[1]


def _addr_covers(rule_addrs: tuple[str, ...], admin_cidr: str) -> bool:
    if not rule_addrs:
        return True
    admin_net = ip_network(admin_cidr, strict=False)
    return any(admin_net.subnet_of(ip_network(candidate, strict=False)) for candidate in rule_addrs)


def validate_no_lockout(policy: FirewallPolicy) -> None:
    if not policy.admin_hosts:
        raise LockoutError("Firewall policy defines no admin_hosts for management access")

    mgmt_ports = policy.management_ports or (
        ManagementPort(protocol="tcp", port="22"),
        ManagementPort(protocol="tcp", port="8728"),
    )
    for admin_host in policy.admin_hosts:
        for mgmt_port in mgmt_ports:
            target_port = int(mgmt_port.port)
            matched_action: str | None = None
            matched_rule_id: str | None = None
            for rule in policy.rules:
                if rule.chain != "input":
                    continue
                if rule.src_zone not in {"mgmt", "any"}:
                    continue
                if rule.dst_zone not in {"self", "any"}:
                    continue
                if rule.protocol not in {mgmt_port.protocol, "any"}:
                    continue
                if not _port_matches(rule.port, target_port):
                    continue
                if not _addr_covers(rule.src_addrs, admin_host):
                    continue
                matched_action = rule.action
                matched_rule_id = rule.id
                break

            effective = matched_action or policy.default_policy.input
            if effective != "accept":
                reason = (
                    f"rule '{matched_rule_id}' ({effective})"
                    if matched_rule_id
                    else f"default input policy ({effective})"
                )
                raise LockoutError(
                    f"Management lockout blocked: {admin_host} -> "
                    f"{mgmt_port.protocol}/{mgmt_port.port} denied by {reason}"
                )


def _zone_applies_to_router(
    zone_name: str,
    zones: dict[str, FirewallZone],
    router_name: str,
) -> tuple[bool, tuple[str, ...], tuple[str, ...]]:
    if zone_name in {"any", "self"}:
        return True, (), ()
    zone = zones.get(zone_name)
    if zone is None:
        return False, (), ()
    ifaces = zone.interfaces.get(router_name, ())
    if zone.interfaces and not ifaces and not zone.subnets:
        return False, (), ()
    return True, ifaces, zone.subnets


def _nft_set(values: tuple[str, ...], quoted: bool = False) -> str:
    formatted = [f'"{v}"' if quoted else v for v in values]
    if len(formatted) == 1:
        return formatted[0]
    return "{ " + ", ".join(formatted) + " }"


def _nft_action(action: str, protocol: str) -> str:
    if action == "reject":
        if protocol == "tcp":
            return "reject with tcp reset"
        return "reject with icmpx type admin-prohibited"
    return action


def _render_nft_rule(rule: FirewallRule, policy: FirewallPolicy, router_name: str) -> list[str]:
    ok_src, src_ifaces, src_subnets = _zone_applies_to_router(
        rule.src_zone, policy.zones, router_name
    )
    ok_dst, dst_ifaces, dst_subnets = _zone_applies_to_router(
        rule.dst_zone, policy.zones, router_name
    )
    if not ok_src or not ok_dst:
        return []

    parts: list[str] = []
    if src_ifaces:
        parts.append(f"iifname {_nft_set(src_ifaces, quoted=True)}")
    if dst_ifaces:
        parts.append(f"oifname {_nft_set(dst_ifaces, quoted=True)}")

    effective_src = rule.src_addrs or src_subnets
    effective_dst = rule.dst_addrs or dst_subnets
    if effective_src:
        parts.append(f"ip saddr {_nft_set(effective_src)}")
    if effective_dst:
        parts.append(f"ip daddr {_nft_set(effective_dst)}")

    if rule.protocol in {"tcp", "udp"}:
        if rule.port:
            parts.append(f"{rule.protocol} dport {rule.port}")
        else:
            parts.append(f"meta l4proto {rule.protocol}")
    elif rule.protocol == "icmp":
        parts.append("ip protocol icmp")
    elif rule.protocol == "ospf":
        parts.append("ip protocol ospf")

    parts.append(_nft_action(rule.action, rule.protocol))
    parts.append(f'comment "{rule.id}"')
    return [" ".join(parts)]


def render_nftables(policy: FirewallPolicy, router: RouterSpec) -> str:
    lines = [
        "table inet netlab",
        "delete table inet netlab",
        "table inet netlab {",
    ]
    for chain in ("input", "forward"):
        default_act = getattr(policy.default_policy, chain)
        lines.append(f"  chain {chain} {{")
        lines.append(f"    type filter hook {chain} priority 0; policy {default_act};")
        if chain == "input":
            lines.append('    iifname "lo" accept')
        if policy.default_policy.established_related:
            lines.append("    ct state established,related accept")
        for rule in policy.rules:
            if rule.chain != chain:
                continue
            for rendered in _render_nft_rule(rule, policy, router.name):
                lines.append(f"    {rendered}")
        lines.append("  }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _ros_addr_list(addrs: tuple[str, ...]) -> tuple[str, ...]:
    if not addrs:
        return ("",)
    return addrs


def render_routeros_firewall(policy: FirewallPolicy, router: RouterSpec) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if policy.default_policy.established_related:
        for chain in ("input", "forward"):
            records.append(
                {
                    "chain": chain,
                    "action": "accept",
                    "connection-state": "established,related",
                }
            )
    records.append({"chain": "input", "action": "accept", "in-interface": "loopback0"})

    for rule in policy.rules:
        ok_src, src_ifaces, src_subnets = _zone_applies_to_router(
            rule.src_zone, policy.zones, router.name
        )
        ok_dst, dst_ifaces, dst_subnets = _zone_applies_to_router(
            rule.dst_zone, policy.zones, router.name
        )
        if not ok_src or not ok_dst:
            continue

        effective_src = rule.src_addrs or src_subnets
        effective_dst = rule.dst_addrs or dst_subnets
        in_ifs = src_ifaces or ("",)
        out_ifs = dst_ifaces or ("",)

        for in_if in in_ifs:
            for out_if in out_ifs:
                for src_addr in _ros_addr_list(effective_src):
                    for dst_addr in _ros_addr_list(effective_dst):
                        rec: dict[str, Any] = {
                            "chain": rule.chain,
                            "action": rule.action,
                        }
                        if in_if:
                            rec["in-interface"] = in_if
                        if out_if:
                            rec["out-interface"] = out_if
                        if src_addr:
                            rec["src-address"] = src_addr.removesuffix("/32")
                        if dst_addr:
                            rec["dst-address"] = dst_addr.removesuffix("/32")
                        if rule.protocol != "any":
                            rec["protocol"] = rule.protocol
                        if rule.port and rule.protocol in {"tcp", "udp"}:
                            rec["dst-port"] = rule.port
                        records.append(rec)

    for chain in ("input", "forward"):
        default_act = getattr(policy.default_policy, chain)
        if default_act != "accept":
            records.append({"chain": chain, "action": default_act})

    return records


def _ios_acl_addr(cidr: str | None) -> str:
    if not cidr:
        return "any"
    net = ip_network(cidr, strict=False)
    if net.prefixlen == 32:
        return f"host {net.network_address}"
    if net.prefixlen == 0:
        return "any"
    return f"{net.network_address} {net.hostmask}"


def _ios_acl_port(port: str | None) -> str:
    if not port:
        return ""
    if "-" in port:
        lo, hi = port.split("-", 1)
        return f"range {lo} {hi}"
    return f"eq {port}"


def _ios_acl_entries_for_rule(
    rule: FirewallRule,
    policy: FirewallPolicy,
    router_name: str,
) -> tuple[tuple[str, ...], list[str]]:
    ok_src, src_ifaces, src_subnets = _zone_applies_to_router(
        rule.src_zone, policy.zones, router_name
    )
    ok_dst, _dst_ifaces, dst_subnets = _zone_applies_to_router(
        rule.dst_zone, policy.zones, router_name
    )
    if not ok_src or not ok_dst:
        return (), []

    ios_action = "permit" if rule.action == "accept" else "deny"
    ios_proto = "ip" if rule.protocol == "any" else rule.protocol
    port_clause = _ios_acl_port(rule.port) if rule.protocol in {"tcp", "udp"} else ""
    effective_src = rule.src_addrs or src_subnets or ("",)
    effective_dst = rule.dst_addrs or dst_subnets or ("",)

    lines: list[str] = []
    for src_addr in effective_src:
        for dst_addr in effective_dst:
            parts = [ios_action, ios_proto, _ios_acl_addr(src_addr), _ios_acl_addr(dst_addr)]
            if port_clause:
                parts.append(port_clause)
            lines.append(" ".join(parts))
    return src_ifaces, lines


def render_cisco_acls(policy: FirewallPolicy, router: RouterSpec) -> str:
    acl_lines: dict[str, list[str]] = {}
    iface_acl: dict[str, str] = {}

    mgmt_ifaces: list[str] = []
    mgmt_zone = policy.zones.get("mgmt")
    if mgmt_zone is not None:
        mgmt_ifaces = list(mgmt_zone.interfaces.get(router.name, ()))

    input_entries: list[str] = []
    if policy.default_policy.established_related:
        input_entries.append("permit tcp any any established")
    for rule in policy.rules:
        if rule.chain != "input":
            continue
        src_ifaces, entries = _ios_acl_entries_for_rule(rule, policy, router.name)
        if not entries:
            continue
        if rule.id:
            input_entries.append(f"remark {rule.id}")
        input_entries.extend(entries)
        for ifname in src_ifaces:
            iface_acl.setdefault(ifname, "NETLAB_MGMT_IN")

    if input_entries:
        default_in = "permit" if policy.default_policy.input == "accept" else "deny"
        input_entries.append(f"{default_in} ip any any")
        acl_lines["NETLAB_MGMT_IN"] = input_entries
        for ifname in mgmt_ifaces:
            iface_acl.setdefault(ifname, "NETLAB_MGMT_IN")

    fwd_by_iface: dict[str, list[str]] = {}
    global_fwd: list[str] = []
    for rule in policy.rules:
        if rule.chain != "forward":
            continue
        src_ifaces, entries = _ios_acl_entries_for_rule(rule, policy, router.name)
        if not entries:
            continue
        if src_ifaces:
            for ifname in src_ifaces:
                bucket = fwd_by_iface.setdefault(ifname, [])
                if rule.id:
                    bucket.append(f"remark {rule.id}")
                bucket.extend(entries)
        else:
            if rule.id:
                global_fwd.append(f"remark {rule.id}")
            global_fwd.extend(entries)

    default_fwd = "permit" if policy.default_policy.forward == "accept" else "deny"
    for ifname, entries in sorted(fwd_by_iface.items()):
        acl_name = f"NETLAB_FWD_{ifname.replace('/', '_').replace('.', '_')}"
        full_entries: list[str] = []
        if policy.default_policy.established_related:
            full_entries.append("permit tcp any any established")
        full_entries.extend(entries)
        full_entries.extend(global_fwd)
        full_entries.append(f"{default_fwd} ip any any")
        acl_lines[acl_name] = full_entries
        iface_acl[ifname] = acl_name

    out: list[str] = []
    for acl_name, entries in acl_lines.items():
        out.append(f"ip access-list extended {acl_name}")
        for entry in entries:
            out.append(f" {entry}")
        out.append("!")

    for ifname, acl_name in sorted(iface_acl.items()):
        out.append(f"interface {ifname}")
        out.append(f" ip access-group {acl_name} in")
        out.append("!")

    return "\n".join(out) + ("\n" if out else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="netlab.firewall")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--firewall", default="")

    p_nft = sub.add_parser("render-nft")
    p_nft.add_argument("--router", required=True)
    p_nft.add_argument("--firewall", default="")
    p_nft.add_argument("--host-vars", default="")
    p_nft.add_argument("--out", default="")

    p_ios = sub.add_parser("render-cisco-acl")
    p_ios.add_argument("--router", required=True)
    p_ios.add_argument("--firewall", default="")
    p_ios.add_argument("--host-vars", default="")
    p_ios.add_argument("--out", default="")

    args = parser.parse_args(argv)
    fw_path = Path(args.firewall) if args.firewall else default_firewall_file()
    policy = load_firewall_policy(fw_path)

    if args.command == "validate":
        try:
            validate_no_lockout(policy)
        except LockoutError as exc:
            print(f"LOCKOUT PROTECTION: {exc}", file=sys.stderr)
            return 1
        print(f"Firewall policy valid ({len(policy.rules)} rules)")
        return 0

    if args.command in {"render-nft", "render-cisco-acl"}:
        hv_dir = Path(args.host_vars) if args.host_vars else default_host_vars_dir()
        routers = load_routers(hv_dir)
        router = routers.get(args.router)
        if router is None:
            print(f"Unknown router '{args.router}'", file=sys.stderr)
            return 1
        rendered = (
            render_nftables(policy, router)
            if args.command == "render-nft"
            else render_cisco_acls(policy, router)
        )
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
