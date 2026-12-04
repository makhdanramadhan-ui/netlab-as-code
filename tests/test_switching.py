import subprocess

import pytest

from netlab import (
    SwitchSpec,
    get_mac_table,
    get_vlans,
    ping,
    traceroute,
)
from tests.conftest import wait_until

VLAN10_GW = "10.1.1.1"
VLAN20_GW = "10.1.20.1"
VLAN30_GW = "10.1.30.1"
H1_IP = "10.1.1.10"
H2_IP = "10.1.4.10"
H3_IP = "10.1.1.11"
H4_IP = "10.1.20.10"
H5_IP = "10.1.30.10"


def _tcp_open(container: str, host: str, port: int) -> bool:
    script = (
        "import socket, sys\n"
        "with socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=2):\n"
        "    pass\n"
    )
    res = subprocess.run(
        ["docker", "exec", f"clab-netlab-{container}", "python3", "-c", script, host, str(port)],
        capture_output=True,
        check=False,
    )
    return res.returncode == 0


def test_switch_vlan_membership(switches: dict[str, SwitchSpec]) -> None:
    if not switches:
        pytest.skip("No switches in current inventory")
    for sw_name, spec in switches.items():
        vlans = {v.vlan_id: v for v in get_vlans(sw_name)}
        for expected in spec.vlans:
            assert expected.id in vlans, f"VLAN {expected.id} missing on {sw_name}"
            entry = vlans[expected.id]
            expected_tagged = sorted(
                p.name for p in spec.ports if p.mode == "trunk" and expected.id in p.allowed_vlans
            )
            expected_untagged = sorted(
                p.name for p in spec.ports if p.mode == "access" and p.access_vlan == expected.id
            )
            assert sorted(entry.tagged) == expected_tagged
            assert sorted(entry.untagged) == expected_untagged


def test_host_vlan_gateways(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(lambda: ping("h1", VLAN10_GW, count=2, timeout=2), timeout=20.0)
    assert wait_until(lambda: ping("h3", VLAN10_GW, count=2, timeout=2), timeout=20.0)
    assert wait_until(lambda: ping("h4", VLAN20_GW, count=2, timeout=2), timeout=20.0)
    assert wait_until(lambda: ping("h5", VLAN30_GW, count=2, timeout=2), timeout=20.0)


def test_same_vlan_reachability_and_mac_table(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(lambda: ping("h1", H3_IP, count=2, timeout=2), timeout=20.0)
    assert wait_until(
        lambda: any(
            m.vlan_id == 10 and m.interface in {"ether3", "ether4"} for m in get_mac_table("sw1")
        ),
        timeout=15.0,
    )


def test_routed_inter_vlan_reachability(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(lambda: _tcp_open("h1", H4_IP, 80), timeout=20.0)
    assert wait_until(lambda: ping("h4", H2_IP, count=2, timeout=2), timeout=20.0)
    trace = traceroute("h1", H2_IP)
    assert VLAN10_GW in trace


def test_isolated_vlan_blocked(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(lambda: ping("h5", VLAN30_GW, count=2, timeout=2), timeout=15.0)
    assert not ping("h5", H1_IP, count=2, timeout=1)
    assert not ping("h5", H4_IP, count=2, timeout=1)
    assert not ping("h5", H2_IP, count=2, timeout=1)
    assert not ping("h1", H5_IP, count=2, timeout=1)
