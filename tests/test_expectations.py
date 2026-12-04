import re
import subprocess
import time
from ipaddress import ip_interface

import pytest

from netlab import (
    RouterSpec,
    SwitchSpec,
    get_interfaces,
    get_ospf_neighbors,
    get_vlans,
    load_expectations,
    ping,
    resolve_host_ip,
    set_link_state,
    traceroute,
)
from netlab.docker import container_name
from netlab.expectations import (
    FailoverExpectation,
    LabExpectations,
    PathExpectation,
    ReachabilityExpectation,
    VlanExpectation,
)
from tests.conftest import wait_until

_HOP_IP_RE = re.compile(r"^\s*\d+\s+(\d+\.\d+\.\d+\.\d+)")


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    exp = load_expectations()
    if "reach_case" in metafunc.fixturenames:
        metafunc.parametrize(
            "reach_case",
            exp.reachability,
            ids=[c.test_id for c in exp.reachability],
        )
    if "path_case" in metafunc.fixturenames:
        metafunc.parametrize(
            "path_case",
            exp.paths,
            ids=[c.test_id for c in exp.paths],
        )
    if "failover_case" in metafunc.fixturenames:
        metafunc.parametrize(
            "failover_case",
            exp.failover,
            ids=[c.test_id for c in exp.failover],
        )
    if "vlan_case" in metafunc.fixturenames:
        metafunc.parametrize(
            "vlan_case",
            exp.vlans,
            ids=[c.test_id for c in exp.vlans],
        )


@pytest.fixture(scope="session")
def expectations() -> LabExpectations:
    return load_expectations()


def _router_ip_map(routers: dict[str, RouterSpec]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for name, spec in routers.items():
        mapping[str(ip_interface(spec.loopback).ip)] = name
        for iface in spec.interfaces:
            if iface.address:
                mapping[str(ip_interface(iface.address).ip)] = name
            for sub in iface.subinterfaces:
                mapping[str(ip_interface(sub.address).ip)] = name
    return mapping


def _trace_routers(src: str, dst_ip: str, ip_to_router: dict[str, str]) -> list[str]:
    out = traceroute(src, dst_ip)
    hops: list[str] = []
    for line in out.splitlines():
        match = _HOP_IP_RE.match(line)
        if not match:
            continue
        router_name = ip_to_router.get(match.group(1))
        if router_name and (not hops or hops[-1] != router_name):
            hops.append(router_name)
    return hops


def _probe_tcp(src: str, dst_ip: str, port: int, timeout: int = 2) -> bool:
    res = subprocess.run(
        [
            "docker",
            "exec",
            container_name(src),
            "nc",
            "-z",
            "-w",
            str(timeout),
            dst_ip,
            str(port),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def _probe_udp(src: str, dst_ip: str, port: int, timeout: int = 2) -> str:
    res = subprocess.run(
        [
            "docker",
            "exec",
            container_name(src),
            "sh",
            "-c",
            f"printf 'netlab-probe\\n' | nc -u -w {timeout} {dst_ip} {port}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    combined = f"{res.stdout}\n{res.stderr}".lower()
    if "refused" in combined:
        return "refused"
    if res.returncode == 0 and res.stdout.strip():
        return "responded"
    return "timeout"


def test_reachability(
    reach_case: ReachabilityExpectation,
    has_lab_hosts: bool,
    expectations: LabExpectations,
) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    dst_ip = resolve_host_ip(reach_case.dst, expectations)
    if reach_case.protocol == "icmp":
        if reach_case.expect == "allow":
            assert wait_until(
                lambda: ping(reach_case.src, dst_ip, count=2, timeout=2),
                timeout=20.0,
            ), f"Expected {reach_case.src} -> {dst_ip} ICMP to succeed"
        else:
            assert not ping(reach_case.src, dst_ip, count=2, timeout=1), (
                f"Expected {reach_case.src} -> {dst_ip} ICMP to be denied"
            )
    elif reach_case.protocol == "tcp":
        assert reach_case.port is not None
        port = reach_case.port
        if reach_case.expect == "allow":
            assert wait_until(lambda: _probe_tcp(reach_case.src, dst_ip, port), timeout=15.0), (
                f"Expected {reach_case.src} -> {dst_ip}:{port}/tcp to be allowed"
            )
        else:
            assert not _probe_tcp(reach_case.src, dst_ip, port), (
                f"Expected {reach_case.src} -> {dst_ip}:{port}/tcp to be denied"
            )
    else:
        assert reach_case.port is not None
        port = reach_case.port
        if reach_case.expect == "allow":
            assert wait_until(
                lambda: _probe_udp(reach_case.src, dst_ip, port) == "responded", timeout=15.0
            ), f"Expected {reach_case.src} -> {dst_ip}:{port}/udp to be allowed"
        else:
            assert _probe_udp(reach_case.src, dst_ip, port) == "timeout", (
                f"Expected {reach_case.src} -> {dst_ip}:{port}/udp to be denied"
            )


def test_paths(
    path_case: PathExpectation,
    routers: dict[str, RouterSpec],
    has_lab_hosts: bool,
    expectations: LabExpectations,
) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    dst_ip = resolve_host_ip(path_case.dst, expectations)
    ip_to_router = _router_ip_map(routers)
    observed: list[str] = []

    def matches() -> bool:
        observed[:] = _trace_routers(path_case.src, dst_ip, ip_to_router)
        return observed == path_case.routers

    assert wait_until(matches, timeout=20.0), (
        f"Path {path_case.src}->{path_case.dst}: expected {path_case.routers}, got {observed}"
    )


def test_failover(
    failover_case: FailoverExpectation,
    routers: dict[str, RouterSpec],
    has_lab_hosts: bool,
    expectations: LabExpectations,
) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    dst_ip = resolve_host_ip(failover_case.dst, expectations)
    ip_to_router = _router_ip_map(routers)
    left, right = failover_case.cut_link.split("--", 1)
    node_a, iface_a = left.split("-", 1)
    node_b, _iface_b = right.split("-", 1)
    peer_id = routers[node_b].router_id if node_b in routers else None

    t0 = time.monotonic()
    set_link_state(node_a, iface_a, up=False)
    try:
        assert wait_until(lambda: not get_interfaces(node_a)[iface_a].oper_up, timeout=10.0)
        conv_timeout = failover_case.max_convergence_s or 45.0
        observed: list[str] = []

        def converged() -> bool:
            observed[:] = _trace_routers(failover_case.src, dst_ip, ip_to_router)
            return observed == failover_case.expected_path

        assert wait_until(converged, timeout=conv_timeout), (
            f"Failover path {failover_case.src}->{failover_case.dst}: "
            f"expected {failover_case.expected_path}, got {observed}"
        )
        assert wait_until(lambda: ping(failover_case.src, dst_ip, count=2, timeout=2), timeout=15.0)
        elapsed = time.monotonic() - t0
        if failover_case.max_convergence_s is not None:
            assert elapsed <= failover_case.max_convergence_s
    finally:
        set_link_state(node_a, iface_a, up=True)
        wait_until(lambda: get_interfaces(node_a)[iface_a].oper_up, timeout=15.0)
        if peer_id:
            wait_until(
                lambda: any(
                    n.neighbor_id == peer_id and n.state.startswith("Full")
                    for n in get_ospf_neighbors(node_a)
                ),
                timeout=45.0,
            )


def test_vlans(
    vlan_case: VlanExpectation,
    switches: dict[str, SwitchSpec],
    has_lab_hosts: bool,
) -> None:
    if not switches:
        pytest.skip("No switches in current inventory")
    sw_name = vlan_case.switch or next(iter(switches))
    assert sw_name in switches, f"Unknown switch '{sw_name}'"
    vlans = {v.vlan_id: v for v in get_vlans(sw_name)}
    assert vlan_case.vlan_id in vlans, f"VLAN {vlan_case.vlan_id} missing on {sw_name}"
    if vlan_case.port:
        entry = vlans[vlan_case.vlan_id]
        assert vlan_case.port in entry.untagged or vlan_case.port in entry.tagged, (
            f"Port '{vlan_case.port}' not a member of VLAN {vlan_case.vlan_id} on {sw_name}"
        )
    if has_lab_hosts and vlan_case.gateway:
        assert wait_until(
            lambda: ping(vlan_case.host, vlan_case.gateway or "", count=2, timeout=2),
            timeout=20.0,
        )
