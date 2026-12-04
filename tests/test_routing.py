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


def test_ospf_adjacencies_full(adjacencies: list[ExpectedAdjacency]) -> None:
    def all_full() -> bool:
        by_router: dict[str, list[ExpectedAdjacency]] = {}
        for adj in adjacencies:
            by_router.setdefault(adj.router, []).append(adj)
        for router, expected in by_router.items():
            neighbors = {(n.neighbor_id, n.interface): n.state for n in get_ospf_neighbors(router)}
            for adj in expected:
                state = neighbors.get((adj.peer_router_id, adj.interface), "")
                if not state.startswith("Full"):
                    return False
        return True

    assert wait_until(all_full, timeout=45.0)


def test_routing_table_reachability(routers: dict[str, RouterSpec]) -> None:
    loopbacks = expected_loopbacks(routers)
    lans = expected_lans(routers)

    def all_reachable() -> bool:
        for router_name in routers:
            routes = get_routes(router_name)
            for peer_name, loopback in loopbacks.items():
                if peer_name == router_name:
                    continue
                if not any(e.selected for e in routes.get(loopback, [])):
                    return False
            for lan in lans:
                if not any(e.selected for e in routes.get(lan, [])):
                    return False
        return True

    assert wait_until(all_reachable, timeout=30.0)


def test_h1_pings_h2() -> None:
    assert wait_until(lambda: ping("h1", H1_TARGET_IP, count=2, timeout=2), timeout=20.0)


def test_primary_path_via_r2() -> None:
    assert wait_until(lambda: R2_P2P_IP in _selected_nexthop_ips("r1", H2_LAN_PREFIX), timeout=20.0)
    trace = traceroute("h1", H1_TARGET_IP)
    assert R2_P2P_IP in trace
    assert R3_P2P_IP not in trace


def test_failover_via_r3(restore_r1_r2_link: None) -> None:
    set_link_state("r1", "eth1", up=False)
    assert wait_until(lambda: not get_interfaces("r1")["eth1"].oper_up, timeout=10.0)
    assert wait_until(lambda: R3_P2P_IP in _selected_nexthop_ips("r1", H2_LAN_PREFIX), timeout=45.0)
    assert wait_until(lambda: ping("h1", H1_TARGET_IP, count=2, timeout=2), timeout=15.0)
