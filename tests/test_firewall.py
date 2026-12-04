import socket
import subprocess
import time

import pytest

from netlab import (
    RouterSpec,
    get_driver,
    load_firewall_policy,
    render_routeros_firewall,
)
from netlab.drivers.routeros import RouterOSDriver
from netlab.firewall import DEFAULT_FIREWALL_FILE
from tests.conftest import wait_until

H1_IP = "10.1.1.10"
H4_IP = "10.1.20.10"
R1_USERS_IP = "10.1.1.1"
R3_CORE_IP = "10.0.0.3"


def _probe_tcp_from_container(container: str, host: str, port: int, timeout: float = 2.0) -> str:
    wait_secs = max(1, int(round(timeout)))
    start = time.monotonic()
    res = subprocess.run(
        [
            "docker",
            "exec",
            f"clab-netlab-{container}",
            "nc",
            "-z",
            "-v",
            "-w",
            str(wait_secs),
            host,
            str(port),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    elapsed = time.monotonic() - start
    if res.returncode == 0:
        return "connected"
    combined = f"{res.stdout}\n{res.stderr}".lower()
    if "refused" in combined:
        return "refused"
    if "timed out" in combined or "timeout" in combined or elapsed >= timeout * 0.75:
        return "timeout"
    return f"error:{combined.strip()}"


def _http_get_from_container(
    container: str, host: str, port: int = 80, timeout: float = 3.0
) -> str:
    wait_secs = max(1, int(round(timeout)))
    res = subprocess.run(
        [
            "docker",
            "exec",
            f"clab-netlab-{container}",
            "curl",
            "-sS",
            "-i",
            "--max-time",
            str(wait_secs),
            f"http://{host}:{port}/",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return ""
    lines = res.stdout.splitlines()
    return lines[0].strip() if lines else ""


def _probe_udp_from_container(container: str, host: str, port: int, timeout: float = 1.5) -> str:
    wait_secs = max(1, int(round(timeout)))
    res = subprocess.run(
        [
            "docker",
            "exec",
            f"clab-netlab-{container}",
            "sh",
            "-c",
            f"printf 'netlab-probe\\n' | nc -u -w {wait_secs} {host} {port}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    combined = f"{res.stdout}\n{res.stderr}".lower()
    if "refused" in combined:
        return "refused"
    return "timeout"


def test_service_host_listening(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(
        lambda: _probe_tcp_from_container("h4", "127.0.0.1", 80) == "connected",
        timeout=15.0,
    )
    assert wait_until(
        lambda: _probe_tcp_from_container("h4", "127.0.0.1", 22) == "connected",
        timeout=15.0,
    )
    assert _probe_tcp_from_container("h4", "127.0.0.1", 8081) == "refused"


def test_users_allowed_http_and_return_traffic(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(
        lambda: _http_get_from_container("h1", H4_IP, 80).startswith("HTTP/1."),
        timeout=15.0,
    )
    assert _http_get_from_container("h3", H4_IP, 80).startswith("HTTP/1.")


def test_users_denied_ssh_times_out(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert _probe_tcp_from_container("h1", H4_IP, 22, timeout=2.0) == "timeout"
    assert _probe_tcp_from_container("h3", H4_IP, 22, timeout=2.0) == "timeout"


def test_default_deny_and_stateful_return_only(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert _probe_tcp_from_container("h1", H4_IP, 8080, timeout=1.5) == "timeout"
    assert _probe_udp_from_container("h1", H4_IP, 9999, timeout=1.5) == "timeout"
    assert _probe_tcp_from_container("h4", H1_IP, 80, timeout=1.5) == "timeout"


def test_management_access_restricted_to_admin_host(
    routers: dict[str, RouterSpec],
    has_lab_hosts: bool,
) -> None:
    if "r3" in routers:
        drv = get_driver("r3")
        assert isinstance(drv, RouterOSDriver)
        with socket.create_connection((drv.host, drv.port), timeout=3.0):
            pass
        policy = load_firewall_policy(DEFAULT_FIREWALL_FILE)
        expected = render_routeros_firewall(policy, routers["r3"])
        assert len(expected) > 0

    if not has_lab_hosts:
        return

    assert _probe_tcp_from_container("h1", R1_USERS_IP, 22, timeout=1.5) == "timeout"
    assert _probe_tcp_from_container("h1", R3_CORE_IP, 8728, timeout=1.5) == "timeout"
    assert _probe_tcp_from_container("h1", R3_CORE_IP, 22, timeout=1.5) == "timeout"
