from ipaddress import ip_interface

import pytest

from netlab import (
    ExpectedAdjacency,
    RouterSpec,
    expected_lans,
    expected_loopbacks,
    get_interfaces,
    get_ospf_neighbors,
    get_routes,
    ping,
    set_link_state,
    traceroute,
)
from tests.conftest import wait_until

H1_TARGET_IP = "10.1.4.10"
H2_LAN_PREFIX = "10.1.4.0/24"
R2_P2P_IP = "10.0.0.1"
R3_P2P_IP = "10.0.0.3"


def _selected_nexthop_ips(router: str, prefix: str) -> set[str]:
    entries = get_routes(router).get(prefix, [])
    ips: set[str] = set()
    for entry in entries:
        if entry.selected:
            for nh in entry.nexthops:
                if nh.active and nh.ip:
                    ips.add(nh.ip)
    return ips


def test_ospf_adjacencies_full(
    routers: dict[str, RouterSpec],
    adjacencies: list[ExpectedAdjacency],
) -> None:
    for router_name, spec in routers.items():
        assert len(spec.interfaces) > 0, f"Router '{router_name}' has no interfaces configured"

    if not adjacencies:
        for router_name in routers:
            get_ospf_neighbors(router_name)
            ifaces = get_interfaces(router_name)
            for iface in routers[router_name].interfaces:
                assert iface.name in ifaces and ifaces[iface.name].oper_up
        return

    last_missing: list[str] = []

    def all_full() -> bool:
        missing: list[str] = []
        by_router: dict[str, list[ExpectedAdjacency]] = {}
        for adj in adjacencies:
            by_router.setdefault(adj.router, []).append(adj)
        for router, expected in by_router.items():
            raw_neighbors = get_ospf_neighbors(router)
            neighbors = {(n.neighbor_id, n.interface): n.state for n in raw_neighbors}
            for adj in expected:
                state = neighbors.get((adj.peer_router_id, adj.interface), "")
                if not state.startswith("Full"):
                    missing.append(
                        f"{router}:{adj.interface}->{adj.peer_router_id} "
                        f"got={state!r} all={raw_neighbors}"
                    )
        last_missing[:] = missing
        return not missing

    assert wait_until(all_full, timeout=45.0), f"OSPF adjacencies not Full: {last_missing}"


def test_routing_table_reachability(
    routers: dict[str, RouterSpec],
    has_lab_hosts: bool,
) -> None:
    loopbacks = expected_loopbacks(routers)
    lans = expected_lans(routers) if has_lab_hosts else []

    def all_reachable() -> bool:
        for router_name, spec in routers.items():
            if not spec.interfaces:
                return False
            ifaces = get_interfaces(router_name)
            lo_state = ifaces.get("lo")
            if lo_state is None or spec.loopback not in lo_state.addresses:
                return False
            for iface in spec.interfaces:
                st = ifaces.get(iface.name)
                if st is None or not st.oper_up:
                    return False
                if iface.address and iface.address not in st.addresses:
                    return False
                for sub in iface.subinterfaces:
                    sub_name = f"{iface.name}.{sub.vlan_id}"
                    sub_st = ifaces.get(sub_name)
                    if sub_st is None or not sub_st.oper_up or sub.address not in sub_st.addresses:
                        return False

            routes = get_routes(router_name)
            if len(routers) == 1:
                for iface in spec.interfaces:
                    net = str(ip_interface(iface.address).network)
                    if not any(e.selected for e in routes.get(net, [])):
                        return False
            for peer_name, loopback in loopbacks.items():
                if peer_name == router_name and len(routers) > 1:
                    continue
                if not any(e.selected for e in routes.get(loopback, [])):
                    return False
            for lan in lans:
                if not any(e.selected for e in routes.get(lan, [])):
                    return False
        return True

    assert wait_until(all_reachable, timeout=30.0)


def test_h1_pings_h2(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(lambda: ping("h1", H1_TARGET_IP, count=2, timeout=2), timeout=20.0)


def test_primary_path_via_r2(has_lab_hosts: bool) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    assert wait_until(lambda: R2_P2P_IP in _selected_nexthop_ips("r1", H2_LAN_PREFIX), timeout=20.0)
    trace = traceroute("h1", H1_TARGET_IP)
    assert R2_P2P_IP in trace
    assert R3_P2P_IP not in trace


def test_failover_via_r3(has_lab_hosts: bool, restore_r1_r2_link: None) -> None:
    if not has_lab_hosts:
        pytest.skip("Lab host containers not present in device inventory")
    set_link_state("r1", "eth1", up=False)
    assert wait_until(lambda: not get_interfaces("r1")["eth1"].oper_up, timeout=10.0)
    assert wait_until(lambda: R3_P2P_IP in _selected_nexthop_ips("r1", H2_LAN_PREFIX), timeout=45.0)
    assert wait_until(lambda: ping("h1", H1_TARGET_IP, count=2, timeout=2), timeout=15.0)
