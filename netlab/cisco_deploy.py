import argparse
import os
import sys
from ipaddress import ip_interface
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from netmiko import ConnectHandler

from netlab.firewall import default_firewall_file, load_firewall_policy, render_cisco_acls
from netlab.inventory import (
    default_host_vars_dir,
    load_inventory_hosts,
    load_routers,
    load_switches,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def _cidr_ip(value: str) -> str:
    return str(ip_interface(value).ip)


def _cidr_mask(value: str) -> str:
    return str(ip_interface(value).netmask)


def _cidr_network(value: str) -> str:
    return str(ip_interface(value).network.network_address)


def _cidr_wildcard(value: str) -> str:
    return str(ip_interface(value).network.hostmask)


def render_cisco_config(
    node: str,
    host_vars_dir: Path | None = None,
    firewall_path: Path | None = None,
) -> str:
    hv_dir = host_vars_dir or default_host_vars_dir()
    routers = load_routers(hv_dir)
    switches = load_switches(hv_dir)
    spec = routers.get(node) or switches.get(node)
    if spec is None:
        raise ValueError(f"Unknown Cisco IOS host '{node}'")
    if spec.platform != "cisco_ios":
        raise ValueError(f"Host '{node}' has platform '{spec.platform}', expected 'cisco_ios'")

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["cidr_ip"] = _cidr_ip
    env.filters["cidr_mask"] = _cidr_mask
    env.filters["cidr_network"] = _cidr_network
    env.filters["cidr_wildcard"] = _cidr_wildcard
    template = env.get_template("cisco_ios.cfg.j2")

    if spec.role == "switch":
        return template.render(
            hostname=spec.name,
            role="switch",
            vlans=spec.vlans,
            interfaces=spec.ports,
        )

    fw_file = firewall_path or default_firewall_file()
    firewall_acls = ""
    if fw_file.exists():
        policy = load_firewall_policy(fw_file)
        firewall_acls = render_cisco_acls(policy, spec)

    return template.render(
        hostname=spec.name,
        role="router",
        router_id=spec.router_id,
        loopback=spec.loopback,
        interfaces=spec.interfaces,
        ospf=spec.ospf,
        firewall_acls=firewall_acls,
    )


def _resolve_target(
    node: str,
    host: str | None,
    inventory: str | None,
) -> tuple[str, int, str, str, str]:
    target_host = host
    port = 22
    if inventory:
        inv_hosts = load_inventory_hosts(Path(inventory))
        inv_host = inv_hosts.get(node)
        if inv_host is not None:
            if not target_host and inv_host.ansible_host:
                target_host = inv_host.ansible_host
            port = inv_host.ansible_port
    if not target_host:
        raise ValueError(f"Cannot resolve management host for '{node}'")
    env_port = os.environ.get("CISCO_IOS_SSH_PORT")
    if env_port:
        port = int(env_port)
    username = os.environ.get("CISCO_IOS_USER") or "admin"
    password = os.environ.get("CISCO_IOS_PASSWORD") or "admin"
    secret = os.environ.get("CISCO_IOS_ENABLE_SECRET") or password
    return target_host, port, username, password, secret


def backup_cisco_config(
    host: str,
    port: int,
    username: str,
    password: str,
    secret: str,
    backup_path: Path,
) -> Path:
    conn = ConnectHandler(
        device_type="cisco_ios",
        host=host,
        port=port,
        username=username,
        password=password,
        secret=secret,
    )
    try:
        conn.enable()
        running = conn.send_command("show running-config")
        conn.send_command_timing("copy running-config flash:netlab-backup.cfg\n\n")
    finally:
        conn.disconnect()
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path.write_text(running, encoding="utf-8")
    return backup_path


def rollback_cisco_config(
    host: str,
    port: int,
    username: str,
    password: str,
    secret: str,
    remote_path: str = "flash:netlab-backup.cfg",
) -> str:
    conn = ConnectHandler(
        device_type="cisco_ios",
        host=host,
        port=port,
        username=username,
        password=password,
        secret=secret,
    )
    try:
        conn.enable()
        output = conn.send_command(f"configure replace {remote_path} force")
    finally:
        conn.disconnect()
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="netlab.cisco_deploy")
    sub = parser.add_subparsers(dest="command", required=True)

    p_render = sub.add_parser("render")
    p_render.add_argument("--host", required=True)
    p_render.add_argument("--host-vars", default="")
    p_render.add_argument("--firewall", default="")
    p_render.add_argument("--out", default="")

    p_backup = sub.add_parser("backup")
    p_backup.add_argument("--host-name", required=True)
    p_backup.add_argument("--host", default="")
    p_backup.add_argument("--inventory", default="")
    p_backup.add_argument("--backup", required=True)

    p_rb = sub.add_parser("rollback")
    p_rb.add_argument("--host-name", required=True)
    p_rb.add_argument("--host", default="")
    p_rb.add_argument("--inventory", default="")
    p_rb.add_argument("--remote-backup", default="flash:netlab-backup.cfg")

    args = parser.parse_args(argv)
    if args.command == "render":
        hv_dir = Path(args.host_vars) if args.host_vars else None
        fw_file = Path(args.firewall) if args.firewall else None
        rendered = render_cisco_config(args.host, host_vars_dir=hv_dir, firewall_path=fw_file)
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
        return 0

    target_host, port, username, password, secret = _resolve_target(
        args.host_name,
        args.host or None,
        args.inventory or None,
    )
    if args.command == "backup":
        saved = backup_cisco_config(
            target_host, port, username, password, secret, Path(args.backup)
        )
        print(f"Saved Cisco IOS running-config backup to {saved}")
        return 0

    if args.command == "rollback":
        out = rollback_cisco_config(
            target_host, port, username, password, secret, args.remote_backup
        )
        sys.stdout.write(out)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
