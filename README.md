# netlab-as-code

[![CI](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml/badge.svg)](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml)

![netlab-as-code dashboard demo](docs/demo.gif)

`netlab-as-code` defines a routed network lab as versioned source code so that topology creation, router configuration, and routing verification execute reproducibly in two stages:

1. **Lab stage**: Build and verify configurations in an emulated containerlab topology running FRRouting (FRR) and MikroTik RouterOS CHR.
2. **Device stage**: Preview (`make plan`), apply (`make apply`), and verify (`make verify`) the same vendor-neutral YAML intent against real MikroTik RouterOS devices over their management IP.

## Topology

```mermaid
graph LR
    h1["h1 VLAN 10 (10.1.1.10/24)"] ---|"eth1 - ether3 (VLAN 10)"| sw1["sw1 RouterOS Switch"]
    h3["h3 VLAN 10 (10.1.1.11/24)"] ---|"eth1 - ether4 (VLAN 10)"| sw1
    h4["h4 VLAN 20 (10.1.20.10/24)"] ---|"eth1 - ether5 (VLAN 20)"| sw1
    h5["h5 VLAN 30 (10.1.30.10/24)"] ---|"eth1 - ether6 (VLAN 30)"| sw1
    ap1["ap1 OpenWrt AP (Corp-Users V10, Corp-Guest V30)"] ---|"eth1 - ether7 (Trunk 10,20,30)"| sw1
    sw1 ---|"ether2 - eth3 (Trunk 10,20,30)"| r1["r1 FRR (10.255.0.1/32)"]
    r1 ---|"eth1 - eth1 (cost 10)"| r2["r2 FRR (10.255.0.2/32)"]
    r2 ---|"eth2 - eth1 (cost 10)"| r4["r4 FRR (10.255.0.4/32)"]
    r1 ---|"eth2 - ether2 (cost 100)"| r3["r3 RouterOS (10.255.0.3/32)"]
    r3 ---|"ether3 - eth2 (cost 100)"| r4
    r4 ---|"eth3 - eth1"| h2["h2 (10.1.4.10/24)"]
```

## Addressing

| Node | Platform | Interface | IPv4 / VLAN | Peer | OSPF Cost | Role |
| --- | --- | --- | --- | --- | --- | --- |
| `r1` | FRR | `lo` | `10.255.0.1/32` | - | - | Router ID / Loopback |
| `r1` | FRR | `eth1` | `10.0.0.0/31` | `r2:eth1` | `10` | Primary path |
| `r1` | FRR | `eth2` | `10.0.0.2/31` | `r3:ether2` | `100` | Backup path |
| `r1` | FRR | `eth3` | Trunk `10,20,30` | `sw1:ether2` | - | Router-on-a-stick trunk |
| `r1` | FRR | `eth3.10` | `10.1.1.1/24` | VLAN 10 (`users`) | - | Routed VLAN gateway (passive) |
| `r1` | FRR | `eth3.20` | `10.1.20.1/24` | VLAN 20 (`servers`) | - | Routed VLAN gateway (passive) |
| `r1` | FRR | `eth3.30` | `10.1.30.1/24` | VLAN 30 (`isolated`) | - | Isolated VLAN gateway |
| `r2` | FRR | `lo` | `10.255.0.2/32` | - | - | Router ID / Loopback |
| `r2` | FRR | `eth1` | `10.0.0.1/31` | `r1:eth1` | `10` | Primary path |
| `r2` | FRR | `eth2` | `10.0.0.4/31` | `r4:eth1` | `10` | Primary path |
| `r3` | RouterOS | `lo` (`loopback0`) | `10.255.0.3/32` | - | - | Router ID / Loopback |
| `r3` | RouterOS | `ether2` | `10.0.0.3/31` | `r1:eth2` | `100` | Backup path |
| `r3` | RouterOS | `ether3` | `10.0.0.6/31` | `r4:eth2` | `100` | Backup path |
| `r4` | FRR | `lo` | `10.255.0.4/32` | - | - | Router ID / Loopback |
| `r4` | FRR | `eth1` | `10.0.0.5/31` | `r2:eth2` | `10` | Primary path |
| `r4` | FRR | `eth2` | `10.0.0.7/31` | `r3:ether3` | `100` | Backup path |
| `r4` | FRR | `eth3` | `10.1.4.1/24` | `h2:eth1` | - | LAN gateway (passive) |
| `sw1` | RouterOS | `ether2` | Trunk `10,20,30` | `r1:eth3` | - | Bridge `bridge0` uplink trunk |
| `sw1` | RouterOS | `ether3` | Access VLAN `10` | `h1:eth1` | - | `users` access port |
| `sw1` | RouterOS | `ether4` | Access VLAN `10` | `h3:eth1` | - | `users` access port |
| `sw1` | RouterOS | `ether5` | Access VLAN `20` | `h4:eth1` | - | `servers` access port |
| `sw1` | RouterOS | `ether6` | Access VLAN `30` | `h5:eth1` | - | `isolated` access port |
| `sw1` | RouterOS | `ether7` | Trunk `10,20,30` | `ap1:eth1` | - | AP uplink trunk |
| `ap1` | OpenWrt | `eth1.10` / `br-vlan10` | `10.1.1.2/24` | `Corp-Users` (VLAN 10) | - | AP management and user bridge |
| `ap1` | OpenWrt | `eth1.20` / `br-vlan20` | `10.1.20.2/24` | VLAN 20 | - | AP servers bridge |
| `ap1` | OpenWrt | `eth1.30` / `br-vlan30` | `10.1.30.2/24` | `Corp-Guest` (VLAN 30, isolated) | - | AP guest bridge |
| `h1` | Linux | `eth1` | `10.1.1.10/24` | `sw1:ether3` | - | VLAN 10 host (gw `10.1.1.1`) |
| `h3` | Linux | `eth1` | `10.1.1.11/24` | `sw1:ether4` | - | VLAN 10 host (gw `10.1.1.1`) |
| `h4` | Linux | `eth1` | `10.1.20.10/24` | `sw1:ether5` | - | VLAN 20 host (gw `10.1.20.1`) |
| `h5` | Linux | `eth1` | `10.1.30.10/24` | `sw1:ether6` | - | VLAN 30 host (gw `10.1.30.1`) |
| `h2` | Linux | `eth1` | `10.1.4.10/24` | `r4:eth3` | - | Host (default gw `10.1.4.1`) |

## How It Works

1. **Topology**: `topology/topology.clab.yml` defines three FRR 10.7.1 router containers (`r1`, `r2`, `r4`), one MikroTik RouterOS 7.18.2 CHR VM via `vrnetlab` (`r3`, `kind: mikrotik_ros`), and two `network-multitool` host containers (`h1`, `h2`).
2. **Configuration as data**: Per-router `platform`, interfaces, `/31` point-to-point addresses, loopbacks, and OSPF costs live in `inventory/host_vars/*.yml`. Ansible renders `templates/frr.conf.j2` for FRR nodes and `templates/routeros.rsc.j2` for RouterOS nodes from the same data.
3. **Live state and tests**: `netlab` selects the `FrrDriver` (`docker exec vtysh`) or `RouterOSDriver` (`librouteros` over the RouterOS API, with optional API-SSL) from each router's `platform`. `pytest` runs the same verification suite across both platforms.
4. **CI**: GitHub Actions runs on every push and pull request to `main` on `ubuntu-latest`: `build-chr` builds and caches the `vrnetlab` RouterOS 7.18.2 CHR image, `lab-ci` runs the mixed FRR/RouterOS lab and UI checks, and `device-ci` exercises the device stage end-to-end against a standalone CHR reached only by management IP.

## Requirements

- Linux host (or WSL2 on Windows) with Docker Engine
- `containerlab`
- `uv`
- `make`

## Quick Start

```bash
uv sync --frozen
uv run ansible-galaxy collection install -r requirements.yml
make lint
make up
make deploy
make test
make down
```

Or run the full lifecycle in one command:

```bash
make up deploy test down
```

## Switching and VLANs

Layer 2 intent is defined in `inventory/host_vars/sw1.yml` (`role: switch`, `vlans`, `access` ports with `access_vlan`, and `trunk` ports with `allowed_vlans`), paired with router-on-a-stick 802.1Q subinterfaces on `r1` (`eth3.10`, `eth3.20`, `eth3.30` in `inventory/host_vars/r1.yml`):

- **Primary switch platform**: MikroTik RouterOS CHR (`bridge0` with `vlan-filtering=yes`) configured idempotently via `netlab.routeros_deploy` and `templates/routeros.rsc.j2`. Arista cEOS is skipped because pulling its container image requires an Arista account; Nokia SR Linux is skipped to keep CI image cache and runtime focused on the already-cached CHR image.
- **Routed vs. isolated VLANs**: VLAN 10 (`users`) and VLAN 20 (`servers`) are advertised into OSPF as passive subinterfaces on `r1` and route between each other and `h2`. VLAN 30 (`isolated`) has an `r1` gateway (`10.1.30.1/24`) for local reachability but is omitted from OSPF and blocked from forwarding by Linux `ip rule` `prohibit` policies on `r1`.
- **Device stage**: `make plan`, `make apply` (with pre-apply backup and automatic rollback), and `make verify` work identically for switches via `inventory/hosts.yml` or a device inventory.

## Firewall Policy

Vendor-neutral firewall intent lives in `inventory/firewall.yml`:

- **Zones and admin hosts**: `zones` map logical names (`users`, `servers`, `isolated`, `remote`, `core`, `mgmt`) to router interfaces and subnets; `admin_hosts` and `management_ports` define allowed management sources (`172.20.20.1/32`, `172.17.0.1/32` on TCP `22`, `8728`, `8729`).
- **Ordered rules and default policy**: `rules` are evaluated top-down (`chain`, `src_zone`, `dst_zone`, `protocol`, `port`, `action`), with `default_policy` set to `drop` on `input` and `forward` and `established_related: true` for stateful return traffic.
- **Rendered targets**: `netlab.firewall` renders `table inet netlab` (`nftables`) for FRR/Linux routers (`r1`, `r2`, `r4`) and ordered `/ip firewall filter` rules via `netlab.routeros_deploy` for MikroTik RouterOS (`r3`). `make plan` prints per-rule diffs for both targets, and `make apply` backups/rollbacks include `/ip firewall filter`.
- **Live verification (`tests/test_firewall.py`)**: `h4` in the `servers` VLAN (`10.1.20.10`) listens on `80/tcp` and `22/tcp`. Tests open real TCP/UDP sockets to prove `users` (`h1`, `h3`) reach `h4:80/tcp` with return traffic, `users` to `h4:22/tcp` times out (distinguished from `ConnectionRefusedError` on a closed port), unlisted ports and unsolicited `h4 -> h1` connections time out under default deny, and non-admin hosts are blocked from router management ports.
- **Lockout protection**: `validate_no_lockout` checks ordered `input` rules before `make apply` or `netlab.routeros_deploy apply` touches a device and refuses any change that would block `admin_hosts` on `management_ports`. CI verifies this with a negative lockout test against RouterOS CHR.

## Wireless (Access Points)

Vendor-neutral wireless intent lives in `inventory/host_vars/ap1.yml` (`role: ap`):

- **Intent schema**: `country`, `radios` (`name`, `band`, `channel`, `htmode`), `vlans` (`id`, `name`, `bridge`, `address`), and `ssids` (`name`, `vlan_id`, `security`, `passphrase_env`, `radios`, `guest_isolation`).
- **Secrets and redaction**: Passphrases are read at apply time from environment variables (`NETLAB_WIFI_CORP_PSK`, `NETLAB_WIFI_GUEST_PSK`) or Ansible Vault and are never committed. Rendered artifacts under `.build/`, `make plan` output, and deploy logs replace passphrases with `***REDACTED***`.
- **Platforms**:
  - **OpenWrt (`uci`)**: `ap1` runs `openwrt/rootfs:x86_64-23.05.5` in containerlab on `sw1:ether7` (trunk `10,20,30`). `netlab.wireless` renders `/etc/config/network` and `/etc/config/wireless`, validates syntax with `uci show`, and bridges `eth1.<vlan>` into `br-vlan<vlan>` idempotently.
  - **MikroTik RouterOS 7 (`/interface wifi`)**: `netlab.wireless` renders `/interface wifi channel`, `security`, `datapath`, and `configuration` stanzas from the same intent, probes `/interface/wifi/security` on RouterOS, and falls back to schema/lint validation when a CHR image lacks the `wifi` menus.
- **Radio limitation**: Radio cannot be emulated in containers. In the lab and CI, wireless is verified at the configuration and wired-side level only (rendered UCI and `/interface wifi` config, idempotent apply, guest isolation flags, secret redaction, and wired-side reachability from VLAN hosts to AP bridges). Over-the-air association is verified only on real hardware.
- **Real-hardware over-the-air check**: `make verify` includes an optional OTA check (`tests/test_wireless.py::test_over_the_air_association`) that runs only when `NETLAB_OTA_CLIENT` and `NETLAB_OTA_SSID` are set against a real AP inventory; CI skips it with an explicit reason.

## Deploying to real routers

After verifying intent in the emulated lab, deploy the same `inventory/host_vars/*.yml` definitions to MikroTik RouterOS devices over their management IP:

1. Create an inventory file from `inventory/devices.example.yml`:

```yaml
all:
  children:
    routers:
      hosts:
        r3:
          ansible_host: 192.0.2.13
      vars:
        ansible_connection: ansible.netcommon.network_cli
        ansible_network_os: community.routeros.routeros
        ansible_user: "{{ lookup('env', 'ROUTEROS_USER') | default('admin', true) }}"
        ansible_password: "{{ lookup('env', 'ROUTEROS_PASSWORD') }}"
        routeros_api_port: "{{ lookup('env', 'ROUTEROS_API_PORT') | default('8728', true) | int }}"
        routeros_api_ssl: "{{ (lookup('env', 'ROUTEROS_API_SSL') | default('false', true)) | bool }}"
```

2. Export credentials via environment variables (or Ansible Vault) without committing secrets:
   - `ROUTEROS_USER`: RouterOS username (defaults to `admin`).
   - `ROUTEROS_PASSWORD`: RouterOS password (CI uses throwaway `admin` credentials for the ephemeral CHR container).
   - `ROUTEROS_API_PORT`: RouterOS API port (defaults to `8728`, or `8729` when `ROUTEROS_API_SSL=true`).
   - `ROUTEROS_API_SSL`: Set `true` to connect over API-SSL.

3. Preview, apply, and verify:

```bash
make plan INVENTORY=devices.yml
make apply INVENTORY=devices.yml
make verify INVENTORY=devices.yml
```

- `make plan INVENTORY=<file>` compares the desired `netlab-managed` RouterOS state against the live device over the RouterOS API and prints a unified diff without modifying the router. It reports no changes on an already-configured device.
- `make apply INVENTORY=<file>` exports a full `/export terse` backup to `backups/<host>-<timestamp>.rsc` (gitignored), prints the restore command, applies changes idempotently, and runs `make verify INVENTORY=<file>`. If verification fails, it automatically rolls back the `netlab-managed` configuration to the pre-apply backup.
- `make verify INVENTORY=<file>` runs `pytest` against the devices in `<file>`.

The device path was verified against MikroTik RouterOS CHR (`7.18.2`) in CI and has not been run against physical hardware.

## Dashboard

The repository includes a FastAPI backend (`netlab.dashboard`) and a React/TypeScript web UI (`web/`) served as static files from the same process. It exposes lab topology state, OSPF neighbors, routing tables, link toggles, background `make` and `pytest` jobs with live WebSocket log streaming, and automated OSPF failover convergence measurements backed by SQLite. Convergence time depends on recent topology changes: CI runs measured `129.49 ms` on a freshly converged lab and `5422.41 ms` immediately after the failover test suite, on the same `r1-eth1--r2-eth1` link.

![netlab-as-code dashboard topology view](docs/dashboard.png)

Pages:

- **Topology**: Live Cytoscape graph of `r1`-`r4`, `sw1`, and `h1`-`h5` updated via `WS /ws/state` with node role/platform badges and port VLAN edge labels. Selecting a router shows interfaces and OSPF neighbors; selecting `sw1` shows bridge VLANs and port memberships; selecting a router-to-router link lets you toggle its state.
- **Routing**: Router selector showing live OSPF neighbor adjacencies and the routing table, plus a switch VLAN and MAC table view (`GET /api/switches/{name}/vlans` and `GET /api/switches/{name}/mac-table`).
- **Policy**: Displays the default policy, `admin_hosts`, ordered firewall rules, and the latest per-rule test result and observed outcome (`GET /api/policy`).
- **Tests**: Runs `pytest` on `tests/test_routing.py`, `tests/test_switching.py`, and `tests/test_firewall.py`, streams live output over `WS /ws/jobs/{id}`, shows per-test pass/fail results, and lists persisted run history.
- **Control**: Runs `make up`, `make deploy`, and `make down` with live job output and conflict protection when another lab operation is active.
- **Chaos**: Measures OSPF failover convergence time for a link on the active `h1` to `h2` path, compares old and new paths, displays live link state changes, and records run history.

Build the UI if needed and start the server on `127.0.0.1:8080`:

```bash
make dashboard
```

Because the service executes Docker, `containerlab`, and `ip link` commands against the host lab, it binds exclusively to `127.0.0.1`. See [docs/api.md](docs/api.md) for the complete HTTP and WebSocket API contract.

## What Each Test Proves

- `test_ospf_adjacencies_full`: Derives every expected OSPF neighbor pair from `inventory/host_vars/*.yml` and verifies each adjacency reaches `Full`.
- `test_routing_table_reachability`: Verifies every router holds selected routes to all other router loopbacks and both edge LAN prefixes (`10.1.1.0/24` and `10.1.4.0/24`).
- `test_h1_pings_h2`: Confirms end-to-end ICMP reachability from `h1` (`10.1.1.10`) to `h2` (`10.1.4.10`).
- `test_primary_path_via_r2`: Confirms `r1` selects `10.0.0.1` (`r2`) as the next hop for `10.1.4.0/24` and `traceroute` from `h1` traverses `r2` rather than `r3`.
- `test_failover_via_r3`: Brings `r1:eth1` down, verifies `r1` reconverges to `10.0.0.3` (`r3`) and `h1` still reaches `h2`, then restores `r1:eth1` in fixture teardown and waits for `r1-r2` to return to `Full`.
- `test_switch_vlan_membership`: Queries `sw1` over the RouterOS API (`/interface/bridge/vlan`) and verifies VLANs 10, 20, and 30 match the tagged trunk and untagged access ports in `inventory/host_vars/sw1.yml`.
- `test_host_vlan_gateways`: Confirms `h1`, `h3`, `h4`, and `h5` each reach their respective VLAN gateway on `r1` (`10.1.1.1`, `10.1.20.1`, `10.1.30.1`).
- `test_same_vlan_reachability_and_mac_table`: Confirms `h1` reaches `h3` within VLAN 10 and `sw1` learns dynamic MAC entries on VLAN 10 in `/interface/bridge/host`.
- `test_routed_inter_vlan_reachability`: Confirms `h1` (VLAN 10) reaches `h4` (VLAN 20) via `10.1.1.1` and `h4` reaches `h2` across OSPF.
- `test_isolated_vlan_blocked`: Confirms `h5` (VLAN 30) reaches its gateway `10.1.30.1` but is blocked from reaching `h1`, `h4`, and `h2` (and vice versa).
- **CI negative VLAN test**: In `lab-ci`, `sw1` port `ether4` (`h3`) is deliberately moved to VLAN 20, deployed, and verified to fail `test_same_vlan_reachability_and_mac_table` before restoring `sw1.yml` and re-verifying.

## Repository Layout

```text
.
├── .github/workflows/ci.yml
├── inventory/
│   ├── host_vars/
│   │   ├── r1.yml
│   │   ├── r2.yml
│   │   ├── r3.yml
│   │   └── r4.yml
│   └── hosts.yml
├── netlab/
│   ├── __init__.py
│   ├── docker.py
│   ├── inventory.py
│   ├── models.py
│   └── state.py
├── playbooks/
│   └── deploy.yml
├── templates/
│   └── frr.conf.j2
├── tests/
│   ├── conftest.py
│   └── test_routing.py
├── topology/
│   ├── daemons
│   └── topology.clab.yml
├── LICENSE
├── Makefile
├── pyproject.toml
├── requirements.yml
└── uv.lock
```

## License

MIT License. Copyright (c) 2026 M. Akhdan Ramadhan.
