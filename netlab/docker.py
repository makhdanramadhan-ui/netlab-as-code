import json
import os
import subprocess
from typing import Any

from netlab.lab import resolve_lab_paths

CONTAINER_PREFIX = "clab-netlab"


def get_container_prefix() -> str:
    env_prefix = os.environ.get("NETLAB_CONTAINER_PREFIX", "").strip()
    if env_prefix:
        return env_prefix
    return resolve_lab_paths().container_prefix


def container_name(node: str, prefix: str | None = None) -> str:
    resolved_prefix = prefix or get_container_prefix()
    return f"{resolved_prefix}-{node}"


def docker_exec(
    node: str,
    cmd: list[str],
    prefix: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "exec", container_name(node, prefix), *cmd],
        capture_output=True,
        text=True,
        check=check,
    )


def vtysh_json(node: str, show_cmd: str, prefix: str | None = None) -> dict[str, Any]:
    result = docker_exec(node, ["vtysh", "-c", f"{show_cmd} json"], prefix=prefix)
    stdout = result.stdout.strip()
    if not stdout:
        return {}
    return json.loads(stdout)
