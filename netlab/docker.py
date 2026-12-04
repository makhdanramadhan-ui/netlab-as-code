import json
import subprocess
from typing import Any

CONTAINER_PREFIX = "clab-netlab"


def container_name(node: str, prefix: str = CONTAINER_PREFIX) -> str:
    return f"{prefix}-{node}"


def docker_exec(
    node: str,
    cmd: list[str],
    prefix: str = CONTAINER_PREFIX,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "exec", container_name(node, prefix), *cmd],
        capture_output=True,
        text=True,
        check=check,
    )


def vtysh_json(node: str, show_cmd: str, prefix: str = CONTAINER_PREFIX) -> dict[str, Any]:
    result = docker_exec(node, ["vtysh", "-c", f"{show_cmd} json"], prefix=prefix)
    stdout = result.stdout.strip()
    if not stdout:
        return {}
    return json.loads(stdout)
