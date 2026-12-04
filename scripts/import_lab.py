import argparse
import sys
from pathlib import Path

from netlab.importer import ImportInputError, import_config_dir, import_pkt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import a Packet Tracer .pkt file or Cisco running-config directory."
    )
    sub = parser.add_subparsers(dest="mode", required=True)

    pkt_p = sub.add_parser("pkt", help="Import from Packet Tracer .pkt file")
    pkt_p.add_argument("--file", required=True, help="Path to .pkt file")
    pkt_p.add_argument("--name", required=True, help="Target lab name under labs/")
    pkt_p.add_argument(
        "--router-platform",
        choices=("frr", "routeros"),
        default="frr",
        help="Target platform for routers (default: frr)",
    )

    cfg_p = sub.add_parser("config", help="Import from directory of running-config files")
    cfg_p.add_argument("--dir", required=True, help="Directory of running-config files")
    cfg_p.add_argument("--name", required=True, help="Target lab name under labs/")
    cfg_p.add_argument(
        "--router-platform",
        choices=("frr", "routeros"),
        default="frr",
        help="Target platform for routers (default: frr)",
    )

    args = parser.parse_args(argv)
    try:
        if args.mode == "pkt":
            res = import_pkt(
                Path(args.file),
                args.name,
                router_platform=args.router_platform,
            )
        else:
            res = import_config_dir(
                Path(args.dir),
                args.name,
                router_platform=args.router_platform,
            )
    except (ImportInputError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Imported lab '{res.lab_name}' -> {res.lab_dir}\n"
        f"  Devices: {res.devices_mapped} "
        f"(routers={len(res.routers)}, switches={len(res.switches)}, hosts={len(res.hosts)})\n"
        f"  Unsupported entries: {res.unsupported_count}\n"
        f"  Report: {res.report_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
