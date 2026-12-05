import asyncio
import threading
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from netlab.dashboard.app import create_app
from netlab.dashboard.topology import ContainerRuntime, TopologyLink, TopologyNode
from netlab.expectations import FailoverExpectation, LabExpectations
from netlab.models import (
    ApSpec,
    ApVlanSpec,
    InterfaceSpec,
    InterfaceState,
    MacEntry,
    NextHop,
    OspfNeighbor,
    RadioSpec,
    RouteEntry,
    RouterSpec,
    SsidSpec,
    SwitchPortSpec,
    SwitchSpec,
    VlanEntry,
    VlanSpec,
)


class FakeLabGateway:
    def load_expectations(self) -> LabExpectations:
        return LabExpectations(
            hosts={"h1": "10.1.1.10/24", "h2": "10.1.4.10/24"},
            failover=[
                FailoverExpectation(
                    src="h1",
                    dst="h2",
                    cut_link="r1-eth1--r2-eth1",
                    expected_path=["r1", "r3", "r4"],
                )
            ],
        )

    def __init__(self, fail_convergence: bool = False) -> None:
        self.fail_convergence = fail_convergence
        self.link_up: dict[tuple[str, str], bool] = {
            ("r1", "eth1"): True,
            ("r2", "eth1"): True,
            ("r2", "eth2"): True,
            ("r4", "eth1"): True,
            ("r1", "eth2"): True,
            ("r3", "eth1"): True,
            ("r3", "eth2"): True,
            ("r4", "eth2"): True,
            ("r1", "eth3"): True,
            ("r4", "eth3"): True,
        }
        self._nodes = [
            TopologyNode("r1", "linux", "quay.io/frrouting/frr:10.7.1"),
            TopologyNode("r2", "linux", "quay.io/frrouting/frr:10.7.1"),
            TopologyNode("r3", "linux", "quay.io/frrouting/frr:10.7.1"),
            TopologyNode("r4", "linux", "quay.io/frrouting/frr:10.7.1"),
            TopologyNode("h1", "linux", "ghcr.io/hellt/network-multitool:latest"),
            TopologyNode("h2", "linux", "ghcr.io/hellt/network-multitool:latest"),
        ]
        self._links = [
            TopologyLink("r1-eth1--r2-eth1", "r1", "eth1", "r2", "eth1"),
            TopologyLink("r2-eth2--r4-eth1", "r2", "eth2", "r4", "eth1"),
            TopologyLink("r1-eth2--r3-eth1", "r1", "eth2", "r3", "eth1"),
            TopologyLink("r3-eth2--r4-eth2", "r3", "eth2", "r4", "eth2"),
            TopologyLink("r1-eth3--h1-eth1", "r1", "eth3", "h1", "eth1"),
            TopologyLink("r4-eth3--h2-eth1", "r4", "eth3", "h2", "eth1"),
        ]
        self._routers = {
            "r1": RouterSpec(
                name="r1",
                router_id="10.255.0.1",
                loopback="10.255.0.1/32",
                interfaces=(
                    InterfaceSpec("eth1", "10.0.0.0/31", "point-to-point", 10, False),
                    InterfaceSpec("eth2", "10.0.0.2/31", "point-to-point", 100, False),
                    InterfaceSpec("eth3", "10.1.1.1/24", None, None, True),
                ),
            ),
            "r2": RouterSpec(
                name="r2",
                router_id="10.255.0.2",
                loopback="10.255.0.2/32",
                interfaces=(
                    InterfaceSpec("eth1", "10.0.0.1/31", "point-to-point", 10, False),
                    InterfaceSpec("eth2", "10.0.0.4/31", "point-to-point", 10, False),
                ),
            ),
            "r3": RouterSpec(
                name="r3",
                router_id="10.255.0.3",
                loopback="10.255.0.3/32",
                interfaces=(
                    InterfaceSpec("eth1", "10.0.0.3/31", "point-to-point", 100, False),
                    InterfaceSpec("eth2", "10.0.0.6/31", "point-to-point", 100, False),
                ),
            ),
            "r4": RouterSpec(
                name="r4",
                router_id="10.255.0.4",
                loopback="10.255.0.4/32",
                interfaces=(
                    InterfaceSpec("eth1", "10.0.0.5/31", "point-to-point", 10, False),
                    InterfaceSpec("eth2", "10.0.0.7/31", "point-to-point", 100, False),
                    InterfaceSpec("eth3", "10.1.4.1/24", None, None, True),
                ),
            ),
        }

    def list_topology_nodes(self) -> list[TopologyNode]:
        return list(self._nodes)

    def list_topology_links(self) -> list[TopologyLink]:
        return list(self._links)

    def load_routers(self) -> dict[str, RouterSpec]:
        return dict(self._routers)

    def load_switches(self) -> dict[str, SwitchSpec]:
        return {
            "sw1": SwitchSpec(
                name="sw1",
                platform="routeros",
                vlans=(VlanSpec(10, "users"), VlanSpec(20, "servers")),
                ports=(
                    SwitchPortSpec("ether2", "trunk", allowed_vlans=(10, 20)),
                    SwitchPortSpec("ether3", "access", access_vlan=10),
                ),
            )
        }

    def load_aps(self) -> dict[str, ApSpec]:
        return {
            "ap1": ApSpec(
                name="ap1",
                platform="openwrt",
                uplink="eth1",
                country="US",
                radios=(RadioSpec("radio0", "2g", 6, "HT20"),),
                vlans=(
                    ApVlanSpec(10, "users", "br-vlan10", "10.1.1.2/24"),
                    ApVlanSpec(30, "guest", "br-vlan30", "10.1.30.2/24"),
                ),
                ssids=(
                    SsidSpec("Corp-Users", 10, "wpa3-psk", "NETLAB_WIFI_CORP_PSK", ("radio0",)),
                    SsidSpec(
                        "Corp-Guest",
                        30,
                        "wpa2-psk",
                        "NETLAB_WIFI_GUEST_PSK",
                        ("radio0",),
                        guest_isolation=True,
                    ),
                ),
                management_vlan=10,
            )
        }

    def get_container_runtime(self, node: str) -> ContainerRuntime:
        idx = {"r1": 2, "r2": 3, "r3": 4, "r4": 5, "h1": 6, "h2": 7}.get(node, 10)
        return ContainerRuntime(state="running", management_ip=f"172.20.20.{idx}")

    def get_interfaces(self, node: str) -> dict[str, InterfaceState]:
        if node == "sw1":
            return {
                "ether2": InterfaceState("ether2", True, True, ()),
                "ether3": InterfaceState("ether3", True, True, ()),
            }
        router = self._routers[node]
        return {
            iface.name: InterfaceState(
                name=iface.name,
                admin_up=self.link_up.get((node, iface.name), True),
                oper_up=self.link_up.get((node, iface.name), True),
                addresses=(iface.address,),
            )
            for iface in router.interfaces
        }

    def get_ospf_neighbors(self, node: str) -> list[OspfNeighbor]:
        if node == "r1":
            neighbors: list[OspfNeighbor] = []
            if self.link_up.get(("r1", "eth1"), True):
                neighbors.append(OspfNeighbor("10.255.0.2", "Full/DROther", "eth1", "10.0.0.1"))
            if self.link_up.get(("r1", "eth2"), True):
                neighbors.append(OspfNeighbor("10.255.0.3", "Full/DROther", "eth2", "10.0.0.3"))
            return neighbors
        return []

    def get_routes(self, node: str) -> dict[str, list[RouteEntry]]:
        if node == "r1":
            if self.link_up.get(("r1", "eth1"), True):
                nh = NextHop(ip="10.0.0.1", interface="eth1", active=True)
                metric = 30
            elif self.fail_convergence:
                nh = NextHop(ip="10.0.0.1", interface="eth1", active=True)
                metric = 30
            else:
                nh = NextHop(ip="10.0.0.3", interface="eth2", active=True)
                metric = 210
            return {
                "10.1.4.0/24": [
                    RouteEntry(
                        prefix="10.1.4.0/24",
                        protocol="ospf",
                        selected=True,
                        metric=metric,
                        nexthops=(nh,),
                    )
                ]
            }
        return {}

    def set_link_state(self, node: str, interface: str, up: bool) -> None:
        self.link_up[(node, interface)] = up

    def ping(self, host: str, target: str, count: int = 1, timeout: int = 1) -> bool:
        if self.fail_convergence and not self.link_up.get(("r1", "eth1"), True):
            return False
        return True

    def get_vlans(self, node: str) -> list[VlanEntry]:
        if node == "sw1":
            return [
                VlanEntry(10, "bridge0", ("ether2",), ("ether3",)),
                VlanEntry(20, "bridge0", ("ether2",), ()),
            ]
        return []

    def get_mac_table(self, node: str) -> list[MacEntry]:
        if node == "sw1":
            return [MacEntry("02:00:00:00:00:10", 10, "ether3", True, False)]
        return []

    def traceroute(self, host: str, target: str, max_hops: int = 10) -> str:
        if self.link_up.get(("r1", "eth1"), True):
            return (
                " 1  10.1.1.1  0.1 ms\n"
                " 2  10.0.0.1  0.2 ms\n"
                " 3  10.0.0.5  0.3 ms\n"
                " 4  10.1.4.10  0.4 ms\n"
            )
        return (
            " 1  10.1.1.1  0.1 ms\n"
            " 2  10.0.0.3  0.2 ms\n"
            " 3  10.0.0.7  0.3 ms\n"
            " 4  10.1.4.10  0.4 ms\n"
        )


class FakeProcessRunner:
    def __init__(
        self, hold_event: asyncio.Event | None = None, junit_xml: str | None = None
    ) -> None:
        self.hold_event = hold_event
        self.junit_xml = junit_xml
        self.commands: list[list[str]] = []

    async def run(
        self,
        cmd: list[str],
        cwd: Path,
        on_line: Callable[[str], Awaitable[None]],
    ) -> int:
        self.commands.append(cmd)
        await on_line(f"running: {' '.join(cmd)}")
        if self.hold_event is not None:
            await self.hold_event.wait()
        for arg in cmd:
            if arg.startswith("--junitxml=") and self.junit_xml is not None:
                xml_rel = arg.split("=", 1)[1]
                xml_file = cwd / xml_rel
                xml_file.parent.mkdir(parents=True, exist_ok=True)
                xml_file.write_text(self.junit_xml, encoding="utf-8")
        await on_line("done")
        return 0


SAMPLE_JUNIT_XML = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="2" errors="0" failures="0" skipped="0" time="0.450">
    <testcase classname="tests.test_routing" name="test_ospf_adjacencies_full" time="0.200" />
    <testcase classname="tests.test_routing" name="test_h1_pings_h2" time="0.250" />
  </testsuite>
</testsuites>
"""


def test_lab_and_router_endpoints(tmp_path: Path) -> None:
    app = create_app(gateway=FakeLabGateway(), db_path=tmp_path / "dash.db")
    with TestClient(app) as client:
        lab_resp = client.get("/api/lab")
        assert lab_resp.status_code == 200
        lab_data = lab_resp.json()
        assert lab_data["running"] is True
        assert len(lab_data["nodes"]) == 6
        assert len(lab_data["links"]) == 6
        assert all(link["state"] == "up" for link in lab_data["links"])

        nbr_resp = client.get("/api/routers/r1/ospf-neighbors")
        assert nbr_resp.status_code == 200
        assert len(nbr_resp.json()["neighbors"]) == 2

        routes_resp = client.get("/api/routers/r1/routes")
        assert routes_resp.status_code == 200
        assert "10.1.4.0/24" in routes_resp.json()["routes"]

        bad_router = client.get("/api/routers/r99/routes")
        assert bad_router.status_code == 404
        assert bad_router.json()["error"]["code"] == "router_not_found"


def test_job_conflict_409_and_websocket_stream(tmp_path: Path) -> None:
    hold = asyncio.Event()
    runner = FakeProcessRunner(hold_event=hold)
    app = create_app(gateway=FakeLabGateway(), db_path=tmp_path / "dash.db", runner=runner)

    with TestClient(app) as client:
        first = client.post("/api/lab/up")
        assert first.status_code == 202
        job_id = first.json()["job_id"]

        second = client.post("/api/lab/deploy")
        assert second.status_code == 409
        assert second.json()["error"]["code"] == "job_conflict"
        assert second.json()["error"]["details"]["active_job_id"] == job_id

        with client.websocket_connect(f"/ws/jobs/{job_id}") as ws:
            first_msg = ws.receive_json()
            assert first_msg["type"] == "line"
            assert "running:" in first_msg["line"]
            hold.set()
            events = [first_msg]
            while True:
                msg = ws.receive_json()
                events.append(msg)
                if msg["type"] == "status":
                    break
            assert events[-1]["status"] == "succeeded"
            assert events[-1]["exit_code"] == 0

        job_detail = client.get(f"/api/jobs/{job_id}")
        assert job_detail.status_code == 200
        assert job_detail.json()["status"] == "succeeded"


def test_tests_run_and_persistence(tmp_path: Path) -> None:
    runner = FakeProcessRunner(junit_xml=SAMPLE_JUNIT_XML)
    app = create_app(gateway=FakeLabGateway(), db_path=tmp_path / "dash.db", runner=runner)

    with TestClient(app) as client:
        resp = client.post("/api/tests/run")
        assert resp.status_code == 202
        body = resp.json()
        job_id = body["job_id"]
        run_id = body["run_id"]

        for _ in range(20):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.05)

        runs_resp = client.get("/api/tests/runs")
        assert runs_resp.status_code == 200
        assert len(runs_resp.json()["runs"]) == 1
        assert runs_resp.json()["runs"][0]["id"] == run_id
        assert runs_resp.json()["runs"][0]["passed"] == 2

        detail_resp = client.get(f"/api/tests/runs/{run_id}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["total"] == 2
        assert len(detail["tests"]) == 2
        assert detail["tests"][0]["outcome"] == "passed"

        missing = client.get("/api/tests/runs/doesnotexist")
        assert missing.status_code == 404


def test_link_validation_and_toggle(tmp_path: Path) -> None:
    gw = FakeLabGateway()
    app = create_app(gateway=gw, db_path=tmp_path / "dash.db")

    with TestClient(app) as client:
        down = client.post("/api/links/r1-eth1--r2-eth1/down")
        assert down.status_code == 200
        assert down.json()["state"] == "down"
        assert gw.link_up[("r1", "eth1")] is False

        up = client.post("/api/links/r1-eth1--r2-eth1/up")
        assert up.status_code == 200
        assert up.json()["state"] == "up"
        assert gw.link_up[("r1", "eth1")] is True

        missing = client.post("/api/links/bad-link/down")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "link_not_found"


def test_chaos_convergence_success_and_timeout(tmp_path: Path) -> None:
    gw = FakeLabGateway()
    app = create_app(gateway=gw, db_path=tmp_path / "dash.db")
    with TestClient(app) as client:
        resp = client.post(
            "/api/chaos/convergence",
            json={"link_id": "r1-eth1--r2-eth1", "restore": True, "timeout_seconds": 5.0},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "succeeded"
        assert data["restored"] is True
        assert data["old_path"]["nexthops"] == ["10.0.0.1"]
        assert data["new_path"]["nexthops"] == ["10.0.0.3"]
        assert data["convergence_ms"] >= 0

        host_link = client.post(
            "/api/chaos/convergence",
            json={"link_id": "r1-eth3--h1-eth1"},
        )
        assert host_link.status_code == 400
        assert host_link.json()["error"]["code"] == "invalid_link"

        bad_field = client.post(
            "/api/chaos/convergence",
            json={"link_id": "r1-eth1--r2-eth1", "unknown": 1},
        )
        assert bad_field.status_code == 422

        off_path = client.post(
            "/api/chaos/convergence",
            json={"link_id": "r1-eth2--r3-eth1"},
        )
        assert off_path.status_code == 400
        assert off_path.json()["error"]["code"] == "link_not_on_path"
        assert gw.link_up[("r1", "eth2")] is True

    failing_gw = FakeLabGateway(fail_convergence=True)
    app_timeout = create_app(
        gateway=failing_gw,
        db_path=tmp_path / "dash_timeout.db",
        runner=FakeProcessRunner(),
    )
    with TestClient(app_timeout) as client:
        timeout_resp = client.post(
            "/api/chaos/convergence",
            json={"link_id": "r1-eth1--r2-eth1", "restore": True, "timeout_seconds": 1.0},
        )
        assert timeout_resp.status_code == 504
        assert timeout_resp.json()["error"]["code"] == "convergence_timeout"
        assert failing_gw.link_up[("r1", "eth1")] is True

        after_timeout = client.post("/api/lab/up")
        assert after_timeout.status_code == 202

        runs = client.get("/api/chaos/runs").json()["runs"]
        assert len(runs) == 1
        assert runs[0]["status"] == "timeout"


def test_unified_lab_lock_conflicts(tmp_path: Path) -> None:
    hold = asyncio.Event()
    runner = FakeProcessRunner(hold_event=hold)
    app = create_app(gateway=FakeLabGateway(), db_path=tmp_path / "dash_lock.db", runner=runner)

    with TestClient(app) as client:
        first = client.post("/api/lab/up")
        assert first.status_code == 202

        tests_conflict = client.post("/api/tests/run")
        assert tests_conflict.status_code == 409
        assert tests_conflict.json()["error"]["code"] == "job_conflict"

        link_conflict = client.post("/api/links/r1-eth1--r2-eth1/down")
        assert link_conflict.status_code == 409
        assert link_conflict.json()["error"]["code"] == "job_conflict"

        chaos_conflict = client.post(
            "/api/chaos/convergence",
            json={"link_id": "r1-eth1--r2-eth1"},
        )
        assert chaos_conflict.status_code == 409
        assert chaos_conflict.json()["error"]["code"] == "job_conflict"
        hold.set()

    entered = threading.Event()
    release = threading.Event()

    class BlockingPingGateway(FakeLabGateway):
        def ping(self, host: str, target: str, count: int = 1, timeout: int = 1) -> bool:
            entered.set()
            release.wait(timeout=5.0)
            return super().ping(host, target, count=count, timeout=timeout)

    blocking_app = create_app(
        gateway=BlockingPingGateway(),
        db_path=tmp_path / "dash_chaos_lock.db",
        runner=FakeProcessRunner(),
    )
    with TestClient(blocking_app) as client:
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(
                client.post,
                "/api/chaos/convergence",
                json={"link_id": "r1-eth1--r2-eth1", "restore": False, "timeout_seconds": 5.0},
            )
            assert entered.wait(timeout=5.0)
            tests_while_chaos = client.post("/api/tests/run")
            assert tests_while_chaos.status_code == 409
            assert tests_while_chaos.json()["error"]["code"] == "job_conflict"
            release.set()
            chaos_res = fut.result(timeout=5.0)
            assert chaos_res.status_code == 200

        tests_after_chaos = client.post("/api/tests/run")
        assert tests_after_chaos.status_code == 202


def test_ws_state_pushes_on_change_and_openapi(tmp_path: Path) -> None:
    gw = FakeLabGateway()
    app = create_app(gateway=gw, db_path=tmp_path / "dash.db", state_poll_interval=0.05)

    with TestClient(app) as client:
        schema = client.get("/openapi.json")
        assert schema.status_code == 200
        paths = schema.json()["paths"]
        assert "/api/lab" in paths
        assert "/api/chaos/convergence" in paths

        with client.websocket_connect("/ws/state") as ws:
            initial = ws.receive_json()
            assert initial["running"] is True
            assert len(initial["neighbors"]) == 4

            gw.set_link_state("r1", "eth1", up=False)
            updated = ws.receive_json()
            r1_link = next(link for link in updated["links"] if link["id"] == "r1-eth1--r2-eth1")
            assert r1_link["state"] == "down"


def test_router_interfaces_and_spa_static_serving(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>netlab-ui</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")

    gw = FakeLabGateway()
    app = create_app(
        gateway=gw,
        db_path=tmp_path / "dash.db",
        static_dir=dist_dir,
    )

    with TestClient(app) as client:
        ifaces_res = client.get("/api/routers/r1/interfaces")
        assert ifaces_res.status_code == 200
        ifaces_body = ifaces_res.json()
        assert ifaces_body["router"] == "r1"
        assert ifaces_body["router_id"] == "10.255.0.1"
        assert ifaces_body["loopback"] == "10.255.0.1/32"
        names = [i["name"] for i in ifaces_body["interfaces"]]
        assert names == ["lo", "eth1", "eth2", "eth3"]
        eth1 = next(i for i in ifaces_body["interfaces"] if i["name"] == "eth1")
        assert eth1["addresses"] == ["10.0.0.0/31"]
        assert eth1["oper_up"] is True
        assert eth1["ospf_cost"] == 10

        missing_res = client.get("/api/routers/r99/interfaces")
        assert missing_res.status_code == 404
        assert missing_res.json()["error"]["code"] == "router_not_found"

        root_res = client.get("/")
        assert root_res.status_code == 200
        assert "netlab-ui" in root_res.text

        spa_res = client.get("/routing")
        assert spa_res.status_code == 200
        assert "netlab-ui" in spa_res.text

        asset_res = client.get("/assets/app.js")
        assert asset_res.status_code == 200
        assert "console.log" in asset_res.text

        unknown_api = client.get("/api/does-not-exist")
        assert unknown_api.status_code == 404


def test_ws_state_streams_during_slow_convergence(tmp_path: Path) -> None:
    ping_entered = threading.Event()
    allow_converge = threading.Event()

    class SlowConvergenceGateway(FakeLabGateway):
        def ping(self, host: str, target: str, count: int = 1, timeout: int = 1) -> bool:
            ping_entered.set()
            allow_converge.wait(timeout=5.0)
            return super().ping(host, target, count=count, timeout=timeout)

    gw = SlowConvergenceGateway()
    app = create_app(gateway=gw, db_path=tmp_path / "dash_slow_chaos.db", state_poll_interval=5.0)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/state") as ws:
            initial = ws.receive_json()
            initial_link = next(
                link for link in initial["links"] if link["id"] == "r1-eth1--r2-eth1"
            )
            assert initial_link["state"] == "up"
            r1_init = next(n for n in initial["neighbors"] if n["router"] == "r1")
            assert r1_init["full_count"] == 2

            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(
                    client.post,
                    "/api/chaos/convergence",
                    json={"link_id": "r1-eth1--r2-eth1", "restore": True, "timeout_seconds": 5.0},
                )
                assert ping_entered.wait(timeout=5.0)

                down_snapshot = ws.receive_json()
                down_link = next(
                    link for link in down_snapshot["links"] if link["id"] == "r1-eth1--r2-eth1"
                )
                assert down_link["state"] == "down"
                r1_down = next(n for n in down_snapshot["neighbors"] if n["router"] == "r1")
                assert r1_down["full_count"] < 2

                allow_converge.set()
                chaos_res = fut.result(timeout=5.0)
                assert chaos_res.status_code == 200
                assert chaos_res.json()["restored"] is True

                restored_snapshot = ws.receive_json()
                restored_link = next(
                    link for link in restored_snapshot["links"] if link["id"] == "r1-eth1--r2-eth1"
                )
                assert restored_link["state"] == "up"
                r1_restored = next(n for n in restored_snapshot["neighbors"] if n["router"] == "r1")
                assert r1_restored["full_count"] == 2


def test_switch_vlans_and_mac_table_endpoints(tmp_path: Path) -> None:
    app = create_app(gateway=FakeLabGateway(), db_path=tmp_path / "dash.db")
    with TestClient(app) as client:
        vlans_res = client.get("/api/switches/sw1/vlans")
        assert vlans_res.status_code == 200
        vlans_data = vlans_res.json()
        assert vlans_data["switch"] == "sw1"
        assert [v["vlan_id"] for v in vlans_data["vlans"]] == [10, 20]
        assert vlans_data["vlans"][0]["name"] == "users"

        mac_res = client.get("/api/switches/sw1/mac-table")
        assert mac_res.status_code == 200
        mac_data = mac_res.json()
        assert mac_data["switch"] == "sw1"
        assert mac_data["entries"][0]["mac_address"] == "02:00:00:00:00:10"
        assert mac_data["entries"][0]["vlan_id"] == 10

        missing_res = client.get("/api/switches/unknown/vlans")
        assert missing_res.status_code == 404


def test_policy_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETLAB_LAB", "sample")
    app = create_app(gateway=FakeLabGateway(), db_path=tmp_path / "dash.db")
    with TestClient(app) as client:
        res = client.get("/api/policy")
        assert res.status_code == 200
        data = res.json()
        assert data["default_policy"]["input"] == "drop"
        assert data["default_policy"]["forward"] == "drop"
        assert data["default_policy"]["established_related"] is True
        by_id = {r["id"]: r for r in data["rules"]}
        assert by_id["allow-users-to-servers-http"]["test_outcome"] == "not_run"
        assert by_id["deny-users-to-servers-ssh"]["test_outcome"] == "not_run"
        assert by_id["allow-core-to-core"]["test_outcome"] == "not_covered"
        assert by_id["allow-core-to-remote"]["test_outcome"] == "not_covered"
        assert by_id["allow-remote-to-core"]["test_outcome"] == "not_covered"

        from netlab.dashboard.schemas import TestCaseResult

        db = app.state.db
        db.create_test_run("run1", "job1", "2026-12-04T00:00:00Z")
        db.complete_test_run(
            run_id="run1",
            status="passed",
            finished_at="2026-12-04T00:00:05Z",
            total=2,
            passed=2,
            failed=0,
            skipped=0,
            duration_ms=100.0,
            cases=[
                TestCaseResult(
                    nodeid="tests/test_expectations.py::test_reachability[reach[h1->h4:allow:tcp/80]]",
                    name="test_reachability[reach[h1->h4:allow:tcp/80]]",
                    classname="tests.test_expectations",
                    outcome="passed",
                    duration_ms=25.0,
                ),
                TestCaseResult(
                    nodeid="tests/test_expectations.py::test_reachability[reach[h3->h4:allow:tcp/80]]",
                    name="test_reachability[reach[h3->h4:allow:tcp/80]]",
                    classname="tests.test_expectations",
                    outcome="passed",
                    duration_ms=22.0,
                ),
            ],
        )
        res2 = client.get("/api/policy")
        assert res2.status_code == 200
        by_id2 = {r["id"]: r for r in res2.json()["rules"]}
        assert by_id2["allow-users-to-servers-http"]["test_outcome"] == "passed"
        assert by_id2["allow-core-to-core"]["test_outcome"] == "not_covered"


def test_ap_wireless_endpoint(tmp_path: Path) -> None:
    app = create_app(gateway=FakeLabGateway(), db_path=tmp_path / "dash.db")
    with TestClient(app) as client:
        res = client.get("/api/aps/ap1/wireless")
        assert res.status_code == 200
        data = res.json()
        assert data["ap"] == "ap1"
        assert data["platform"] == "openwrt"
        assert data["radio_emulation_supported"] is False
        assert "real hardware" in data["limitation_note"].lower()
        assert [s["name"] for s in data["ssids"]] == ["Corp-Users", "Corp-Guest"]
        assert [s["vlan_id"] for s in data["ssids"]] == [10, 30]
        assert data["ssids"][1]["guest_isolation"] is True

        missing = client.get("/api/aps/unknown/wireless")
        assert missing.status_code == 404


def test_stopped_lab_maps_missing_containers_to_stopped(tmp_path: Path) -> None:
    class StoppedGateway(FakeLabGateway):
        def get_container_runtime(self, node: str) -> ContainerRuntime:
            return ContainerRuntime(state="not_found", management_ip=None)

    app = create_app(gateway=StoppedGateway(), db_path=tmp_path / "dash.db")
    with TestClient(app) as client:
        res = client.get("/api/lab")
        assert res.status_code == 200
        data = res.json()
        assert data["running"] is False
        assert {n["state"] for n in data["nodes"]} == {"stopped"}

    class PartialGateway(FakeLabGateway):
        def get_container_runtime(self, node: str) -> ContainerRuntime:
            if node == "r3":
                return ContainerRuntime(state="not_found", management_ip=None)
            return super().get_container_runtime(node)

    app2 = create_app(gateway=PartialGateway(), db_path=tmp_path / "dash2.db")
    with TestClient(app2) as client2:
        res2 = client2.get("/api/lab")
        assert res2.status_code == 200
        data2 = res2.json()
        assert data2["running"] is False
        by_name = {n["name"]: n["state"] for n in data2["nodes"]}
        assert by_name["r3"] == "not_found"
        assert by_name["r1"] == "running"
