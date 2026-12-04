# netlab-as-code

[![CI](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml/badge.svg)](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml)

![netlab-as-code dashboard demo](docs/demo.gif)

`netlab-as-code` defines a routed network lab as versioned source code so that topology creation, router configuration, and routing verification execute reproducibly in two stages:

1. **Lab stage**: Build and verify configurations in an emulated containerlab topology running FRRouting (FRR) and MikroTik RouterOS CHR.
2. **Device stage**: Preview (`make plan`), apply (`make apply`), and verify (`make verify`) the same vendor-neutral YAML intent against real MikroTik RouterOS devices over their management IP.

## Topology

```mermaid
graph LR
    h1["h1 (10.1.1.10/24)"] ---|"eth1 - eth3"| r1["r1 FRR (10.255.0.1/32)"]
    r1 ---|"eth1 - eth1 (cost 10)"| r2["r2 FRR (10.255.0.2/32)"]
    r2 ---|"eth2 - eth1 (cost 10)"| r4["r4 FRR (10.255.0.4/32)"]
    r1 ---|"eth2 - ether2 (cost 100)"| r3["r3 RouterOS (10.255.0.3/32)"]
    r3 ---|"ether3 - eth2 (cost 100)"| r4
    r4 ---|"eth3 - eth1"| h2["h2 (10.1.4.10/24)"]
```

## Addressing

| Node | Platform | Interface | IPv4 Address | Peer | OSPF Cost | Role |
| --- | --- | --- | --- | --- | --- | --- |
| `r1` | FRR | `lo` | `10.255.0.1/32` | - | - | Router ID / Loopback |
| `r1` | FRR | `eth1` | `10.0.0.0/31` | `r2:eth1` | `10` | Primary path |
| `r1` | FRR | `eth2` | `10.0.0.2/31` | `r3:ether2` | `100` | Backup path |
| `r1` | FRR | `eth3` | `10.1.1.1/24` | `h1:eth1` | - | LAN gateway (passive) |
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
| `h1` | Linux | `eth1` | `10.1.1.10/24` | `r1:eth3` | - | Host (default gw `10.1.1.1`) |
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

- **Topology**: Live Cytoscape graph of `r1`-`r4`, `h1`, and `h2` updated via `WS /ws/state`. Selecting a router displays its interfaces, addresses, and OSPF neighbors; selecting a router-to-router link lets you take it down or bring it up.
- **Routing**: Router selector showing live OSPF neighbor adjacencies and the FRR routing table.
- **Tests**: Runs `pytest` on `tests/test_routing.py`, streams live output over `WS /ws/jobs/{id}`, shows per-test pass/fail results, and lists persisted run history.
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
