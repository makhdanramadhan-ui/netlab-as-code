import argparse
import difflib
import json
import os
import shlex
import ssl
import sys
from pathlib import Path
from typing import Any

from librouteros import connect
from librouteros.api import Api

from netlab.firewall import (
    LockoutError,
    default_firewall_file,
    load_firewall_policy,
    render_routeros_firewall,
    validate_no_lockout,
)
from netlab.inventory import (
    default_host_vars_dir,
    load_inventory_hosts,
    load_routers,
    load_switches,
)
from netlab.models import RouterSpec, SwitchSpec

MANAGED_COMMENT = "netlab-managed"
SECTIONS_ORDER = (
    "/interface bridge",
    "/interface bridge port",
    "/interface bridge vlan",
    "/ip address",
    "/routing ospf instance",
    "/routing ospf area",
    "/routing ospf interface-template",
    "/routing bfd configuration",
    "/ip firewall filter",
)


def _connect_api(host: str, username: str, password: str, port: int, use_ssl: bool) -> Api:
    ssl_wrapper = None
    if use_ssl:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ssl_wrapper = ctx.wrap_socket
    effective_port = 8729 if (use_ssl and port == 8728) else port
    return connect(
        host=host,
        username=username,
        password=password,
        port=effective_port,
        timeout=15.0,
        ssl_wrapper=ssl_wrapper,
    )


def desired_records(spec: RouterSpec | SwitchSpec) -> dict[str, list[dict[str, Any]]]:
    if isinstance(spec, SwitchSpec):
        ports: list[dict[str, Any]] = []
        for port in spec.ports:
            if port.mode == "access":
                ports.append(
                    {
                        "bridge": "bridge0",
                        "interface": port.name,
                        "pvid": str(port.access_vlan if port.access_vlan is not None else 1),
                        "frame-types": "admit-only-untagged-and-priority-tagged",
                    }
                )
            else:
                ports.append(
                    {
                        "bridge": "bridge0",
                        "interface": port.name,
                        "pvid": "1",
                        "frame-types": "admit-only-vlan-tagged",
                    }
                )
        vlans: list[dict[str, Any]] = []
        for vlan in spec.vlans:
            tagged = ",".join(
                sorted(
                    p.name for p in spec.ports if p.mode == "trunk" and vlan.id in p.allowed_vlans
                )
            )
            untagged = ",".join(
                sorted(
                    p.name for p in spec.ports if p.mode == "access" and p.access_vlan == vlan.id
                )
            )
            rec: dict[str, Any] = {"bridge": "bridge0", "vlan-ids": str(vlan.id)}
            if tagged:
                rec["tagged"] = tagged
            if untagged:
                rec["untagged"] = untagged
            vlans.append(rec)
        return {
            "/interface bridge": [
                {"name": "bridge0", "vlan-filtering": True, "protocol-mode": "none"}
            ],
            "/interface bridge port": ports,
            "/interface bridge vlan": vlans,
        }

    addresses: list[dict[str, Any]] = [
        {"address": spec.loopback, "interface": "loopback0"},
    ]
    templates: list[dict[str, Any]] = [
        {"area": "backbone", "interfaces": "loopback0", "passive": True},
    ]
    bfd_configs: list[dict[str, Any]] = []
    for iface in spec.interfaces:
        if iface.address:
            addresses.append({"address": iface.address, "interface": iface.name})
        tmpl: dict[str, Any] = {"area": "backbone", "interfaces": iface.name}
        if iface.ospf_network == "point-to-point":
            tmpl["type"] = "ptp"
        if iface.ospf_cost is not None and int(iface.ospf_cost) != 1:
            tmpl["cost"] = int(iface.ospf_cost)
        if iface.passive:
            tmpl["passive"] = True
        if iface.bfd and iface.bfd.enabled:
            tmpl["use-bfd"] = True
            bfd_configs.append(
                {
                    "interfaces": iface.name,
                    "min-rx": f"{iface.bfd.min_rx_ms}ms",
                    "min-tx": f"{iface.bfd.min_tx_ms}ms",
                    "multiplier": int(iface.bfd.multiplier),
                }
            )
        templates.append(tmpl)

    records: dict[str, list[dict[str, Any]]] = {
        "/interface bridge": [{"name": "loopback0"}],
        "/ip address": addresses,
        "/routing ospf instance": [
            {"name": "default", "version": "2", "router-id": spec.router_id}
        ],
        "/routing ospf area": [{"name": "backbone", "area-id": "0.0.0.0", "instance": "default"}],
        "/routing ospf interface-template": templates,
    }
    if bfd_configs:
        records["/routing bfd configuration"] = bfd_configs
    fw_file = default_firewall_file()
    if fw_file.exists():
        policy = load_firewall_policy(fw_file)
        fw_rules = render_routeros_firewall(policy, spec)
        if fw_rules:
            records["/ip firewall filter"] = fw_rules
    return records


def _normalize_duration_ms(raw: Any) -> str:
    text = str(raw).strip()
    if text.endswith("ms"):
        return text
    if text.endswith("s") and text[:-1].replace(".", "", 1).isdigit():
        return f"{round(float(text[:-1]) * 1000)}ms"
    if ":" in text:
        parts = text.split(":")
        if len(parts) == 3:
            hours, mins, secs = int(parts[0]), int(parts[1]), float(parts[2])
            return f"{round((hours * 3600 + mins * 60 + secs) * 1000)}ms"
    if text.replace(".", "", 1).isdigit():
        val = float(text)
        return f"{round(val * 1000)}ms" if "." in text else f"{int(val)}ms"
    return text


def _normalize_record(section: str, row: dict[str, Any]) -> dict[str, Any]:
    if section == "/interface bridge":
        rec: dict[str, Any] = {"name": str(row.get("name", ""))}
        if row.get("vlan-filtering") in (True, "yes", "true"):
            rec["vlan-filtering"] = True
        if rec["name"] == "bridge0" and row.get("protocol-mode"):
            rec["protocol-mode"] = str(row.get("protocol-mode"))
        return rec
    if section == "/interface bridge port":
        return {
            "bridge": str(row.get("bridge", "bridge0")),
            "interface": str(row.get("interface", "")),
            "pvid": str(row.get("pvid", "1")),
            "frame-types": str(row.get("frame-types", "admit-all")),
        }
    if section == "/interface bridge vlan":
        tagged = ",".join(
            sorted(p.strip() for p in str(row.get("tagged", "")).split(",") if p.strip())
        )
        untagged = ",".join(
            sorted(p.strip() for p in str(row.get("untagged", "")).split(",") if p.strip())
        )
        rec = {
            "bridge": str(row.get("bridge", "bridge0")),
            "vlan-ids": str(row.get("vlan-ids", "")),
        }
        if tagged:
            rec["tagged"] = tagged
        if untagged:
            rec["untagged"] = untagged
        return rec
    if section == "/ip address":
        return {
            "address": str(row.get("address", "")),
            "interface": str(row.get("interface", "")),
        }
    if section == "/routing ospf instance":
        return {
            "name": str(row.get("name", "")),
            "version": str(row.get("version", "2")),
            "router-id": str(row.get("router-id", "")),
        }
    if section == "/routing ospf area":
        return {
            "name": str(row.get("name", "")),
            "area-id": str(row.get("area-id", "0.0.0.0")),
            "instance": str(row.get("instance", "default")),
        }
    if section == "/routing ospf interface-template":
        rec: dict[str, Any] = {
            "area": str(row.get("area", "")),
            "interfaces": str(row.get("interfaces", "")),
        }
        if row.get("type") == "ptp":
            rec["type"] = "ptp"
        if row.get("passive") in (True, "yes", "true") or rec["interfaces"] == "loopback0":
            rec["passive"] = True
        elif (
            row.get("cost") is not None and str(row.get("cost", "")) != "" and int(row["cost"]) != 1
        ):
            rec["cost"] = int(row["cost"])
        if row.get("use-bfd") in (True, "yes", "true"):
            rec["use-bfd"] = True
        return rec
    if section == "/routing bfd configuration":
        return {
            "interfaces": str(row.get("interfaces", "")),
            "min-rx": _normalize_duration_ms(row.get("min-rx", "100ms")),
            "min-tx": _normalize_duration_ms(row.get("min-tx", "100ms")),
            "multiplier": int(row.get("multiplier", 3)),
        }
    if section == "/ip firewall filter":
        rec = {
            "chain": str(row.get("chain", "")),
            "action": str(row.get("action", "")),
        }
        for key in (
            "connection-state",
            "in-interface",
            "out-interface",
            "src-address",
            "dst-address",
            "protocol",
            "dst-port",
        ):
            val = row.get(key)
            if val is not None and str(val) != "":
                sval = str(val)
                if key in {"src-address", "dst-address"}:
                    sval = sval.removesuffix("/32")
                rec[key] = sval
        return rec
    return {}


def format_records(records: dict[str, list[dict[str, Any]]]) -> list[str]:
    lines: list[str] = []
    for section in SECTIONS_ORDER:
        items = records.get(section, [])
        if not items:
            continue
        lines.append(section)
        rendered_items: list[str] = []
        for item in items:
            parts = []
            for k in sorted(item.keys()):
                v = item[k]
                if isinstance(v, bool):
                    parts.append(f"{k}={'yes' if v else 'no'}")
                else:
                    parts.append(f"{k}={v}")
            rendered_items.append("add " + " ".join(parts) + f' comment="{MANAGED_COMMENT}"')
        if section == "/ip firewall filter":
            lines.extend(rendered_items)
        else:
            lines.extend(sorted(rendered_items))
    return lines


def _api_path(section: str) -> str:
    return section.replace(" ", "/")


def fetch_current_records(
    api: Api,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    normalized: dict[str, list[dict[str, Any]]] = {}
    raw_by_section: dict[str, list[dict[str, Any]]] = {}
    for section in SECTIONS_ORDER:
        rows = [
            row for row in api.path(_api_path(section)) if row.get("comment") == MANAGED_COMMENT
        ]
        raw_by_section[section] = rows
        normalized[section] = [_normalize_record(section, row) for row in rows]
    return normalized, raw_by_section


def _reconcile_passive_templates(
    current: dict[str, list[dict[str, Any]]],
    desired: dict[str, list[dict[str, Any]]],
) -> None:
    passive_keys = {
        (item.get("area"), item.get("interfaces"))
        for item in desired.get("/routing ospf interface-template", [])
        if item.get("passive") is True
    }
    if not passive_keys:
        return
    for row in current.get("/routing ospf interface-template", []):
        if "passive" not in row and "type" not in row and "cost" not in row:
            if (row.get("area"), row.get("interfaces")) in passive_keys:
                row["passive"] = True


def compute_diff(
    router: str,
    current: dict[str, list[dict[str, Any]]],
    desired: dict[str, list[dict[str, Any]]],
) -> list[str]:
    _reconcile_passive_templates(current, desired)
    cur_lines = format_records(current)
    des_lines = format_records(desired)
    return list(
        difflib.unified_diff(
            cur_lines,
            des_lines,
            fromfile=f"{router}:current",
            tofile=f"{router}:desired",
            lineterm="",
        )
    )


def apply_records(api: Api, desired: dict[str, list[dict[str, Any]]]) -> bool:
    current, raw_by_section = fetch_current_records(api)
    _reconcile_passive_templates(current, desired)
    if format_records(current) == format_records(desired):
        return False

    for section in reversed(SECTIONS_ORDER):
        path = api.path(_api_path(section))
        desired_items = desired.get(section, [])
        if section == "/ip firewall filter":
            cur_fw = current.get(section, [])
            if cur_fw != desired_items:
                for row in raw_by_section.get(section, []):
                    if ".id" in row:
                        path.remove(str(row[".id"]))
            continue
        for row in raw_by_section.get(section, []):
            norm = _normalize_record(section, row)
            if norm not in desired_items and ".id" in row:
                path.remove(str(row[".id"]))

    current, _ = fetch_current_records(api)
    for section in SECTIONS_ORDER:
        path = api.path(_api_path(section))
        existing = current.get(section, [])
        if section == "/ip firewall filter":
            if existing != desired.get(section, []):
                for item in desired.get(section, []):
                    path.add(**item, comment=MANAGED_COMMENT)
            continue
        for item in desired.get(section, []):
            if item not in existing:
                path.add(**item, comment=MANAGED_COMMENT)

    return True


def parse_backup_records(backup_text: str) -> dict[str, list[dict[str, Any]]]:
    records: dict[str, list[dict[str, Any]]] = {s: [] for s in SECTIONS_ORDER}
    current_section = ""
    for raw_line in backup_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("/"):
            matched = next(
                (s for s in SECTIONS_ORDER if line == s or line.startswith(s + " add ")),
                None,
            )
            if matched is None:
                current_section = ""
                continue
            current_section = matched
            if line == matched:
                continue
            line = line[len(matched) :].strip()
        if current_section not in records or not line.startswith("add "):
            continue
        tokens = shlex.split(line[4:])
        kv: dict[str, Any] = {}
        for token in tokens:
            if "=" not in token:
                continue
            k, v = token.split("=", 1)
            if v == "yes":
                kv[k] = True
            elif v == "no":
                kv[k] = False
            else:
                kv[k] = v
        if kv.get("comment") == MANAGED_COMMENT:
            records[current_section].append(_normalize_record(current_section, kv))
    return records


def _resolve_target(
    router: str, host_arg: str | None, inventory_arg: str | None
) -> tuple[str, int, bool]:
    host = host_arg or ""
    port = int(os.environ.get("ROUTEROS_API_PORT") or 8728)
    use_ssl = os.environ.get("ROUTEROS_API_SSL", "").lower() in {"1", "true", "yes", "on"}
    if not host and inventory_arg:
        inv = load_inventory_hosts(Path(inventory_arg))
        if router in inv and inv[router].ansible_host:
            host = inv[router].ansible_host
            port = int(os.environ.get("ROUTEROS_API_PORT") or inv[router].routeros_api_port)
            if not os.environ.get("ROUTEROS_API_SSL"):
                use_ssl = inv[router].routeros_api_ssl
    if not host:
        raise SystemExit(f"No management host resolved for '{router}'")
    return host, port, use_ssl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="routeros_deploy")
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("plan", "apply", "backup", "rollback"):
        p = sub.add_parser(cmd)
        p.add_argument("--router", required=True)
        p.add_argument("--host", default="")
        p.add_argument("--inventory", default="")
        p.add_argument("--host-vars", default="")
        if cmd == "plan":
            p.add_argument("--detailed-exitcode", action="store_true")
        if cmd in ("backup", "rollback"):
            p.add_argument("--backup", required=True)

    args = parser.parse_args(argv)
    hv_dir = Path(args.host_vars) if args.host_vars else default_host_vars_dir()
    routers = load_routers(hv_dir)
    switches = load_switches(hv_dir)
    spec: RouterSpec | SwitchSpec | None = routers.get(args.router) or switches.get(args.router)
    if spec is None:
        raise SystemExit(f"Unknown device '{args.router}'")
    fw_file = default_firewall_file()
    if args.command == "apply" and isinstance(spec, RouterSpec) and fw_file.exists():
        try:
            validate_no_lockout(load_firewall_policy(fw_file))
        except LockoutError as exc:
            print(f"LOCKOUT PROTECTION: {exc}", file=sys.stderr)
            return 1
    host, port, use_ssl = _resolve_target(args.router, args.host, args.inventory)
    username = os.environ.get("ROUTEROS_USER") or "admin"
    password = os.environ.get("ROUTEROS_PASSWORD", "admin")

    api = _connect_api(host, username, password, port, use_ssl)
    try:
        if args.command == "plan":
            current, _ = fetch_current_records(api)
            desired = desired_records(spec)
            diff = compute_diff(args.router, current, desired)
            if not diff:
                print(f"{args.router}: no changes")
                return 0
            for line in diff:
                print(line)
            return 2 if args.detailed_exitcode else 0

        if args.command == "apply":
            current, _ = fetch_current_records(api)
            desired = desired_records(spec)
            diff = compute_diff(args.router, current, desired)
            changed = apply_records(api, desired)
            if changed and diff:
                for line in diff:
                    print(line, file=sys.stderr)
            print(f"{args.router}: {'changed' if changed else 'unchanged'}")
            return 0

        if args.command == "backup":
            current, _ = fetch_current_records(api)
            backup_path = Path(args.backup)
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path.write_text(json.dumps(current, indent=2), encoding="utf-8")
            print(f"{args.router}: backup saved to {backup_path}")
            return 0

        if args.command == "rollback":
            backup_path = Path(args.backup)
            backup_text = backup_path.read_text(encoding="utf-8")
            if backup_path.suffix == ".json":
                restored = json.loads(backup_text)
            else:
                restored = parse_backup_records(backup_text)
            changed = apply_records(api, restored)
            status_msg = "changed" if changed else "already matched backup"
            print(f"{args.router}: rolled back ({status_msg})")
            return 0
    finally:
        api.close()
    return 1


if __name__ == "__main__":
    sys.exit(main())
