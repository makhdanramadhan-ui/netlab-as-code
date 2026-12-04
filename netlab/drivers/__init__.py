import json
import os
import subprocess
from pathlib import Path

from netlab.docker import container_name, get_container_prefix
from netlab.drivers.base import DriverError, RouterDriver, SwitchDriver
from netlab.drivers.cisco_ios import CiscoIosDriver
from netlab.drivers.frr import FrrDriver
from netlab.drivers.routeros import RouterOSDriver
from netlab.inventory import (
    default_host_vars_dir,
    load_inventory_hosts,
    load_routers,
    load_switches,
)


def _docker_management_ip(node: str, prefix: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["docker", "inspect", container_name(node, prefix)],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise DriverError(
            f"docker CLI not found while resolving management IP for '{node}'"
        ) from exc
    if result.returncode != 0:
        raise DriverError(f"Container '{container_name(node, prefix)}' not found")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise DriverError(f"Invalid docker inspect output for '{node}'") from exc
    if not payload:
        raise DriverError(f"No inspect metadata for '{node}'")
    networks = payload[0].get("NetworkSettings", {}).get("Networks", {})
    for net in networks.values():
        ip = net.get("IPAddress")
        if ip:
            return str(ip)
    raise DriverError(f"No management IP found for container '{container_name(node, prefix)}'")


def _parse_bool_env(name: str) -> bool | None:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return None
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def get_driver(
    node: str,
    prefix: str | None = None,
    host_vars_dir: Path | None = None,
    inventory_path: Path | None = None,
) -> RouterDriver:
    resolved_prefix = prefix or get_container_prefix()
    resolved_hv = host_vars_dir or default_host_vars_dir()
    routers = load_routers(resolved_hv)
    switches = load_switches(resolved_hv)
    spec = routers.get(node) or switches.get(node)
    if spec is None or spec.platform == "frr":
        return FrrDriver(node, prefix=resolved_prefix)
    if spec.platform not in {"routeros", "cisco_ios"}:
        raise DriverError(f"Unsupported platform '{spec.platform}' for '{node}'")

    inv_file = inventory_path
    if inv_file is None:
        env_inv = os.environ.get("NETLAB_INVENTORY")
        if env_inv:
            inv_file = Path(env_inv)

    host: str | None = None
    ssh_port = 22
    port = 8728
    use_ssl = False
    if inv_file is not None and inv_file.exists():
        inv_hosts = load_inventory_hosts(inv_file)
        inv_host = inv_hosts.get(node)
        if inv_host is not None:
            host = inv_host.ansible_host
            ssh_port = inv_host.ansible_port
            port = inv_host.routeros_api_port
            use_ssl = inv_host.routeros_api_ssl

    if not host:
        host = _docker_management_ip(node, prefix=resolved_prefix)

    if spec.platform == "cisco_ios":
        env_ssh_port = os.environ.get("CISCO_IOS_SSH_PORT")
        if env_ssh_port:
            ssh_port = int(env_ssh_port)
        username = os.environ.get("CISCO_IOS_USER") or "admin"
        password = os.environ.get("CISCO_IOS_PASSWORD") or "admin"
        secret = os.environ.get("CISCO_IOS_ENABLE_SECRET") or password
        return CiscoIosDriver(
            host=host,
            username=username,
            password=password,
            port=ssh_port,
            secret=secret,
        )

    env_port = os.environ.get("ROUTEROS_API_PORT")
    if env_port:
        port = int(env_port)
    env_ssl = _parse_bool_env("ROUTEROS_API_SSL")
    if env_ssl is not None:
        use_ssl = env_ssl

    username = os.environ.get("ROUTEROS_USER") or "admin"
    password = os.environ.get("ROUTEROS_PASSWORD", "admin")
    return RouterOSDriver(
        host=host,
        username=username,
        password=password,
        port=port,
        use_ssl=use_ssl,
    )


__all__ = [
    "CiscoIosDriver",
    "DriverError",
    "FrrDriver",
    "RouterDriver",
    "RouterOSDriver",
    "SwitchDriver",
    "get_driver",
]
