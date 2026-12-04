# netlab-as-code

[![CI](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml/badge.svg)](https://github.com/makhdanramadhan-ui/netlab-as-code/actions/workflows/ci.yml)

![netlab-as-code dashboard demo](docs/demo.gif)

`netlab-as-code` defines a routed network lab as versioned source code so that topology creation, router configuration, and routing verification execute reproducibly from a single command sequence. Manual router CLI changes drift from documented intent and are difficult to repeat across environments; storing per-router parameters in structured YAML, rendering FRRouting (FRR) configurations with Ansible and Jinja2, and validating live forwarding and failover behavior with `pytest` turns network changes into testable, repeatable builds.

## Topology

```mermaid
graph LR
    h1["h1 (10.1.1.10/24)"] ---|"eth1 - eth3"| r1["r1 (10.255.0.1/32)"]
    r1 ---|"eth1 - eth1 (cost 10)"| r2["r2 (10.255.0.2/32)"]
    r2 ---|"eth2 - eth1 (cost 10)"| r4["r4 (10.255.0.4/32)"]
    r1 ---|"eth2 - eth1 (cost 100)"| r3["r3 (10.255.0.3/32)"]
    r3 ---|"eth2 - eth2 (cost 100)"| r4
    r4 ---|"eth3 - eth1"| h2["h2 (10.1.4.10/24)"]
```

## Addressing

| Node | Interface | IPv4 Address | Peer | OSPF Cost | Role |
| --- | --- | --- | --- | --- | --- |
| `r1` | `lo` | `10.255.0.1/32` | - | - | Router ID / Loopback |
| `r1` | `eth1` | `10.0.0.0/31` | `r2:eth1` | `10` | Primary path |
| `r1` | `eth2` | `10.0.0.2/31` | `r3:eth1` | `100` | Backup path |
| `r1` | `eth3` | `10.1.1.1/24` | `h1:eth1` | - | LAN gateway (passive) |
| `r2` | `lo` | `10.255.0.2/32` | - | - | Router ID / Loopback |
| `r2` | `eth1` | `10.0.0.1/31` | `r1:eth1` | `10` | Primary path |
| `r2` | `eth2` | `10.0.0.4/31` | `r4:eth1` | `10` | Primary path |
| `r3` | `lo` | `10.255.0.3/32` | - | - | Router ID / Loopback |
| `r3` | `eth1` | `10.0.0.3/31` | `r1:eth2` | `100` | Backup path |
| `r3` | `eth2` | `10.0.0.6/31` | `r4:eth2` | `100` | Backup path |
| `r4` | `lo` | `10.255.0.4/32` | - | - | Router ID / Loopback |
| `r4` | `eth1` | `10.0.0.5/31` | `r2:eth2` | `10` | Primary path |
| `r4` | `eth2` | `10.0.0.7/31` | `r3:eth2` | `100` | Backup path |
| `r4` | `eth3` | `10.1.4.1/24` | `h2:eth1` | - | LAN gateway (passive) |
| `h1` | `eth1` | `10.1.1.10/24` | `r1:eth3` | - | Host (default gw `10.1.1.1`) |
| `h2` | `eth1` | `10.1.4.10/24` | `r4:eth3` | - | Host (default gw `10.1.4.1`) |

## How It Works

1. **Topology**: `topology/topology.clab.yml` defines four FRR 10.7.1 router containers (`r1` through `r4`) and two `network-multitool` host containers (`h1`, `h2`) wired in a square with two edge LANs. `topology/daemons` enables `zebra` and `ospfd` on each router.
2. **Configuration as data**: Per-router interfaces, `/31` point-to-point addresses, loopbacks, and OSPF costs live in `inventory/host_vars/*.yml`. No raw `frr.conf` files are stored in Git. Running `playbooks/deploy.yml` renders `templates/frr.conf.j2` per router, compares SHA-256 checksums against `/etc/frr/frr.conf` inside each container, and reloads FRR only when the configuration differs.
3. **Live state and tests**: The `netlab` package reads live OSPF neighbors, routing tables, and interface states through `docker exec <node> vtysh -c "<show command> json"`, and drives link state changes with `ip link set`. `pytest` imports `netlab` to verify control-plane adjacency, route installation, forwarding, primary path selection, and failover.
4. **CI**: GitHub Actions runs on every push and pull request to `main` on `ubuntu-latest`. It installs dependencies and `containerlab`, runs all linters, deploys the topology, runs Ansible twice while asserting zero changes on the second run, executes `pytest`, and tears down the lab.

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
