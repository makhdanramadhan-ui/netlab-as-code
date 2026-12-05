from ipaddress import ip_interface

import pytest

from netlab import (
    ExpectedAdjacency,
    RouterSpec,
    expected_lans,
    expected_loopbacks,
    get_bfd_peers,
    get_interfaces,
    get_ospf_neighbors,
    get_routes,
)
from tests.conftest import wait_until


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
                    if not iface.address:
                        continue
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


def test_bfd_sessions_up(routers: dict[str, RouterSpec]) -> None:
    if len(routers) <= 1:
        pytest.skip("Standalone single-device inventory has no BFD peers")
    expected_links: list[tuple[str, str]] = [
        (router_name, iface.name)
        for router_name, spec in routers.items()
        for iface in spec.interfaces
        if iface.bfd is not None and iface.bfd.enabled
    ]
    if not expected_links:
        pytest.skip("No BFD-enabled interfaces in current lab")

    last_missing: list[str] = []

    def all_bfd_up() -> bool:
        missing: list[str] = []
        by_router: dict[str, list[str]] = {}
        for router_name, iface_name in expected_links:
            by_router.setdefault(router_name, []).append(iface_name)
        for router_name, iface_names in by_router.items():
            peers = get_bfd_peers(router_name)
            up_ifaces = {p.interface for p in peers if p.status == "up"}
            for iface_name in iface_names:
                if iface_name not in up_ifaces:
                    missing.append(f"{router_name}:{iface_name} peers={peers}")
        last_missing[:] = missing
        return not missing

    assert wait_until(all_bfd_up, timeout=30.0), f"BFD sessions not up: {last_missing}"
