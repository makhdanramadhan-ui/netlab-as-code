import asyncio
import io
import shutil
import socket
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from netlab.dashboard import __main__ as dashboard_main
from netlab.dashboard import lab_store
from netlab.dashboard.app import create_app
from netlab.dashboard.routers import labs as labs_router
from netlab.lab import LABS_DIR
from tests.api.test_dashboard_api import FakeProcessRunner

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "import"


def _seed_labs(tmp_path: Path, names: tuple[str, ...] = ("sample", "branch")) -> Path:
    labs_dir = tmp_path / "labs"
    labs_dir.mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.copytree(LABS_DIR / name, labs_dir / name)
    return labs_dir


def test_list_labs_sorting_and_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETLAB_LAB", "sample")
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: set())
    labs_dir = _seed_labs(tmp_path)
    app = create_app(db_path=tmp_path / "dash.db", labs_dir=labs_dir, static_dir=None)
    with TestClient(app) as client:
        assert (
            client.post("/api/labs", json={"name": "alpha-lab", "template": "minimal"}).status_code
            == 201
        )
        res = client.get("/api/labs")
        assert res.status_code == 200
        items = res.json()
        assert [item["name"] for item in items] == ["branch", "sample", "alpha-lab"]
        by_name = {item["name"]: item for item in items}
        assert by_name["sample"]["example"] is True
        assert by_name["sample"]["source"] == "example"
        assert by_name["sample"]["active"] is True
        assert by_name["sample"]["nodes"] > 0
        assert by_name["sample"]["links"] > 0
        assert by_name["branch"]["example"] is True
        assert by_name["alpha-lab"]["example"] is False
        assert by_name["alpha-lab"]["source"] == "user"
        assert by_name["alpha-lab"]["has_import_report"] is False


def test_switch_active_lab_updates_services_and_persists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: set())
    monkeypatch.setenv("NETLAB_LAB", "sample")
    labs_dir = _seed_labs(tmp_path)
    db_path = tmp_path / "dash.db"

    app = create_app(db_path=db_path, labs_dir=labs_dir, static_dir=None)
    with TestClient(app) as client:
        assert client.get("/api/labs/active").json() == {"name": "sample", "running": False}
        sample_nodes = {n["name"] for n in client.get("/api/lab").json()["nodes"]}
        assert "r1" in sample_nodes
        assert "core1" not in sample_nodes

        bad = client.put("/api/labs/active", json={"name": "missing"})
        assert bad.status_code == 404
        assert bad.json()["error"]["code"] == "lab_not_found"

        switched = client.put("/api/labs/active", json={"name": "branch"})
        assert switched.status_code == 200
        assert switched.json() == {"name": "branch", "running": False}

        branch_nodes = {n["name"] for n in client.get("/api/lab").json()["nodes"]}
        assert "core1" in branch_nodes
        assert "r1" not in branch_nodes
        assert client.get("/api/tests/expectations").json()["lab"] == "branch"
        assert client.get("/api/chaos/targets").json()["hosts"] == ["h_br1", "h_br2", "h_br3"]
        assert client.get("/api/policy").status_code == 200

    restarted = create_app(db_path=db_path, labs_dir=labs_dir, static_dir=None)
    with TestClient(restarted) as client2:
        assert client2.get("/api/labs/active").json() == {"name": "branch", "running": False}
        nodes_after = {n["name"] for n in client2.get("/api/lab").json()["nodes"]}
        assert "core1" in nodes_after


def test_switch_active_lab_409_during_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: set())
    labs_dir = _seed_labs(tmp_path)
    hold = asyncio.Event()
    app = create_app(
        db_path=tmp_path / "dash.db",
        labs_dir=labs_dir,
        runner=FakeProcessRunner(hold_event=hold),
        static_dir=None,
    )
    with TestClient(app) as client:
        up = client.post("/api/lab/up")
        assert up.status_code == 202
        conflict = client.put("/api/labs/active", json={"name": "branch"})
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "job_conflict"
        hold.set()


def test_create_files_report_and_delete_lab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    running_set: set[str] = set()
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: running_set)
    labs_dir = _seed_labs(tmp_path)
    app = create_app(db_path=tmp_path / "dash.db", labs_dir=labs_dir, static_dir=None)
    with TestClient(app) as client:
        assert client.post("/api/labs", json={"name": "BadName"}).status_code == 400
        assert (
            client.post("/api/labs", json={"name": "a"}).json()["error"]["code"] == "invalid_name"
        )

        created = client.post("/api/labs", json={"name": "my-lab", "template": "minimal"})
        assert created.status_code == 201
        assert created.json() == {"name": "my-lab"}

        dup = client.post("/api/labs", json={"name": "my-lab"})
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "lab_exists"

        files_res = client.get("/api/labs/my-lab/files")
        assert files_res.status_code == 200
        paths = [entry["path"] for entry in files_res.json()]
        assert any(p.endswith("topology.clab.yml") for p in paths)
        assert any(p.endswith("firewall.yml") for p in paths)
        assert any(p.endswith("expectations.yml") for p in paths)
        assert any("host_vars/r1.yml" in p for p in paths)

        no_rep = client.get("/api/labs/my-lab/report")
        assert no_rep.status_code == 404
        assert no_rep.json()["error"]["code"] == "no_report"

        ex_del = client.delete("/api/labs/sample")
        assert ex_del.status_code == 403
        assert ex_del.json()["error"]["code"] == "example_lab"

        assert client.delete("/api/labs/nope").json()["error"]["code"] == "lab_not_found"

        running_set.update({"clab-my-lab-r1", "clab-my-lab-r2", "clab-my-lab-h1", "clab-my-lab-h2"})
        run_del = client.delete("/api/labs/my-lab")
        assert run_del.status_code == 409
        assert run_del.json()["error"]["code"] == "lab_running"

        running_set.clear()
        ok_del = client.delete("/api/labs/my-lab")
        assert ok_del.status_code == 204
        assert not (labs_dir / "my-lab").exists()


def test_import_configs_and_zip_via_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: set())
    labs_dir = _seed_labs(tmp_path)
    app = create_app(db_path=tmp_path / "dash.db", labs_dir=labs_dir, static_dir=None)
    with TestClient(app) as client:
        r1 = (FIXTURES_DIR / "configs" / "r1.cfg").read_bytes()
        r2 = (FIXTURES_DIR / "configs" / "r2.cfg").read_bytes()
        res = client.post(
            "/api/labs/import",
            data={"name": "imp-cfg", "kind": "configs", "router_platform": "frr"},
            files=[
                ("files[]", ("r1.cfg", r1, "text/plain")),
                ("files[]", ("r2.cfg", r2, "text/plain")),
            ],
        )
        assert res.status_code == 202
        job_id = res.json()["job_id"]

        with client.websocket_connect(f"/ws/jobs/{job_id}") as ws:
            events = []
            while True:
                msg = ws.receive_json()
                events.append(msg)
                if msg["type"] == "status":
                    break
        last = events[-1]
        assert last["status"] == "succeeded"
        assert last["result"]["name"] == "imp-cfg"
        assert last["result"]["unsupported_count"] == 0
        assert "imp-cfg" in last["result"]["report_markdown"]

        rep = client.get("/api/labs/imp-cfg/report")
        assert rep.status_code == 200
        assert rep.json()["markdown"] == last["result"]["report_markdown"]

        labs_list = {item["name"]: item for item in client.get("/api/labs").json()}
        assert labs_list["imp-cfg"]["source"] == "imported"
        assert labs_list["imp-cfg"]["has_import_report"] is True

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.write(FIXTURES_DIR / "configs_full" / "r_edge.cfg", arcname="sub/r_edge.cfg")
            zf.write(FIXTURES_DIR / "configs_full" / "sw_access.cfg", arcname="sub/sw_access.cfg")
        zip_res = client.post(
            "/api/labs/import",
            data={"name": "imp-full", "kind": "configs", "router_platform": "frr"},
            files=[("files[]", ("configs.zip", buf.getvalue(), "application/zip"))],
        )
        assert zip_res.status_code == 202
        zip_job_id = zip_res.json()["job_id"]
        with client.websocket_connect(f"/ws/jobs/{zip_job_id}") as ws:
            while True:
                msg = ws.receive_json()
                if msg["type"] == "status":
                    assert msg["status"] == "succeeded"
                    assert msg["result"]["unsupported_count"] > 0
                    break


def test_import_pkt_missing_tool_and_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: set())
    labs_dir = _seed_labs(tmp_path)
    pkt_bytes = (FIXTURES_DIR / "branch_ospf.pkt").read_bytes()
    app = create_app(db_path=tmp_path / "dash.db", labs_dir=labs_dir, static_dir=None)

    with TestClient(app) as client:
        monkeypatch.setattr(labs_router, "pkt_cli_installed", lambda: False)
        missing = client.post(
            "/api/labs/import",
            data={"name": "imp-pkt", "kind": "pkt", "router_platform": "frr"},
            files=[("files[]", ("branch_ospf.pkt", pkt_bytes, "application/octet-stream"))],
        )
        assert missing.status_code == 424
        assert missing.json()["error"]["code"] == "pkt_tool_missing"
        assert "packet-tracer-pkt-format" in missing.json()["error"]["message"]

        if shutil.which("pkt") is None:
            monkeypatch.setattr(labs_router, "pkt_cli_installed", lambda: True)
            monkeypatch.setattr(
                labs_router,
                "import_pkt",
                lambda pkt_file, lab_name, labs_dir, router_platform="frr": (
                    labs_router.import_config_dir(
                        FIXTURES_DIR / "configs",
                        lab_name,
                        labs_dir=labs_dir,
                        router_platform=router_platform,
                    )
                ),
            )
        ok = client.post(
            "/api/labs/import",
            data={"name": "imp-pkt", "kind": "pkt", "router_platform": "frr"},
            files=[("files[]", ("branch_ospf.pkt", pkt_bytes, "application/octet-stream"))],
        )
        assert ok.status_code == 202
        job_id = ok.json()["job_id"]
        with client.websocket_connect(f"/ws/jobs/{job_id}") as ws:
            while True:
                msg = ws.receive_json()
                if msg["type"] == "status":
                    assert msg["status"] == "succeeded"
                    assert msg["result"]["name"] == "imp-pkt"
                    break


def test_import_rejects_zip_traversal_and_oversized_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: set())
    labs_dir = _seed_labs(tmp_path)
    app = create_app(db_path=tmp_path / "dash.db", labs_dir=labs_dir, static_dir=None)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../evil.cfg", "hostname evil\n")

    with TestClient(app) as client:
        trav = client.post(
            "/api/labs/import",
            data={"name": "bad-zip", "kind": "configs"},
            files=[("files[]", ("evil.zip", buf.getvalue(), "application/zip"))],
        )
        assert trav.status_code == 400
        assert trav.json()["error"]["code"] == "invalid_input"

        monkeypatch.setattr(labs_router, "MAX_IMPORT_BYTES", 16)
        big = client.post(
            "/api/labs/import",
            data={"name": "big-cfg", "kind": "configs"},
            files=[("files[]", ("r1.cfg", b"hostname r1\n" * 10, "text/plain"))],
        )
        assert big.status_code == 413
        assert big.json()["error"]["code"] == "too_large"


def test_other_lab_running_409_on_lab_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sample_running = {
        "clab-netlab-r1",
        "clab-netlab-r2",
        "clab-netlab-r3",
        "clab-netlab-r4",
        "clab-netlab-sw1",
        "clab-netlab-ap1",
        "clab-netlab-h1",
        "clab-netlab-h2",
        "clab-netlab-h3",
        "clab-netlab-h4",
    }
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: sample_running)
    labs_dir = _seed_labs(tmp_path)
    app = create_app(
        db_path=tmp_path / "dash.db",
        labs_dir=labs_dir,
        runner=FakeProcessRunner(),
        static_dir=None,
    )
    with TestClient(app) as client:
        assert client.put("/api/labs/active", json={"name": "branch"}).status_code == 200
        res = client.post("/api/lab/up")
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "other_lab_running"
        assert res.json()["error"]["details"]["running_lab"] == "sample"


def test_dashboard_port_in_use_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        monkeypatch.setenv("NETLAB_HOST", "127.0.0.1")
        monkeypatch.setenv("NETLAB_PORT", str(port))
        code = dashboard_main.main()
    captured = capsys.readouterr()
    assert code != 0
    assert f"Port {port} is already in use by another program" in captured.err
    assert f"make dashboard PORT={port + 1}" in captured.err


def test_dashboard_non_default_port_prints_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]

    called: dict[str, object] = {}

    def fake_uvicorn_run(app_path: str, host: str, port: int) -> None:
        called["app_path"] = app_path
        called["host"] = host
        called["port"] = port

    monkeypatch.setenv("NETLAB_HOST", "127.0.0.1")
    monkeypatch.setenv("NETLAB_PORT", str(free_port))
    monkeypatch.setattr(dashboard_main.uvicorn, "run", fake_uvicorn_run)
    code = dashboard_main.main()
    captured = capsys.readouterr()
    assert code == 0
    assert f"netlab dashboard: http://127.0.0.1:{free_port}" in captured.out
    assert called == {
        "app_path": "netlab.dashboard.app:app",
        "host": "127.0.0.1",
        "port": free_port,
    }


def test_lab_positions_put_merge_delete_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NETLAB_LAB", "sample")
    monkeypatch.setattr(lab_store, "list_running_containers", lambda: set())
    labs_dir = _seed_labs(tmp_path)
    exp_path = labs_dir / "sample" / "expectations.yml"
    exp_path.write_text(
        "---\n"
        "# top comment\n"
        "hosts:\n"
        "  h1: 10.1.1.10/24  # inline host comment\n"
        "  h2: 10.1.4.10/24\n"
        "\n"
        "positions:\n"
        "  r1: {x: 10, y: 20}\n"
        "  r2: {x: 30, y: 40}\n"
        "\n"
        "# reachability section\n"
        "reachability:\n"
        "  - {src: h1, dst: h2, expect: allow, protocol: icmp}\n",
        encoding="utf-8",
    )

    app = create_app(db_path=tmp_path / "dash.db", labs_dir=labs_dir, static_dir=None)
    with TestClient(app) as client:
        missing_lab = client.put(
            "/api/labs/nonexistent/positions",
            json={"positions": {"r1": {"x": 100, "y": 200}}},
        )
        assert missing_lab.status_code == 404
        assert missing_lab.json()["error"]["code"] == "lab_not_found"

        unknown_node = client.put(
            "/api/labs/sample/positions",
            json={"positions": {"bogus": {"x": 100, "y": 200}}},
        )
        assert unknown_node.status_code == 422
        assert unknown_node.json()["error"]["code"] == "unknown_node"
        assert unknown_node.json()["error"]["details"]["unknown_nodes"] == ["bogus"]

        partial = client.put(
            "/api/labs/sample/positions",
            json={"positions": {"r1": {"x": 200, "y": 120}}},
        )
        assert partial.status_code == 200
        body = partial.json()
        assert body["lab"] == "sample"
        assert body["positions"] == {
            "r1": {"x": 200.0, "y": 120.0},
            "r2": {"x": 30.0, "y": 40.0},
        }

        lab_state = client.get("/api/lab")
        assert lab_state.status_code == 200
        by_name = {n["name"]: n["position"] for n in lab_state.json()["nodes"]}
        assert by_name["r1"] == {"x": 200.0, "y": 120.0}
        assert by_name["r2"] == {"x": 30.0, "y": 40.0}

        saved_text = exp_path.read_text(encoding="utf-8")
        assert "# top comment" in saved_text
        assert "# inline host comment" in saved_text
        assert "# reachability section" in saved_text
        assert saved_text.index("hosts:") < saved_text.index("positions:")
        assert saved_text.index("positions:") < saved_text.index("reachability:")

        del_missing = client.delete("/api/labs/nonexistent/positions")
        assert del_missing.status_code == 404

        deleted = client.delete("/api/labs/sample/positions")
        assert deleted.status_code == 204

        after_del = client.get("/api/lab")
        assert after_del.status_code == 200
        by_name_after = {n["name"]: n["position"] for n in after_del.json()["nodes"]}
        assert by_name_after["r1"] is None
        assert by_name_after["r2"] is None

        deleted_text = exp_path.read_text(encoding="utf-8")
        assert "positions:" not in deleted_text
        assert "# top comment" in deleted_text
        assert "# reachability section" in deleted_text
