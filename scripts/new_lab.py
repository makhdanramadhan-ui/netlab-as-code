import argparse
import re
import sys
from pathlib import Path

from netlab.lab import LABS_DIR

_VALID_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")

_HOST_IMAGE = (
    "ghcr.io/hellt/network-multitool:latest"
    "@sha256:a8d96c19e593e227d7b16d320a04256ba00434028f0adb9f7da206bf098c7140"
)
_DAEMONS_TEXT = """bgpd=no
ospfd=yes
ospf6d=no
ripd=no
ripngd=no
isisd=no
pimd=no
ldpd=no
nhrpd=no
eigrpd=no
babeld=no
sharpd=no
pbrd=no
bfdd=no
fabricd=no
vrrpd=no
pathd=no
"""


def scaffold_lab(name: str, labs_dir: Path = LABS_DIR) -> Path:
    if not _VALID_NAME_RE.match(name):
        raise ValueError(
            f"Invalid lab name '{name}'. "
            "Use letters, digits, '-' or '_', starting with a letter or digit."
        )
    target = labs_dir / name
    if target.exists():
        raise FileExistsError(f"Lab directory already exists: {target}")

    host_vars = target / "host_vars"
    host_vars.mkdir(parents=True, exist_ok=False)

    (target / "daemons").write_text(_DAEMONS_TEXT, encoding="utf-8")

    (target / "topology.clab.yml").write_text(
        f"""---
name: {name}

topology:
  nodes:
    r1:
      kind: linux
      image: quay.io/frrouting/frr:10.7.1
      binds:
        - daemons:/etc/frr/daemons:ro
    r2:
      kind: linux
      image: quay.io/frrouting/frr:10.7.1
      binds:
        - daemons:/etc/frr/daemons:ro
    h1:
      kind: linux
      image: {_HOST_IMAGE}
      exec:
        - ip addr add 10.1.1.10/24 dev eth1
        - ip route replace default via 10.1.1.1
    h2:
      kind: linux
      image: {_HOST_IMAGE}
      exec:
        - ip addr add 10.1.2.10/24 dev eth1
        - ip route replace default via 10.1.2.1

  links:
    - endpoints: ["r1:eth1", "r2:eth1"]
    - endpoints: ["r1:eth2", "h1:eth1"]
    - endpoints: ["r2:eth2", "h2:eth1"]
""",
        encoding="utf-8",
    )

    (target / "hosts.yml").write_text(
        f"""---
all:
  children:
    routers:
      hosts:
        r1:
        r2:
  vars:
    ansible_connection: local
    container_prefix: clab-{name}
""",
        encoding="utf-8",
    )

    (host_vars / "r1.yml").write_text(
        """---
platform: frr
router_id: 10.255.0.1
loopback: 10.255.0.1/32
interfaces:
  - name: eth1
    address: 10.0.0.0/31
    ospf_network: point-to-point
    ospf_cost: 10
  - name: eth2
    address: 10.1.1.1/24
    passive: true
""",
        encoding="utf-8",
    )

    (host_vars / "r2.yml").write_text(
        """---
platform: frr
router_id: 10.255.0.2
loopback: 10.255.0.2/32
interfaces:
  - name: eth1
    address: 10.0.0.1/31
    ospf_network: point-to-point
    ospf_cost: 10
  - name: eth2
    address: 10.1.2.1/24
    passive: true
""",
        encoding="utf-8",
    )

    (target / "firewall.yml").write_text(
        """---
admin_hosts:
  - 172.20.20.0/24

management_ports:
  - protocol: tcp
    port: "22"
  - protocol: tcp
    port: "8728"

default_policy:
  input: drop
  forward: drop
  established_related: true

zones:
  core:
    subnets:
      - 10.0.0.0/24
      - 10.255.0.0/24
  lan:
    subnets:
      - 10.1.0.0/16

rules:
  - id: allow-mgmt-admin-ssh
    chain: input
    src_zone: any
    dst_zone: self
    protocol: tcp
    port: "22"
    src_addrs:
      - 172.20.20.0/24
    action: accept
    description: Allow management SSH from admin subnet
  - id: allow-mgmt-admin-ros-api
    chain: input
    src_zone: any
    dst_zone: self
    protocol: tcp
    port: "8728"
    src_addrs:
      - 172.20.20.0/24
    action: accept
    description: Allow RouterOS API from admin subnet
  - id: allow-core-ospf
    chain: input
    src_zone: any
    dst_zone: self
    protocol: ospf
    action: accept
    description: Allow OSPF control plane
  - id: allow-lan-icmp
    chain: forward
    src_zone: lan
    dst_zone: lan
    protocol: icmp
    action: accept
    description: Allow ICMP between LAN hosts
""",
        encoding="utf-8",
    )

    (target / "expectations.yml").write_text(
        """---
hosts:
  h1: 10.1.1.10/24
  h2: 10.1.2.10/24

reachability:
  - {src: h1, dst: h2, expect: allow, protocol: icmp}
  - {src: h2, dst: h1, expect: allow, protocol: icmp}

paths:
  - src: h1
    dst: h2
    routers: [r1, r2]
""",
        encoding="utf-8",
    )
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="new_lab")
    parser.add_argument("--name", required=True)
    args = parser.parse_args(argv)
    try:
        created = scaffold_lab(args.name)
    except (ValueError, FileExistsError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Created lab scaffold at {created}")
    print(
        f"Next: make up LAB={args.name} && make deploy LAB={args.name} && make test LAB={args.name}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
