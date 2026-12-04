import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
LABS_DIR = REPO_ROOT / "labs"
DEFAULT_LAB = "sample"

_IP_ADDR_RE = re.compile(r"\bip\s+addr(?:ess)?\s+add\s+(\d+\.\d+\.\d+\.\d+)(?:/\d+)?")
_ACTIVE_LAB_LOCK = threading.Lock()
_ACTIVE_LAB: str | None = None


def set_active_lab(lab: str | None) -> None:
    global _ACTIVE_LAB
    cleaned = lab.strip() if lab is not None and lab.strip() else None
    with _ACTIVE_LAB_LOCK:
        _ACTIVE_LAB = cleaned


def get_active_lab() -> str | None:
    with _ACTIVE_LAB_LOCK:
        return _ACTIVE_LAB


@dataclass(frozen=True)
class LabPaths:
    name: str
    root: Path
    topology_file: Path
    inventory_file: Path
    host_vars_dir: Path
    firewall_file: Path
    expectations_file: Path
    container_prefix: str


def get_lab_name(lab: str | None = None) -> str:
    if lab is not None and lab.strip():
        return lab.strip()
    active = get_active_lab()
    if active is not None:
        return active
    env_lab = os.environ.get("NETLAB_LAB", "").strip()
    return env_lab or DEFAULT_LAB


def _read_container_prefix(topology_file: Path, inventory_file: Path, lab_name: str) -> str:
    if topology_file.exists():
        data = yaml.safe_load(topology_file.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict) and data.get("name"):
            return f"clab-{data['name']}"
    if inventory_file.exists():
        data = yaml.safe_load(inventory_file.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict):
            all_sec = data.get("all", {})
            if isinstance(all_sec, dict):
                vars_sec = all_sec.get("vars", {})
                if isinstance(vars_sec, dict) and vars_sec.get("container_prefix"):
                    return str(vars_sec["container_prefix"])
    return f"clab-{lab_name}"


def resolve_lab_paths(lab: str | None = None, labs_dir: Path | None = None) -> LabPaths:
    base_labs_dir = labs_dir or LABS_DIR
    env_dir = os.environ.get("NETLAB_LAB_DIR", "").strip()
    active = get_active_lab()
    if lab is None and active is None and env_dir:
        root = Path(env_dir).resolve()
        name = root.name
    else:
        name = get_lab_name(lab)
        root = (base_labs_dir / name).resolve()

    topology_file = root / "topology.clab.yml"
    inventory_file = root / "hosts.yml"
    host_vars_dir = root / "host_vars"
    firewall_file = root / "firewall.yml"
    expectations_file = root / "expectations.yml"
    prefix = _read_container_prefix(topology_file, inventory_file, name)
    return LabPaths(
        name=name,
        root=root,
        topology_file=topology_file,
        inventory_file=inventory_file,
        host_vars_dir=host_vars_dir,
        firewall_file=firewall_file,
        expectations_file=expectations_file,
        container_prefix=prefix,
    )


def parse_topology_host_ips(topology_file: Path) -> dict[str, str]:
    if not topology_file.exists():
        return {}
    data = yaml.safe_load(topology_file.read_text(encoding="utf-8")) or {}
    nodes = data.get("topology", {}).get("nodes", {})
    if not isinstance(nodes, dict):
        return {}
    host_ips: dict[str, str] = {}
    for name, spec in nodes.items():
        if not isinstance(spec, dict):
            continue
        exec_cmds = spec.get("exec", [])
        if not isinstance(exec_cmds, list):
            continue
        for cmd in exec_cmds:
            match = _IP_ADDR_RE.search(str(cmd))
            if match:
                host_ips[str(name)] = match.group(1)
                break
    return host_ips
