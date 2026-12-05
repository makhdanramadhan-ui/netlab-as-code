# netlab-as-code

[![CI](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml/badge.svg)](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml)

![netlab-as-code Topology layout save and reset demo](docs/demo.gif)

`netlab-as-code` defines multi-vendor routed, switched, firewall, and wireless networks as versioned YAML intent, then validates and deploys them in two stages:

1. **Lab stage**: Render configurations and run live routing, switching, firewall, failover, and expectation tests in an emulated Containerlab topology (FRRouting, MikroTik RouterOS CHR, OpenWrt, and Linux hosts).
2. **Device stage**: Preview (`make plan`), apply with pre-change backup and automatic rollback (`make apply`), and verify (`make verify`) the same YAML intent against real devices over their management IP.

## Getting Started

**Requirements:** Linux or WSL2 with Docker and [containerlab](https://containerlab.dev/); KVM enabled for MikroTik RouterOS CHR nodes; Python 3.11+ with `uv` and Node.js 20+.

1. Clone the repository and start the web dashboard:
   ```bash
   git clone https://github.com/makhdanramadhan-ui/netlab-as-code.git
   cd netlab-as-code
   make dashboard
   ```
2. Open `http://127.0.0.1:8080` in your browser.
3. On the **Labs** screen, pick an **Example** lab (`sample` or `branch`) and click **Start**, import a Packet Tracer `.pkt` file or Cisco running-configs, or create a new lab from the template.

![netlab Welcome and Labs screen](docs/welcome-labs.png)

## Features

- **Multi-vendor routing and switching**: OSPF area 0, `/31` point-to-point links, router-on-a-stick 802.1Q subinterfaces, and VLAN bridge access/trunk ports across FRRouting, MikroTik RouterOS, and Cisco IOS / IOS XE rendering.
- **BFD-assisted OSPF failover and fast SPF timers**: Optional per-interface BFD intent (100 ms receive/transmit, multiplier 3 by default) renders for FRR, RouterOS 7, and Cisco IOS (sample and branch enable it on FRR-to-FRR links); BFD speeds up detection of silent failures where a peer remains alive on the wire without forwarding, while link-down cuts are detected immediately by carrier loss. Vendor-neutral OSPF `spf_throttle` (`0 / 50 / 500 ms`) and LSA timers (`500 ms` throttle, `100 ms` min-arrival) render for FRR and Cisco IOS for consistent sub-second convergence.
- **Zone-based firewall with lockout guard**: Vendor-neutral `firewall.yml` rules render to `nftables` (`FRR`), `/ip firewall filter` (`RouterOS`), and extended IP ACLs (`Cisco IOS`), with pre-apply lockout validation (`validate_no_lockout`) for `admin_hosts`.
- **Wireless configuration as code**: Vendor-neutral AP intent (`radios`, `vlans`, `ssids`, guest isolation, and redacted PSKs) renders to OpenWrt UCI and RouterOS `/interface wifi`.
- **Safe device deployment**: `make plan`, `make apply` (with backup and automatic rollback on verification failure), and `make verify` for MikroTik RouterOS (API/API-SSL) and Cisco IOS (SSH/`netmiko`).
- **User-defined labs and declarative expectations**: Self-contained `labs/<name>/` directories scaffolded with `make new-lab` and validated by Pydantic-checked `expectations.yml` (`reachability`, `paths`, `failover`, `vlans`).
- **Packet Tracer and Cisco config import**: `make import-pkt` and `make import-config` convert `.pkt` files or Cisco `show running-config` directories into runnable `labs/<name>/` topologies with `IMPORT_REPORT.md`.
- **Web dashboard**: FastAPI + React/Cytoscape UI (`make dashboard`) with Topology, Routing, Policy, Tests (with expectations), Control, and Chaos (selectable source/destination host failover measurement).

## Verification Scope

| Platform / Feature | How Verified | Honest Limits |
| --- | --- | --- |
| **FRR routing, OSPF, VLANs, `nftables`** | Live in CI (`lab-ci`, `branch-ci`) via Containerlab + `pytest` | Emulated containers (`FRR 10.7.1`); no physical FRR/Linux router tested |
| **OSPF BFD** | Live in CI (`branch-ci`): BFD sessions reach Up on FRR-to-FRR links; Cisco config is golden-file tested | RouterOS 7.18.2 CHR accepted BFD configuration but formed no sessions, so sample and branch do not enable BFD on RouterOS links; RouterOS 7 `/routing/ospf/instance` does not expose SPF throttle or LSA arrival timer knobs |
| **MikroTik RouterOS (routing, `bridge0` VLANs, firewall)** | Live in CI (`lab-ci`, `branch-ci`, `device-ci`) against RouterOS `7.18.2` CHR | CHR stand-in in Docker (`vrnetlab`); no physical MikroTik hardware tested |
| **RouterOS device stage (`plan` / `apply` / `verify` / rollback)** | Live in CI (`device-ci`) against standalone CHR over management IP | Verified against CHR `7.18.2`, not physical hardware |
| **Lockout guard (`validate_no_lockout`)** | Unit tests + live negative test in CI against RouterOS CHR | Not tested against physical hardware or Cisco IOS |
| **Wireless (OpenWrt UCI & RouterOS `/interface wifi`)** | Live UCI apply + wired VLAN reachability (`ap1` in `lab-ci`); RouterOS schema/lint check | Radio and OTA association are not emulated in containers; OTA test runs only with real AP env vars |
| **Cisco IOS / IOS XE (routing, switching, ACLs, SSH/rollback)** | Golden-file config tests, `ntc-templates` TextFSM parser fixtures, mocked SSH driver tests, `ansible-lint` | Not live-tested in CI or on physical/licensed Cisco hardware |
| **User-defined labs (`sample`, `branch`, `new-lab`)** | `sample` (`lab-ci`) and `branch` (`branch-ci`) run live in CI; `expectations.yml` negative checks | Custom topologies require `frr`, `routeros`, or `openwrt` platforms |
| **Import (`.pkt` and Cisco running-configs)** | Live in CI (`import-ci`): imports sample `.pkt` and Cisco configs, deploys, and runs `pytest` | Imported Cisco devices run as FRR or RouterOS containers, not Cisco IOS images |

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

1. **Topology**: `labs/sample/topology.clab.yml` defines three FRR 10.7.1 router containers (`r1`, `r2`, `r4`), two MikroTik RouterOS 7.18.2 CHR VMs via `vrnetlab` (`r3` router and `sw1` switch), one OpenWrt 23.05.5 AP container (`ap1`), and five `network-multitool` host containers (`h1`-`h5`).
2. **Configuration as data**: Per-device `platform`, interfaces, `/31` point-to-point addresses, loopbacks, VLANs, wireless settings, and OSPF costs live in `labs/<name>/host_vars/*.yml`. Ansible renders `templates/frr.conf.j2` for FRR, `templates/routeros.rsc.j2` (and `netlab.routeros_deploy`) for RouterOS, `netlab.wireless` for OpenWrt/RouterOS APs, and `templates/cisco_ios.cfg.j2` for Cisco IOS.
3. **Live state and tests**: `netlab` selects `FrrDriver` (`docker exec vtysh`), `RouterOSDriver` (`librouteros` over the RouterOS API, with optional API-SSL), or `CiscoIosDriver` (`netmiko` + `ntc-templates` over SSH) from each device's `platform`. `pytest` runs generic routing/switching/firewall/wireless checks plus parametrized tests generated from `labs/<name>/expectations.yml`.
4. **CI**: GitHub Actions runs on every push and pull request to `main` on `ubuntu-latest`: `build-chr` builds and caches the `vrnetlab` RouterOS 7.18.2 CHR image, `lab-ci` and `branch-ci` run the `sample` and `branch` topologies live (including negative VLAN and expectation checks), `device-ci` exercises the device stage end-to-end against a standalone CHR reached only by management IP, and `import-ci` tests `.pkt` and Cisco running-config imports live in Containerlab.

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

Layer 2 intent is defined in `labs/sample/host_vars/sw1.yml` (`role: switch`, `vlans`, `access` ports with `access_vlan`, and `trunk` ports with `allowed_vlans`), paired with router-on-a-stick 802.1Q subinterfaces on `r1` (`eth3.10`, `eth3.20`, `eth3.30` in `labs/sample/host_vars/r1.yml`):

- **Primary switch platform**: MikroTik RouterOS CHR (`bridge0` with `vlan-filtering=yes`) configured idempotently via `netlab.routeros_deploy` and `templates/routeros.rsc.j2`. Arista cEOS is skipped because pulling its container image requires an Arista account; Nokia SR Linux is skipped to keep CI image cache and runtime focused on the already-cached CHR image.
- **Routed vs. isolated VLANs**: VLAN 10 (`users`) and VLAN 20 (`servers`) are advertised into OSPF as passive subinterfaces on `r1` and route between each other and `h2`. VLAN 30 (`isolated`) has an `r1` gateway (`10.1.30.1/24`) for local reachability but is omitted from OSPF and blocked from forwarding by Linux `ip rule` `prohibit` policies on `r1`.
- **Device stage**: `make plan`, `make apply` (with pre-apply backup and automatic rollback), and `make verify` work identically for switches via `labs/sample/hosts.yml` or a device inventory.

## Firewall Policy

Vendor-neutral firewall intent lives in `labs/sample/firewall.yml`:

- **Zones and admin hosts**: `zones` map logical names (`users`, `servers`, `isolated`, `remote`, `core`, `mgmt`) to router interfaces and subnets; `admin_hosts` and `management_ports` define allowed management sources (`172.20.20.1/32`, `172.17.0.1/32` on TCP `22`, `8728`, `8729`).
- **Ordered rules and default policy**: `rules` are evaluated top-down (`chain`, `src_zone`, `dst_zone`, `protocol`, `port`, `action`), with `default_policy` set to `drop` on `input` and `forward` and `established_related: true` for stateful return traffic.
- **Rendered targets**: `netlab.firewall` renders `table inet netlab` (`nftables`) for FRR/Linux routers (`r1`, `r2`, `r4`) and ordered `/ip firewall filter` rules via `netlab.routeros_deploy` for MikroTik RouterOS (`r3`). `make plan` prints per-rule diffs for both targets, and `make apply` backups/rollbacks include `/ip firewall filter`.
- **Live verification (`tests/test_expectations.py` and `tests/test_firewall.py`)**: `h4` in the `servers` VLAN (`10.1.20.10`) listens on `80/tcp` and `22/tcp`. Parametrized expectation tests verify `users` (`h1`, `h3`) reach `h4:80/tcp`, `users` to `h4:22/tcp` is denied, unlisted ports and unsolicited `h4 -> h1` connections are blocked under default deny, and non-admin hosts are blocked from router management ports.
- **Lockout protection**: `validate_no_lockout` checks ordered `input` rules before `make apply` or `netlab.routeros_deploy apply` touches a device and refuses any change that would block `admin_hosts` on `management_ports`. CI verifies this with a negative lockout test against RouterOS CHR.

## Wireless (Access Points)

Vendor-neutral wireless intent lives in `labs/sample/host_vars/ap1.yml` (`role: ap`):

- **Intent schema**: `country`, `radios` (`name`, `band`, `channel`, `htmode`), `vlans` (`id`, `name`, `bridge`, `address`), and `ssids` (`name`, `vlan_id`, `security`, `passphrase_env`, `radios`, `guest_isolation`).
- **Secrets and redaction**: Passphrases are read at apply time from environment variables (`NETLAB_WIFI_CORP_PSK`, `NETLAB_WIFI_GUEST_PSK`) or Ansible Vault and are never committed. Rendered artifacts under `.build/`, `make plan` output, and deploy logs replace passphrases with `***REDACTED***`.
- **Platforms**:
  - **OpenWrt (`uci`)**: `ap1` runs `openwrt/rootfs:x86_64-23.05.5` in containerlab on `sw1:ether7` (trunk `10,20,30`). `netlab.wireless` renders `/etc/config/network` and `/etc/config/wireless`, validates syntax with `uci show`, and bridges `eth1.<vlan>` into `br-vlan<vlan>` idempotently.
  - **MikroTik RouterOS 7 (`/interface wifi`)**: `netlab.wireless` renders `/interface wifi channel`, `security`, `datapath`, and `configuration` stanzas from the same intent, probes `/interface/wifi/security` on RouterOS, and falls back to schema/lint validation when a CHR image lacks the `wifi` menus.
- **Radio limitation**: Radio cannot be emulated in containers. In the lab and CI, wireless is verified at the configuration and wired-side level only (rendered UCI and `/interface wifi` config, idempotent apply, guest isolation flags, secret redaction, and wired-side reachability from VLAN hosts to AP bridges). Over-the-air association is verified only on real hardware.
- **Real-hardware over-the-air check**: `make verify` includes an optional OTA check (`tests/test_wireless.py::test_over_the_air_association`) that runs only when `NETLAB_OTA_CLIENT` and `NETLAB_OTA_SSID` are set against a real AP inventory; CI skips it with an explicit reason.

## Deploying to real routers

After verifying intent in the emulated lab, deploy the same `labs/sample/host_vars/*.yml` definitions to MikroTik RouterOS devices over their management IP:

1. Create an inventory file from `inventory/devices.example.yml`:

```yaml
all:
  vars:
    netlab_lab: sample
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
- `all.vars.netlab_lab` in the inventory selects which `labs/<name>/` directory supplies `host_vars` and `firewall.yml` (pass `LAB=<name>` to override; external inventories without `netlab_lab` or `LAB=` fail with an error rather than defaulting to `sample`).

The device path was verified against MikroTik RouterOS CHR (`7.18.2`) in CI and has not been run against physical hardware.

## Cisco IOS / IOS XE support

Hosts with `platform: cisco_ios` use the same `labs/<name>/host_vars/` and `firewall.yml` intent as FRR and RouterOS:

- **Generated configuration** ([`templates/cisco_ios.cfg.j2`](templates/cisco_ios.cfg.j2) via `netlab.cisco_deploy`):
  - **Routing**: `Loopback0`, physical interface IPv4 addresses, `ip ospf network point-to-point`, `ip ospf cost`, dot1Q subinterfaces, and `router ospf 1` (`router-id`, `passive-interface`, `network ... area 0`).
  - **Switching**: `vlan <id>` definitions, `switchport mode access` with `switchport access vlan`, and `switchport mode trunk` (`802.1Q` encapsulation, allowed VLAN list).
  - **Firewall**: extended IP ACLs (`NETLAB_MGMT_IN` and `NETLAB_FWD_<iface>`) with `ip access-group ... in` generated from `firewall.yml` via `netlab.firewall.render_cisco_acls`.
- **Deploying to real Cisco devices**:
  1. Set credentials in environment variables (`CISCO_IOS_USER`, `CISCO_IOS_PASSWORD`, and optional `CISCO_IOS_ENABLE_SECRET` / `CISCO_IOS_SSH_PORT`) and define the host under `ansible_connection: ansible.netcommon.network_cli` with `ansible_network_os: cisco.ios.ios` (see [`inventory/devices.example.yml`](inventory/devices.example.yml)).
  2. Run `make plan INVENTORY=<file>` (`cisco.ios.ios_config` in check mode with diff), `make apply INVENTORY=<file>` (saves `show running-config` to `backups/<host>-<timestamp>.cfg` and `flash:netlab-backup.cfg`, applies idempotently, and rolls back via `configure replace flash:netlab-backup.cfg force` if verification fails), and `make verify INVENTORY=<file>` (`netlab.drivers.cisco_ios.CiscoIosDriver` over SSH via `netmiko` + `ntc-templates`).
- **Verification scope**: Covered by golden-file tests, `ntc-templates` parser fixtures, mocked SSH driver/rollback tests, and `ansible-lint` in CI; live SSH `plan`, `apply`, `verify`, and `configure replace` rollback are not run in public CI (see [Verification Scope](#verification-scope)).
- **Optional local live lab**:
  - [`labs/cisco-local/`](labs/cisco-local/) defines a 4-router topology with `r3` on `kind: cisco_iol` (skipped by CI).
  - [Cisco Modeling Labs - Free](https://developer.cisco.com/docs/modeling-labs/) ([sign-up](https://mkto.cisco.com/cml-free.html)) is a legal no-cost option (up to 5 active nodes) that includes IOL and IOSv reference platforms. Per Cisco's CML documentation, images bundled with CML or its refplat ISO are licensed only for use within Cisco Modeling Labs and must not be extracted for external use without a separate license; either point `inventory` at a node's management IP inside CML or supply a separately licensed image for containerlab (`cisco_iol` / `cisco_c8000v`).

## Dashboard

The repository includes a FastAPI backend (`netlab.dashboard`) and a React/TypeScript web UI (`web/`) served as static files from the same process. It exposes lab topology state, OSPF neighbors, routing tables, link toggles, background `make` and `pytest` jobs with live WebSocket log streaming, and automated OSPF failover convergence measurements backed by SQLite. With `spf_throttle` (`0 / 50 / 500 ms`) and LSA timers (`500 ms` throttle, `100 ms` min-arrival) enabled, CI runs measured `184.00 ms` on a freshly converged lab and `131.49 ms` immediately after the failover test suite on `r1-eth1--r2-eth1`.

![netlab-as-code dashboard topology view](docs/dashboard.png)

Pages:

- **Topology**: Live Cytoscape graph of `r1`-`r4`, `sw1`, `ap1`, and `h1`-`h5` updated via `WS /ws/state` with node role/platform badges, port VLAN edge labels, and a Wireless Access Points summary. Dragging nodes persists their coordinates to `labs/<name>/expectations.yml` (`PUT /api/labs/{name}/positions`), and **Reset layout** clears saved positions (`DELETE /api/labs/{name}/positions`) to return to automatic layout. Selecting a router shows interfaces and OSPF neighbors; selecting `sw1` shows bridge VLANs and port memberships; selecting a router-to-router link lets you toggle its state.
- **Routing**: Router selector showing live OSPF neighbor adjacencies and the routing table, plus a switch VLAN and MAC table view (`GET /api/switches/{name}/vlans` and `GET /api/switches/{name}/mac-table`).
- **Policy**: Displays the default policy, `admin_hosts`, ordered firewall rules, and the latest per-rule test result and observed outcome (`GET /api/policy`).
- **Tests**: Runs `pytest` on `tests/test_routing.py`, `tests/test_switching.py`, `tests/test_firewall.py`, `tests/test_wireless.py`, and `tests/test_expectations.py`, streams live output over `WS /ws/jobs/{id}`, shows per-test pass/fail results, and lists persisted run history.
- **Control**: Runs `make up`, `make deploy`, and `make down` with live job output and conflict protection when another lab operation is active.
- **Chaos**: Measures OSPF failover convergence time for a link on the active path between selectable source and destination hosts, compares old and new paths, displays live link state changes, and records run history.

Build the UI if needed and start the server on `127.0.0.1:8080` (override with `PORT=<n>` or `NETLAB_PORT` / `NETLAB_HOST`):

```bash
make dashboard
make dashboard PORT=8081
```

Because the service executes Docker, `containerlab`, and `ip link` commands against the host lab, it binds exclusively to `127.0.0.1`. See [docs/api.md](docs/api.md) for the complete HTTP and WebSocket API contract.

## Build your own topology

Topologies are self-contained directories under `labs/<name>/` (`sample` is the default, and `branch` is a hub-and-spoke example with a core FRR router, three branch routers including RouterOS `br3`, and three branch hosts).

### Directory layout

```text
labs/<name>/
├── topology.clab.yml    # Containerlab nodes and links (optional labels.position / labels.netlab_x, netlab_y)
├── daemons              # FRR daemons file mounted into FRR containers
├── hosts.yml            # Ansible inventory with container_prefix: clab-<name>
├── host_vars/           # Per-device YAML (routers, switches, APs)
├── firewall.yml         # Zone-based firewall rules
└── expectations.yml     # Declarative reachability, path, failover, and VLAN checks
```

### Scaffold a new lab

```bash
make new-lab NAME=mylab
```

This creates `labs/mylab/` with two FRR routers (`r1`, `r2`), two hosts (`h1`, `h2`), a safe firewall policy, and starter expectations. Edit the generated files to match your topology.

### Expectations format

`labs/<name>/expectations.yml` is validated with Pydantic on load and generates parametrized pytest cases (`reach[...]`, `path[...]`, `failover[...]`, `vlan[...]`):

```yaml
hosts:
  h1: 10.1.1.10/24
  h2: 10.1.2.10/24

positions:               # Optional Cytoscape coordinates; omit for automatic layout
  r1: {x: 200, y: 120}

reachability:
  - {src: h1, dst: h2, expect: allow, protocol: icmp}
  - {src: h1, dst: h2, expect: deny, protocol: tcp, port: 22}

paths:
  - src: h1
    dst: h2
    routers: [r1, r2]

failover:
  - src: h1
    dst: h2
    cut_link: r1-eth1--r2-eth1
    expected_path: [r1, r3, r2]
    max_convergence_s: 45.0

vlans:
  - {host: h1, switch: sw1, port: ether3, vlan_id: 10, gateway: 10.1.1.1}
```

### Run a lab

Pass `LAB=<name>` to any `make` target (`sample` is used when `LAB` is omitted):

```bash
make up LAB=branch
make deploy LAB=branch
make test LAB=branch
make dashboard LAB=branch
make down LAB=branch
```

### Current limits

- Supported `host_vars` platforms are `frr`, `routeros`, `openwrt`, and `cisco_ios`; Cisco configuration is rendered but not live-tested in CI. Hosts in `topology.clab.yml` are expected to provide `ping`, `nc`, and `traceroute` (as in `network-multitool`).
- External device inventories need `all.vars.netlab_lab` or an explicit `LAB=<name>` for `plan`, `apply`, and `verify`; they never silently select `sample`.
- FRR BFD requires `bfdd` enabled when its container starts. Changing `labs/<name>/daemons` does not activate BFD in running FRR containers; it takes effect on their next start.
- RouterOS 7.18.2 CHR accepted the BFD configuration but formed no sessions in CI; sample and branch enable BFD only between FRR peers.

## Import from Packet Tracer or Cisco configs

Convert an existing Packet Tracer `.pkt` file or a directory of Cisco IOS `show running-config` files into a runnable `labs/<name>/` directory:

```bash
make import-pkt FILE=path/to/lab.pkt NAME=my-pkt-lab
make import-config DIR=path/to/configs NAME=my-cfg-lab
```

Pass `ROUTER_PLATFORM=routeros` to map routers to MikroTik RouterOS instead of the default FRR (`frr`).

### What maps

- **Devices and platforms**: Cisco routers map to FRR containers by default (`ROUTER_PLATFORM=frr`) or RouterOS VMs (`ROUTER_PLATFORM=routeros`). Cisco switches map to the RouterOS switch role, and Packet Tracer PCs/servers map to `network-multitool` host containers with their configured IPv4 address and default gateway. Cisco IOS devices do not run as Cisco images in the generated lab; they run as FRR or RouterOS.
- **Interfaces and cabling**: Physical interface names (`GigabitEthernet0/0`, `FastEthernet0/1`, etc.) map deterministically to `eth1`, `eth2`, ... (FRR) or `ether2`, `ether3`, ... (RouterOS). `.pkt` cables map directly to `topology.clab.yml` links; `import-config` infers point-to-point links from matching IPv4 subnets.
- **Routing and switching**: Hostnames, IPv4 addresses, loopbacks, OSPF (`router-id`, `network ... area ...`, `passive-interface`, `ip ospf cost`, `ip ospf network`), static routes (`ip route`), VLANs, access/trunk switchports, and router-on-a-stick 802.1Q subinterfaces.
- **ACLs and expectations**: Expressible standard and extended ACL rules map to `labs/<name>/firewall.yml`. A starter `labs/<name>/expectations.yml` is generated with ICMP reachability between routed PC pairs and switch VLAN membership checks.

### Unsupported features and report

Unmapped features (such as EIGRP, BGP, HSRP, NAT, DHCP server pools, port-security, or unrecognized interface/global lines) are never dropped silently. The importer writes `labs/<name>/IMPORT_REPORT.md` listing the device-to-node mapping, the deterministic interface mapping table, any synthesized defaults (`router_id`, `loopback`), and every unsupported line per device, and exits non-zero only on unreadable or invalid input.

### Packet Tracer reader license boundary

`.pkt` reading uses the external `packet-tracer-pkt-format` CLI (`v3.1.1`, licensed under GPL-3.0-or-later). `netlab-as-code` is MIT-licensed and does not vendor or copy any `packet-tracer-pkt-format` source code; `pkt` is invoked solely as an optional external CLI tool (installed separately or run via `uv run --with`).

## What Each Test Proves

- `test_ospf_adjacencies_full`: Derives every expected OSPF neighbor pair from `labs/<name>/host_vars/*.yml` and verifies each adjacency reaches `Full`.
- `test_routing_table_reachability`: Verifies every router holds selected routes to all other router loopbacks and edge LAN prefixes.
- `test_switch_vlan_membership`: Queries switches over the RouterOS API (`/interface/bridge/vlan`) and verifies configured VLANs match tagged trunk and untagged access ports.
- `test_routeros_firewall_policy_rendered`: Connects to each RouterOS router API and verifies firewall rules render from `labs/<name>/firewall.yml`.
- `test_expectations.py` (`test_reachability`, `test_paths`, `test_failover`, `test_vlans`): Executes all declarative checks from `labs/<name>/expectations.yml`.
- **CI negative checks**: `lab-ci` verifies that moving `sw1:ether4` to VLAN 20 breaks `reach[h1->h3:allow]` and that flipping an allowed flow to `expect: deny` in `expectations.yml` fails `test_expectations.py`.

## Repository Layout

```text
.
├── .github/workflows/ci.yml
├── inventory/
│   └── devices.example.yml
├── labs/
│   ├── branch/
│   ├── cisco-local/
│   └── sample/
├── netlab/
│   ├── __init__.py
│   ├── cisco_deploy.py
│   ├── dashboard/
│   ├── docker.py
│   ├── drivers/
│   ├── expectations.py
│   ├── firewall.py
│   ├── importer.py
│   ├── inventory.py
│   ├── lab.py
│   ├── models.py
│   ├── routeros_deploy.py
│   ├── state.py
│   └── wireless.py
├── playbooks/
├── scripts/
├── templates/
├── tests/
├── LICENSE
├── Makefile
├── pyproject.toml
├── requirements.yml
└── uv.lock
```

## License

MIT License. Copyright (c) 2026 M. Akhdan Ramadhan.
