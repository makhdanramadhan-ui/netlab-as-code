import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Literal

import yaml

from netlab.dashboard.errors import ApiError
from netlab.dashboard.schemas import LabFileOut, LabSummaryOut
from netlab.dashboard.topology import LabGateway, LiveLabGateway, parse_topology
from netlab.lab import LabPaths, get_lab_name, resolve_lab_paths

LAB_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
MAX_IMPORT_BYTES = 20 * 1024 * 1024
CONFIG_EXTENSIONS = {".cfg", ".txt", ".conf"}


def validate_lab_name(name: str) -> str:
    cleaned = name.strip()
    if not LAB_NAME_RE.match(cleaned):
        raise ApiError(
            400,
            "invalid_name",
            f"Invalid lab name '{name}'. Use 2-32 lowercase letters, digits, or '-'.",
        )
    return cleaned


def read_lab_metadata(
    lab_dir: Path, name: str
) -> tuple[str, str, bool, Literal["example", "user", "imported"]]:
    meta_file = lab_dir / "lab.yml"
    title = name
    description = ""
    example = False
    raw_source = ""
    if meta_file.is_file():
        data = yaml.safe_load(meta_file.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict):
            if data.get("title"):
                title = str(data["title"])
            if data.get("description"):
                description = str(data["description"])
            example = bool(data.get("example", False))
            raw_source = str(data.get("source", "")).strip().lower()
    if example:
        source: Literal["example", "user", "imported"] = "example"
    elif raw_source == "imported":
        source = "imported"
    else:
        source = "user"
    return title, description, example, source


def write_imported_lab_metadata(lab_dir: Path, name: str, kind: str, router_platform: str) -> None:
    payload = {
        "title": name,
        "description": f"Imported from {kind} ({router_platform}).",
        "example": False,
        "source": "imported",
    }
    (lab_dir / "lab.yml").write_text(
        "---\n" + yaml.safe_dump(payload, sort_keys=False),
        encoding="utf-8",
    )


def list_running_containers() -> set[str] | None:
    try:
        res = subprocess.run(
            ["docker", "ps", "--filter", "status=running", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    return {line.strip() for line in res.stdout.splitlines() if line.strip()}


def is_lab_running(
    lab_paths: LabPaths,
    running_containers: set[str] | None,
    gateway: LabGateway | None = None,
) -> bool:
    if not lab_paths.topology_file.is_file():
        return False
    if running_containers is not None:
        nodes, _ = parse_topology(lab_paths.topology_file)
        return bool(nodes) and all(
            f"{lab_paths.container_prefix}-{node.name}" in running_containers for node in nodes
        )
    if (
        gateway is not None
        and not isinstance(gateway, LiveLabGateway)
        and lab_paths.name == get_lab_name()
    ):
        nodes = gateway.list_topology_nodes()
        return bool(nodes) and all(
            gateway.get_container_runtime(node.name).state == "running" for node in nodes
        )
    return False


def has_running_containers(
    lab_paths: LabPaths,
    running_containers: set[str] | None,
) -> bool:
    if not lab_paths.topology_file.is_file() or not running_containers:
        return False
    nodes, _ = parse_topology(lab_paths.topology_file)
    return any(f"{lab_paths.container_prefix}-{node.name}" in running_containers for node in nodes)


def find_other_running_lab(active_name: str, labs_dir: Path) -> str | None:
    running_containers = list_running_containers()
    if not running_containers or not labs_dir.is_dir():
        return None
    for entry in sorted(labs_dir.iterdir()):
        if not entry.is_dir() or entry.name == active_name:
            continue
        if not (entry / "topology.clab.yml").is_file():
            continue
        paths = resolve_lab_paths(entry.name, labs_dir=labs_dir)
        if has_running_containers(paths, running_containers):
            return entry.name
    return None


def list_labs(labs_dir: Path, gateway: LabGateway | None = None) -> list[LabSummaryOut]:
    if not labs_dir.is_dir():
        return []
    active_name = get_lab_name()
    running_containers = list_running_containers()
    items: list[LabSummaryOut] = []
    for entry in labs_dir.iterdir():
        if not entry.is_dir():
            continue
        topo_file = entry / "topology.clab.yml"
        if not topo_file.is_file():
            continue
        name = entry.name
        title, description, example, source = read_lab_metadata(entry, name)
        nodes, links = parse_topology(topo_file)
        paths = resolve_lab_paths(name, labs_dir=labs_dir)
        running = is_lab_running(paths, running_containers, gateway=gateway)
        items.append(
            LabSummaryOut(
                name=name,
                title=title,
                description=description,
                example=example,
                source=source,
                nodes=len(nodes),
                links=len(links),
                running=running,
                active=name == active_name,
                has_import_report=(entry / "IMPORT_REPORT.md").is_file(),
            )
        )
    items.sort(key=lambda item: (not item.example, item.name))
    return items


def require_lab_dir(labs_dir: Path, name: str) -> Path:
    if not LAB_NAME_RE.match(name) and not (labs_dir / name / "topology.clab.yml").is_file():
        raise ApiError(404, "lab_not_found", f"Lab '{name}' not found")
    lab_dir = (labs_dir / name).resolve()
    if (
        not lab_dir.is_relative_to(labs_dir.resolve())
        or not (lab_dir / "topology.clab.yml").is_file()
    ):
        raise ApiError(404, "lab_not_found", f"Lab '{name}' not found")
    return lab_dir


def list_lab_files(labs_dir: Path, name: str, repo_root: Path) -> list[LabFileOut]:
    lab_dir = require_lab_dir(labs_dir, name)
    resolved_root = repo_root.resolve()

    def rel(path: Path) -> str:
        resolved = path.resolve()
        if resolved.is_relative_to(resolved_root):
            return resolved.relative_to(resolved_root).as_posix()
        return f"labs/{name}/{path.relative_to(lab_dir).as_posix()}"

    files: list[LabFileOut] = []
    topo = lab_dir / "topology.clab.yml"
    if topo.is_file():
        files.append(LabFileOut(path=rel(topo), purpose="Containerlab topology and node links"))
    host_vars = lab_dir / "host_vars"
    if host_vars.is_dir():
        for hv in sorted(host_vars.glob("*.yml")):
            files.append(LabFileOut(path=rel(hv), purpose=f"Device intent config for {hv.stem}"))
    fw = lab_dir / "firewall.yml"
    if fw.is_file():
        files.append(LabFileOut(path=rel(fw), purpose="Firewall zones and filter rules"))
    exp = lab_dir / "expectations.yml"
    if exp.is_file():
        files.append(LabFileOut(path=rel(exp), purpose="Reachability, path, and failover tests"))
    return files


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> list[Path]:
    dest_resolved = dest_dir.resolve()
    extracted: list[Path] = []
    total_size = 0
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                member_path = Path(info.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise ApiError(
                        400,
                        "invalid_input",
                        f"Unsafe path in zip archive: '{info.filename}'",
                    )
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ApiError(
                        400,
                        "invalid_input",
                        f"Symlink entries are not allowed in zip archive: '{info.filename}'",
                    )
                target = (dest_resolved / member_path).resolve()
                if not target.is_relative_to(dest_resolved):
                    raise ApiError(
                        400,
                        "invalid_input",
                        f"Unsafe path in zip archive: '{info.filename}'",
                    )
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                total_size += info.file_size
                if total_size > MAX_IMPORT_BYTES:
                    raise ApiError(
                        413,
                        "too_large",
                        "Extracted archive exceeds 20 MB limit",
                    )
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted.append(target)
    except zipfile.BadZipFile as exc:
        raise ApiError(400, "invalid_input", f"Invalid zip archive: {exc}") from exc
    return extracted
