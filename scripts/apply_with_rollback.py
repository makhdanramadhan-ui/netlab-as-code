import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from netlab.firewall import (
    LockoutError,
    default_firewall_file,
    load_firewall_policy,
    validate_no_lockout,
)
from netlab.inventory import load_inventory_hosts, load_routers, load_switches
from netlab.lab import resolve_lab_for_inventory


def _latest_backup(backups_dir: Path, router: str, since_ts: float) -> Path | None:
    candidates = sorted(
        backups_dir.glob(f"{router}-*.rsc"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        if path.stat().st_mtime >= since_ts - 2.0:
            return path
    return candidates[0] if candidates else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--lab", default="")
    args = parser.parse_args(argv)

    try:
        lab_name = resolve_lab_for_inventory(Path(args.inventory), lab=args.lab or None)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    os.environ["NETLAB_LAB"] = lab_name
    fw_file = default_firewall_file()
    if fw_file.exists():
        try:
            validate_no_lockout(load_firewall_policy(fw_file))
        except LockoutError as exc:
            print(f"LOCKOUT PROTECTION: {exc}", file=sys.stderr)
            return 1

    start_ts = time.time()
    inv_hosts = load_inventory_hosts(Path(args.inventory))
    devices = {**load_routers(), **load_switches()}
    backups_dir = Path("backups")
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(start_ts))
    json_backups: dict[str, Path] = {}
    for name, inv_host in inv_hosts.items():
        spec = devices.get(name)
        if spec is None or not inv_host.ansible_host:
            continue
        if spec.platform == "routeros":
            snap_path = backups_dir / f"{name}-{ts_tag}.json"
            snap_res = subprocess.run(
                [
                    "uv",
                    "run",
                    "python",
                    "-m",
                    "netlab.routeros_deploy",
                    "backup",
                    "--router",
                    name,
                    "--inventory",
                    args.inventory,
                    "--backup",
                    str(snap_path),
                ],
                check=False,
            )
            if snap_res.returncode == 0:
                json_backups[name] = snap_path
        elif spec.platform == "cisco_ios":
            cfg_path = backups_dir / f"{name}-{ts_tag}.cfg"
            subprocess.run(
                [
                    "uv",
                    "run",
                    "python",
                    "-m",
                    "netlab.cisco_deploy",
                    "backup",
                    "--host-name",
                    name,
                    "--inventory",
                    args.inventory,
                    "--backup",
                    str(cfg_path),
                ],
                check=False,
            )

    apply_res = subprocess.run(
        ["uv", "run", "ansible-playbook", "-i", args.inventory, "playbooks/apply.yml"],
        check=False,
    )
    if apply_res.returncode != 0:
        return apply_res.returncode

    env = os.environ.copy()
    env["NETLAB_LAB"] = lab_name
    env["NETLAB_INVENTORY"] = args.inventory
    verify_res = subprocess.run(
        ["uv", "run", "pytest", "-v"],
        env=env,
        check=False,
    )
    if verify_res.returncode == 0:
        return 0

    print("Verification failed; initiating rollback from pre-apply backups...", file=sys.stderr)
    for name in inv_hosts:
        spec = devices.get(name)
        if spec is None:
            continue
        if spec.platform == "cisco_ios":
            rb = subprocess.run(
                [
                    "uv",
                    "run",
                    "python",
                    "-m",
                    "netlab.cisco_deploy",
                    "rollback",
                    "--host-name",
                    name,
                    "--inventory",
                    args.inventory,
                ],
                check=False,
            )
            if rb.returncode != 0:
                print(f"Rollback failed for {name}", file=sys.stderr)
            continue
        if spec.platform != "routeros":
            continue
        backup = json_backups.get(name) or _latest_backup(backups_dir, name, start_ts)
        if backup is None:
            print(f"No backup found for {name}; cannot roll back", file=sys.stderr)
            continue
        rb = subprocess.run(
            [
                "uv",
                "run",
                "python",
                "-m",
                "netlab.routeros_deploy",
                "rollback",
                "--router",
                name,
                "--inventory",
                args.inventory,
                "--backup",
                str(backup),
            ],
            check=False,
        )
        if rb.returncode != 0:
            print(f"Rollback failed for {name}", file=sys.stderr)
    return verify_res.returncode


if __name__ == "__main__":
    raise SystemExit(main())
