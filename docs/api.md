# Dashboard Backend API Contract

Base URL: `http://127.0.0.1:8080` (configurable via `NETLAB_HOST` and `NETLAB_PORT`, or `make dashboard PORT=<port>`).

The dashboard backend binds strictly to `NETLAB_HOST` (default `127.0.0.1`). Interactive OpenAPI schema is available at `GET /openapi.json` and `GET /docs`.

## Error Envelope

All `4xx` and `5xx` responses return JSON with a consistent error envelope:

```json
{
  "error": {
    "code": "router_not_found",
    "message": "Unknown router 'r99'",
    "details": {
      "known_routers": ["r1", "r2", "r3", "r4"]
    }
  }
}
```

## Endpoints

### `GET /api/lab`

Returns overall lab status, declared topology nodes with container state (`running`, `stopped` when the lab is not deployed, `not_found` if a container is missing while the lab is running, or Docker container status) and management IP, and topology links with `up`, `down`, or `unknown` state derived from router interface operational status.

Example response (`200 OK`, captured from CI run `47278351320`):

```json
{
  "running": true,
  "nodes": [
    {
      "name": "r1",
      "kind": "linux",
      "image": "quay.io/frrouting/frr:10.7.1",
      "state": "running",
      "management_ip": "172.20.20.2"
    },
    {
      "name": "r2",
      "kind": "linux",
      "image": "quay.io/frrouting/frr:10.7.1",
      "state": "running",
      "management_ip": "172.20.20.3"
    },
    {
      "name": "r3",
      "kind": "linux",
      "image": "quay.io/frrouting/frr:10.7.1",
      "state": "running",
      "management_ip": "172.20.20.4"
    },
    {
      "name": "r4",
      "kind": "linux",
      "image": "quay.io/frrouting/frr:10.7.1",
      "state": "running",
      "management_ip": "172.20.20.5"
    },
    {
      "name": "h1",
      "kind": "linux",
      "image": "ghcr.io/hellt/network-multitool:latest@sha256:a8d96c19e593e227d7b16d320a04256ba00434028f0adb9f7da206bf098c7140",
      "state": "running",
      "management_ip": "172.20.20.6"
    },
    {
      "name": "h2",
      "kind": "linux",
      "image": "ghcr.io/hellt/network-multitool:latest@sha256:a8d96c19e593e227d7b16d320a04256ba00434028f0adb9f7da206bf098c7140",
      "state": "running",
      "management_ip": "172.20.20.7"
    }
  ],
  "links": [
    {
      "id": "r1-eth1--r2-eth1",
      "endpoints": [
        {"node": "r1", "interface": "eth1"},
        {"node": "r2", "interface": "eth1"}
      ],
      "state": "up"
    },
    {
      "id": "r2-eth2--r4-eth1",
      "endpoints": [
        {"node": "r2", "interface": "eth2"},
        {"node": "r4", "interface": "eth1"}
      ],
      "state": "up"
    },
    {
      "id": "r1-eth2--r3-eth1",
      "endpoints": [
        {"node": "r1", "interface": "eth2"},
        {"node": "r3", "interface": "eth1"}
      ],
      "state": "up"
    },
    {
      "id": "r3-eth2--r4-eth2",
      "endpoints": [
        {"node": "r3", "interface": "eth2"},
        {"node": "r4", "interface": "eth2"}
      ],
      "state": "up"
    },
    {
      "id": "r1-eth3--h1-eth1",
      "endpoints": [
        {"node": "r1", "interface": "eth3"},
        {"node": "h1", "interface": "eth1"}
      ],
      "state": "up"
    },
    {
      "id": "r4-eth3--h2-eth1",
      "endpoints": [
        {"node": "r4", "interface": "eth3"},
        {"node": "h2", "interface": "eth1"}
      ],
      "state": "up"
    }
  ]
}
```

### `GET /api/routers/{name}/ospf-neighbors`

Returns OSPF neighbors parsed from `vtysh` for router `name`. Returns `404` if `name` is not in the inventory.

Example response (`200 OK`, captured from CI run `47278351320`):

```json
{
  "router": "r1",
  "neighbors": [
    {
      "neighbor_id": "10.255.0.2",
      "state": "Full/-",
      "interface": "eth1",
      "address": "10.0.0.1"
    },
    {
      "neighbor_id": "10.255.0.3",
      "state": "Full/-",
      "interface": "eth2",
      "address": "10.0.0.3"
    }
  ]
}
```

### `GET /api/routers/{name}/interfaces`

Returns a router's `router_id`, `loopback`, and interfaces with live operational state (when the lab is running) and configured addresses/OSPF cost from inventory. Returns `404` if `name` is not in the inventory.

Response shape (`200 OK`):

```json
{
  "router": "r1",
  "router_id": "10.255.0.1",
  "loopback": "10.255.0.1/32",
  "interfaces": [
    {
      "name": "lo",
      "addresses": ["10.255.0.1/32"],
      "admin_up": null,
      "oper_up": null,
      "ospf_cost": null,
      "passive": true
    },
    {
      "name": "eth1",
      "addresses": ["10.0.0.0/31"],
      "admin_up": true,
      "oper_up": true,
      "ospf_cost": 10,
      "passive": false
    }
  ]
}
```

### `GET /api/routers/{name}/routes`

Returns the routing table parsed from `vtysh` keyed by prefix. Returns `404` if `name` is not in the inventory.

Response shape (`200 OK`):

```json
{
  "router": "r1",
  "routes": {
    "10.1.4.0/24": [
      {
        "prefix": "10.1.4.0/24",
        "protocol": "ospf",
        "selected": true,
        "metric": 30,
        "nexthops": [
          {
            "ip": "10.0.0.1",
            "interface": "eth1",
            "active": true
          }
        ]
      }
    ]
  }
}
```

### `POST /api/lab/up`, `POST /api/lab/deploy`, `POST /api/lab/down`

Starts `make up`, `make deploy`, or `make down` as a background job and returns `202 Accepted`. Only one lab-mutating job may run at a time; concurrent requests return `409 Conflict` (`code: "job_conflict"`).

Response (`202 Accepted`):

```json
{
  "job_id": "a1b2c3d4e5f6",
  "kind": "lab_up",
  "status": "queued",
  "run_id": null
}
```

### `POST /api/tests/run`

Starts `pytest` on `tests/test_routing.py` with JUnit XML output as a background job and stores the run and per-test results in SQLite. Acquires the lab mutation lock; returns `409 Conflict` (`code: "job_conflict"`) if another lab-mutating operation is already running.

Example response (`202 Accepted`, captured from CI run `47278351320`):

```json
{
  "job_id": "1ba511a6a225",
  "kind": "tests_run",
  "status": "queued",
  "run_id": "9b7f548ee77d"
}
```

### `GET /api/tests/runs`

Lists stored test runs ordered newest first (`200 OK`):

```json
{
  "runs": [
    {
      "id": "9b7f548ee77d",
      "job_id": "1ba511a6a225",
      "status": "passed",
      "started_at": "2026-12-04T06:05:57.094295+00:00",
      "finished_at": "2026-12-04T06:06:20.559217+00:00",
      "total": 5,
      "passed": 5,
      "failed": 0,
      "skipped": 0,
      "duration_ms": 23205.0
    }
  ]
}
```

### `GET /api/tests/runs/{id}`

Returns a stored test run and its per-test results. Returns `404` if not found.

Example response (`200 OK`, captured from CI run `47278351320`):

```json
{
  "id": "9b7f548ee77d",
  "job_id": "1ba511a6a225",
  "status": "passed",
  "started_at": "2026-12-04T06:05:57.094295+00:00",
  "finished_at": "2026-12-04T06:06:20.559217+00:00",
  "total": 5,
  "passed": 5,
  "failed": 0,
  "skipped": 0,
  "duration_ms": 23205.0,
  "tests": [
    {
      "nodeid": "tests.test_routing::test_ospf_adjacencies_full",
      "name": "test_ospf_adjacencies_full",
      "classname": "tests.test_routing",
      "outcome": "passed",
      "duration_ms": 4802.0,
      "message": null
    },
    {
      "nodeid": "tests.test_routing::test_routing_table_reachability",
      "name": "test_routing_table_reachability",
      "classname": "tests.test_routing",
      "outcome": "passed",
      "duration_ms": 5455.0,
      "message": null
    },
    {
      "nodeid": "tests.test_routing::test_h1_pings_h2",
      "name": "test_h1_pings_h2",
      "classname": "tests.test_routing",
      "outcome": "passed",
      "duration_ms": 1053.0,
      "message": null
    },
    {
      "nodeid": "tests.test_routing::test_primary_path_via_r2",
      "name": "test_primary_path_via_r2",
      "classname": "tests.test_routing",
      "outcome": "passed",
      "duration_ms": 93.0,
      "message": null
    },
    {
      "nodeid": "tests.test_routing::test_failover_via_r3",
      "name": "test_failover_via_r3",
      "classname": "tests.test_routing",
      "outcome": "passed",
      "duration_ms": 11775.0,
      "message": null
    }
  ]
}
```

### `GET /api/jobs/{id}`

Returns job status, timestamps, exit code, and buffered output lines. Returns `404` if not found.

```json
{
  "id": "1ba511a6a225",
  "kind": "tests_run",
  "status": "succeeded",
  "created_at": "2026-12-04T06:05:57.094295+00:00",
  "started_at": "2026-12-04T06:05:57.095000+00:00",
  "finished_at": "2026-12-04T06:06:20.559217+00:00",
  "exit_code": 0,
  "error": null,
  "output_lines": ["..."]
}
```

### `WS /ws/jobs/{id}`

Streams buffered and live stdout/stderr lines for job `id`, followed by a final status event before closing:

```json
{"type": "line", "line": "tests/test_routing.py::test_h1_pings_h2 PASSED"}
```

```json
{"type": "status", "status": "succeeded", "exit_code": 0, "error": null}
```

Closes with WebSocket code `4404` if the job does not exist.

### `POST /api/links/{link_id}/down` and `POST /api/links/{link_id}/up`

Brings the router interface for `link_id` down or up. Acquires the lab mutation lock; returns `409 Conflict` (`code: "job_conflict"`) if another lab-mutating operation is running, or `404` if `link_id` is not in the topology.

Response (`200 OK`):

```json
{
  "link_id": "r1-eth1--r2-eth1",
  "node": "r1",
  "interface": "eth1",
  "action": "down",
  "state": "down"
}
```

### `POST /api/chaos/convergence`

Measures OSPF failover convergence time for a router-to-router `link_id`: records `t0`, brings the link down, polls routing state and `h1 -> h2` reachability until the failed link is bypassed, and optionally restores the link and waits for the primary path to return. When `restore` is true, the link stays down for at least `min(1.5 s, timeout_seconds / 4)` after `t0` so `/ws/state` subscribers observe the failure; this hold happens after the measurement and does not affect `convergence_ms`. Persists the measurement in SQLite. Acquires the lab mutation lock (`409` `job_conflict` if busy). Returns `400` (`code: "invalid_link"`) if the link is not router-to-router, `400` (`code: "link_not_on_path"`) if the link is not on the current `h1 -> h2` primary path, `404` (`code: "link_not_found"`) for unknown links, or `504` (`code: "convergence_timeout"`) if convergence does not complete within `timeout_seconds` (`1.0` to `120.0`, default `45.0`).

Request body:

```json
{
  "link_id": "r1-eth1--r2-eth1",
  "restore": true,
  "timeout_seconds": 45.0
}
```

Example response (`200 OK`, captured from CI run `47278351320`):

```json
{
  "id": "48ff4120edb7",
  "link_id": "r1-eth1--r2-eth1",
  "status": "succeeded",
  "convergence_ms": 129.49,
  "old_path": {
    "router": "r1",
    "prefix": "10.1.4.0/24",
    "nexthops": ["10.0.0.1"],
    "traceroute_hops": ["10.1.1.1", "10.0.0.1", "10.0.0.5", "10.1.4.10"]
  },
  "new_path": {
    "router": "r1",
    "prefix": "10.1.4.0/24",
    "nexthops": ["10.0.0.3"],
    "traceroute_hops": ["10.1.1.1", "10.0.0.3", "10.0.0.7", "10.1.4.10"]
  },
  "restored": true,
  "created_at": "2026-12-04T06:06:21.176268+00:00",
  "finished_at": "2026-12-04T06:06:31.764238+00:00"
}
```

### `GET /api/chaos/runs`

Lists stored chaos convergence runs ordered newest first (`200 OK`).

```json
{
  "runs": [
    {
      "id": "48ff4120edb7",
      "link_id": "r1-eth1--r2-eth1",
      "status": "succeeded",
      "convergence_ms": 129.49,
      "old_path": {
        "router": "r1",
        "prefix": "10.1.4.0/24",
        "nexthops": ["10.0.0.1"],
        "traceroute_hops": ["10.1.1.1", "10.0.0.1", "10.0.0.5", "10.1.4.10"]
      },
      "new_path": {
        "router": "r1",
        "prefix": "10.1.4.0/24",
        "nexthops": ["10.0.0.3"],
        "traceroute_hops": ["10.1.1.1", "10.0.0.3", "10.0.0.7", "10.1.4.10"]
      },
      "restored": true,
      "error": null,
      "created_at": "2026-12-04T06:06:21.176268+00:00",
      "finished_at": "2026-12-04T06:06:31.764238+00:00"
    }
  ]
}
```

### `GET /api/policy`

Returns the active lab's ordered firewall rules (`labs/<name>/firewall.yml`), default policy, `admin_hosts`, and per-rule verification status derived from `labs/<name>/expectations.yml` (`reachability[].rule` and `paths[].rule`) matched against the latest completed test run (`200 OK`).

`test_outcome` values:
- `passed` / `failed` / `skipped` / `error`: aggregated result across all expectation tests linked to the rule.
- `not_run`: one or more expectations link to the rule, but no completed test run contains those tests yet.
- `not_covered`: no expectation in `expectations.yml` links to the rule.

### `WS /ws/state`

Polls lab state every `1.5` seconds on the server and pushes a JSON snapshot whenever `nodes`, `links`, or `neighbors` changes:

```json
{
  "running": true,
  "nodes": [...],
  "links": [...],
  "neighbors": [
    {
      "router": "r1",
      "full_count": 2,
      "total_count": 2,
      "neighbors": [...]
    }
  ]
}
```

### `GET /api/labs`

Lists all labs under `labs/` sorted with examples first, then alphabetically by `name` (`200 OK`).

```json
[
  {
    "name": "branch",
    "title": "Branch Hub-and-Spoke Lab",
    "description": "Hub-and-spoke OSPF topology connecting one core router to three branch routers.",
    "example": true,
    "source": "example",
    "nodes": 7,
    "links": 6,
    "running": false,
    "active": false,
    "has_import_report": false
  }
]
```

### `GET /api/labs/active`

Returns the active lab name and whether its containers are running (`200 OK`).

```json
{
  "name": "sample",
  "running": false
}
```

### `PUT /api/labs/active`

Switches the active lab at runtime for all endpoints (`/api/lab`, `/api/routers/*`, `/api/switches/*`, `/api/aps/*`, `/api/policy`, `/api/tests/*`, `/api/chaos/*`, `/ws/state`) and persists the selection in SQLite (`200 OK`).

Request: `{"name": "branch"}`

Errors:
- `404 lab_not_found`: lab does not exist.
- `409 job_conflict`: a lab-mutating job is currently running.

### `POST /api/labs`

Creates a new lab from the `minimal` template (`201 Created`).

Request: `{"name": "my-lab", "template": "minimal"}`

Response: `{"name": "my-lab"}`

Errors:
- `400 invalid_name`: name does not match `^[a-z][a-z0-9-]{1,31}$`.
- `409 lab_exists`: lab directory already exists.

### `POST /api/labs/import`

Imports a Packet Tracer `.pkt` file or Cisco running-config files (`.cfg`/`.txt`/`.conf` or a `.zip` archive, max 20 MB total) as a background job (`202 Accepted`).

Multipart form fields:
- `name`: target lab name (`^[a-z][a-z0-9-]{1,31}$`)
- `kind`: `"pkt"` or `"configs"`
- `router_platform`: `"frr"` (default) or `"routeros"`
- `files[]`: one `.pkt`, one or more config files, or one `.zip` archive

Response: `{"job_id": "...", "kind": "lab_import", "status": "queued", "run_id": null}`

Progress lines and final result (`{"name": "...", "unsupported_count": 0, "report_markdown": "..."}`) stream over `WS /ws/jobs/{job_id}` and are available at `GET /api/jobs/{job_id}`.

Errors:
- `400 invalid_name` / `400 invalid_input`: invalid name, unsupported files, or zip path traversal.
- `409 lab_exists` / `409 job_conflict`: target lab exists or another lab-mutating job is running.
- `413 too_large`: upload or extracted archive exceeds 20 MB.
- `424 pkt_tool_missing`: `packet-tracer-pkt-format` (`pkt`) CLI is not installed.

### `GET /api/labs/{name}/report`

Returns `IMPORT_REPORT.md` for an imported lab (`200 OK`).

Response: `{"markdown": "..."}`

Errors: `404 lab_not_found`, `404 no_report`.

### `GET /api/labs/{name}/files`

Lists editable lab files (`topology.clab.yml`, `host_vars/*.yml`, `firewall.yml`, `expectations.yml`) with paths relative to the repo root (`200 OK`).

```json
[
  {
    "path": "labs/sample/topology.clab.yml",
    "purpose": "Containerlab topology and node links"
  }
]
```

### `PUT /api/labs/{name}/positions`

Persists node coordinates into `labs/{name}/expectations.yml` under `positions:` using round-trip YAML (preserving existing keys, ordering, and comments) via atomic write, and notifies active WebSocket subscribers if `{name}` is the active lab. Partial payloads merge with existing `positions` entries, and the response returns the complete merged map.

Request body:

```json
{
  "positions": {
    "r1": {"x": 200, "y": 120}
  }
}
```

Response (`200 OK`):

```json
{
  "lab": "sample",
  "positions": {
    "r1": {"x": 200.0, "y": 120.0}
  }
}
```

Errors:
- `404 lab_not_found`: lab does not exist.
- `422 unknown_node`: one or more keys in `positions` are not present in `topology.clab.yml` (`details.unknown_nodes`, `details.known_nodes`).
- `422 validation_error`: invalid payload shape or non-numeric coordinates.
- `422 invalid_positions`: the merged `expectations.yml` fails validation by the existing Pydantic expectations model.

### `DELETE /api/labs/{name}/positions`

Removes the `positions:` key from `labs/{name}/expectations.yml` (preserving other keys and comments) so `GET /api/lab` returns `position: null` and the dashboard falls back to automatic layout (`204 No Content`). Idempotent when `positions:` is already absent.

Errors:
- `404 lab_not_found`: lab does not exist.

### `DELETE /api/labs/{name}`

Deletes a non-example, stopped lab directory (`204 No Content`).

Errors:
- `403 example_lab`: example labs cannot be deleted.
- `404 lab_not_found`: lab does not exist.
- `409 lab_running` / `409 job_conflict`: lab containers are running or a lab-mutating job is active.

Note on `POST /api/lab/up`: if a different lab's containers are currently running, returns `409 other_lab_running` with `details.running_lab`.
