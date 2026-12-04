import json
import os
import subprocess
import sys
import time

import httpx


def _wait_ready(client: httpx.Client, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            resp = client.get("/api/lab")
            if resp.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError("Dashboard server failed to become ready")


def _print_section(title: str, payload: object) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(payload, indent=2))


def main() -> int:
    host = os.environ.get("NETLAB_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = os.environ.get("NETLAB_PORT", "8080").strip() or "8080"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "netlab.dashboard.app:app",
            "--host",
            host,
            "--port",
            port,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        with httpx.Client(base_url=f"http://{host}:{port}", timeout=60.0) as client:
            _wait_ready(client)

            lab_resp = client.get("/api/lab")
            lab_resp.raise_for_status()
            lab = lab_resp.json()
            assert lab["running"] is True, f"Expected lab running=True, got {lab}"
            assert len(lab["nodes"]) == 11, f"Expected 11 nodes, got {len(lab['nodes'])}"
            assert len(lab["links"]) == 11, f"Expected 11 links, got {len(lab['links'])}"
            _print_section("GET /api/lab", lab)

            ap_resp = client.get("/api/aps/ap1/wireless")
            ap_resp.raise_for_status()
            ap_data = ap_resp.json()
            assert ap_data["ap"] == "ap1"
            assert ap_data["radio_emulation_supported"] is False
            assert [s["name"] for s in ap_data["ssids"]] == ["Corp-Users", "Corp-Guest"]
            _print_section("GET /api/aps/ap1/wireless", ap_data)

            sw_vlans_resp = client.get("/api/switches/sw1/vlans")
            sw_vlans_resp.raise_for_status()
            sw_vlans = sw_vlans_resp.json()
            assert [v["vlan_id"] for v in sw_vlans["vlans"]] == [10, 20, 30]
            _print_section("GET /api/switches/sw1/vlans", sw_vlans)

            sw_mac_resp = client.get("/api/switches/sw1/mac-table")
            sw_mac_resp.raise_for_status()
            _print_section("GET /api/switches/sw1/mac-table", sw_mac_resp.json())

            nbr: dict[str, object] = {}
            nbr_deadline = time.monotonic() + 45.0
            while time.monotonic() < nbr_deadline:
                nbr_resp = client.get("/api/routers/r1/ospf-neighbors")
                nbr_resp.raise_for_status()
                nbr = nbr_resp.json()
                neighbors = nbr.get("neighbors", [])
                if (
                    isinstance(neighbors, list)
                    and len(neighbors) == 2
                    and all(str(n.get("state", "")).startswith("Full") for n in neighbors)
                ):
                    break
                time.sleep(1.0)
            assert nbr.get("router") == "r1"
            assert len(nbr.get("neighbors", [])) == 2, f"Expected 2 neighbors on r1, got {nbr}"
            _print_section("GET /api/routers/r1/ospf-neighbors", nbr)

            test_start = client.post("/api/tests/run")
            test_start.raise_for_status()
            test_job = test_start.json()
            _print_section("POST /api/tests/run", test_job)

            job_id = test_job["job_id"]
            run_id = test_job["run_id"]
            deadline = time.monotonic() + 120.0
            job_data: dict[str, object] = {}
            while time.monotonic() < deadline:
                job_resp = client.get(f"/api/jobs/{job_id}")
                job_resp.raise_for_status()
                job_data = job_resp.json()
                if job_data["status"] in ("succeeded", "failed"):
                    break
                time.sleep(1.0)
            assert job_data.get("status") == "succeeded", f"Test job failed: {job_data}"

            run_resp = client.get(f"/api/tests/runs/{run_id}")
            run_resp.raise_for_status()
            run_data = run_resp.json()
            assert run_data["status"] == "passed", f"Test run not passed: {run_data}"
            assert run_data["total"] >= 10 and run_data["failed"] == 0
            _print_section(f"GET /api/tests/runs/{run_id}", run_data)

            route_deadline = time.monotonic() + 20.0
            while time.monotonic() < route_deadline:
                routes_resp = client.get("/api/routers/r1/routes")
                routes_resp.raise_for_status()
                entries = routes_resp.json().get("routes", {}).get("10.1.4.0/24", [])
                if any(
                    entry.get("selected")
                    and any(
                        nh.get("active") and nh.get("ip") == "10.0.0.1"
                        for nh in entry.get("nexthops", [])
                    )
                    for entry in entries
                ):
                    break
                time.sleep(0.5)

            chaos_resp = client.post(
                "/api/chaos/convergence",
                json={"link_id": "r1-eth1--r2-eth1", "restore": True, "timeout_seconds": 45.0},
            )
            if chaos_resp.is_error:
                print(f"Chaos error ({chaos_resp.status_code}): {chaos_resp.text}")
            chaos_resp.raise_for_status()
            chaos_data = chaos_resp.json()
            assert chaos_data["status"] == "succeeded", f"Chaos failed: {chaos_data}"
            assert chaos_data["restored"] is True, f"Link not restored: {chaos_data}"
            assert chaos_data["convergence_ms"] is not None
            _print_section("POST /api/chaos/convergence", chaos_data)

            runs_resp = client.get("/api/chaos/runs")
            runs_resp.raise_for_status()
            runs_data = runs_resp.json()
            assert len(runs_data["runs"]) >= 1
            _print_section("GET /api/chaos/runs", runs_data)
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
