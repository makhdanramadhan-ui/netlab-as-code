import re
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from ipaddress import ip_address, ip_interface, ip_network
from pathlib import Path
from typing import Literal

from netlab.dashboard.db import DashboardDB
from netlab.dashboard.errors import ApiError
from netlab.dashboard.jobs import utc_now_iso
from netlab.dashboard.schemas import (
    ApRadioOut,
    ApSsidOut,
    ApWirelessResponse,
    ChaosRunSummary,
    ChaosTargetDefaults,
    ConvergenceRequest,
    ConvergenceResponse,
    LabStatusResponse,
    LinkActionResponse,
    LinkEndpoint,
    LinkStatus,
    NextHopOut,
    NodePositionOut,
    NodeStatus,
    OspfNeighborOut,
    PathSnapshot,
    RouteEntryOut,
    RouterInterfaceOut,
    RouterInterfacesResponse,
    RouterNeighborsResponse,
    RouterNeighborSummary,
    RouterRoutesResponse,
    StateSnapshotEvent,
    SwitchMacOut,
    SwitchMacTableResponse,
    SwitchPortOut,
    SwitchVlanOut,
    SwitchVlansResponse,
    TestCaseResult,
)
from netlab.dashboard.topology import LabGateway, TopologyLink
from netlab.expectations import ExpectationsError, LabExpectations, resolve_host_ip

MIN_DOWN_WINDOW_SECONDS = 1.5
TRACEROUTE_IP_RE = re.compile(r"^\s*\d+\s+(\d+\.\d+\.\d+\.\d+)")


def _safe_interfaces(gateway: LabGateway, node: str) -> dict[str, bool]:
    try:
        ifaces = gateway.get_interfaces(node)
        return {name: state.oper_up for name, state in ifaces.items()}
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return {}


def build_lab_status(gateway: LabGateway) -> LabStatusResponse:
    topo_nodes = gateway.list_topology_nodes()
    topo_links = gateway.list_topology_links()
    routers = gateway.load_routers()
    switches = gateway.load_switches()
    aps = gateway.load_aps()
    router_names = set(routers.keys())
    device_names = router_names | set(switches.keys())

    nodes: list[NodeStatus] = []
    node_states: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(topo_nodes))) as pool:
        runtimes = list(pool.map(lambda n: gateway.get_container_runtime(n.name), topo_nodes))

    for node, runtime in zip(topo_nodes, runtimes, strict=True):
        node_states[node.name] = runtime.state
        port_vlans: dict[str, str] = {}
        ssids: list[ApSsidOut] = []
        if node.name in switches:
            for port in switches[node.name].ports:
                if port.mode == "access" and port.access_vlan is not None:
                    port_vlans[port.name] = f"VLAN {port.access_vlan}"
                elif port.mode == "trunk":
                    vids = ",".join(str(v) for v in port.allowed_vlans)
                    port_vlans[port.name] = f"Trunk {vids}" if vids else "Trunk"
        elif node.name in routers:
            for iface in routers[node.name].interfaces:
                if iface.trunk_vlans:
                    vids = ",".join(str(v) for v in iface.trunk_vlans)
                    port_vlans[iface.name] = f"Trunk {vids}"
        elif node.name in aps:
            ap_spec = aps[node.name]
            vids = ",".join(str(v.id) for v in ap_spec.vlans)
            if vids:
                port_vlans[ap_spec.uplink] = f"Trunk {vids}"
            ssids = [
                ApSsidOut(
                    name=s.name,
                    vlan_id=s.vlan_id,
                    security=s.security,
                    radios=list(s.radios),
                    guest_isolation=s.guest_isolation,
                )
                for s in ap_spec.ssids
            ]

        role: Literal["router", "switch", "ap", "host"] = (
            "router"
            if node.name in router_names
            else "switch"
            if node.name in switches
            else "ap"
            if node.name in aps
            else "host"
        )
        nodes.append(
            NodeStatus(
                name=node.name,
                kind=node.kind,
                image=node.image,
                state=runtime.state,
                management_ip=runtime.management_ip,
                platform=node.platform,
                role=role,
                port_vlans=port_vlans,
                ssids=ssids,
                position=(
                    NodePositionOut(x=node.position[0], y=node.position[1])
                    if node.position is not None
                    else None
                ),
            )
        )

    running_devices = [d_name for d_name in device_names if node_states.get(d_name) == "running"]
    iface_cache: dict[str, dict[str, bool]] = {}
    if running_devices:
        with ThreadPoolExecutor(max_workers=len(running_devices)) as pool:
            results = list(pool.map(lambda r: _safe_interfaces(gateway, r), running_devices))
        iface_cache = dict(zip(running_devices, results, strict=True))

    links: list[LinkStatus] = []
    for link in topo_links:
        a_running = node_states.get(link.a_node) == "running"
        b_running = node_states.get(link.b_node) == "running"
        if not (a_running and b_running):
            link_state: str = "unknown"
        else:
            checks: list[bool] = []
            if link.a_node in device_names:
                a_map = iface_cache.get(link.a_node, {})
                if link.a_interface in a_map:
                    checks.append(a_map[link.a_interface])
            if link.b_node in device_names:
                b_map = iface_cache.get(link.b_node, {})
                if link.b_interface in b_map:
                    checks.append(b_map[link.b_interface])
            if not checks:
                link_state = "unknown"
            elif all(checks):
                link_state = "up"
            else:
                link_state = "down"

        links.append(
            LinkStatus(
                id=link.id,
                endpoints=[
                    LinkEndpoint(node=link.a_node, interface=link.a_interface),
                    LinkEndpoint(node=link.b_node, interface=link.b_interface),
                ],
                state=link_state,  # type: ignore[arg-type]
            )
        )

    any_running = any(n.state == "running" for n in nodes)
    if not any_running:
        for node_status in nodes:
            if node_status.state == "not_found":
                node_status.state = "stopped"
                node_states[node_status.name] = "stopped"

    running = bool(nodes) and all(n.state == "running" for n in nodes)
    return LabStatusResponse(running=running, nodes=nodes, links=links)


def _fetch_neighbor_summary(
    gateway: LabGateway, router_name: str, is_running: bool
) -> RouterNeighborSummary:
    if not is_running:
        return RouterNeighborSummary(router=router_name, full_count=0, total_count=0, neighbors=[])
    try:
        raw_neighbors = gateway.get_ospf_neighbors(router_name)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        raw_neighbors = []
    out = [
        OspfNeighborOut(
            neighbor_id=n.neighbor_id,
            state=n.state,
            interface=n.interface,
            address=n.address,
        )
        for n in raw_neighbors
    ]
    full_count = sum(1 for n in out if n.state.startswith("Full"))
    return RouterNeighborSummary(
        router=router_name,
        full_count=full_count,
        total_count=len(out),
        neighbors=out,
    )


def build_state_snapshot(gateway: LabGateway) -> StateSnapshotEvent:
    lab = build_lab_status(gateway)
    router_names = sorted(gateway.load_routers().keys())
    node_state_map = {n.name: n.state for n in lab.nodes}
    summaries: list[RouterNeighborSummary] = []
    if router_names:
        with ThreadPoolExecutor(max_workers=len(router_names)) as pool:
            summaries = list(
                pool.map(
                    lambda r: _fetch_neighbor_summary(
                        gateway, r, node_state_map.get(r) == "running"
                    ),
                    router_names,
                )
            )

    return StateSnapshotEvent(
        running=lab.running,
        nodes=lab.nodes,
        links=lab.links,
        neighbors=summaries,
    )


def _validate_router(gateway: LabGateway, name: str) -> None:
    routers = gateway.load_routers()
    if name not in routers:
        raise ApiError(
            404,
            "router_not_found",
            f"Unknown router '{name}'",
            details={"known_routers": sorted(routers.keys())},
        )


def get_router_interfaces(gateway: LabGateway, name: str) -> RouterInterfacesResponse:
    routers = gateway.load_routers()
    if name not in routers:
        raise ApiError(
            404,
            "router_not_found",
            f"Unknown router '{name}'",
            details={"known_routers": sorted(routers.keys())},
        )
    spec = routers[name]
    live_ifaces = {}
    try:
        live_ifaces = gateway.get_interfaces(name)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        live_ifaces = {}

    interfaces: list[RouterInterfaceOut] = []
    lo_live = live_ifaces.get("lo")
    interfaces.append(
        RouterInterfaceOut(
            name="lo",
            addresses=list(lo_live.addresses) if lo_live and lo_live.addresses else [spec.loopback],
            admin_up=lo_live.admin_up if lo_live else None,
            oper_up=lo_live.oper_up if lo_live else None,
            ospf_cost=None,
            passive=True,
        )
    )
    for iface_spec in spec.interfaces:
        live = live_ifaces.get(iface_spec.name)
        fallback_addrs = [iface_spec.address] if iface_spec.address else []
        interfaces.append(
            RouterInterfaceOut(
                name=iface_spec.name,
                addresses=list(live.addresses) if live and live.addresses else fallback_addrs,
                admin_up=live.admin_up if live else None,
                oper_up=live.oper_up if live else None,
                ospf_cost=iface_spec.ospf_cost,
                passive=iface_spec.passive,
            )
        )
        for sub in iface_spec.subinterfaces:
            sub_name = f"{iface_spec.name}.{sub.vlan_id}"
            sub_live = live_ifaces.get(sub_name)
            interfaces.append(
                RouterInterfaceOut(
                    name=sub_name,
                    addresses=(
                        list(sub_live.addresses)
                        if sub_live and sub_live.addresses
                        else [sub.address]
                    ),
                    admin_up=sub_live.admin_up if sub_live else None,
                    oper_up=sub_live.oper_up if sub_live else None,
                    ospf_cost=None,
                    passive=sub.passive,
                )
            )
    return RouterInterfacesResponse(
        router=name,
        router_id=spec.router_id,
        loopback=spec.loopback,
        interfaces=interfaces,
    )


def get_router_neighbors(gateway: LabGateway, name: str) -> RouterNeighborsResponse:
    _validate_router(gateway, name)
    try:
        neighbors = gateway.get_ospf_neighbors(name)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
        raise ApiError(
            503,
            "router_unreachable",
            f"Failed to query OSPF neighbors on '{name}'",
            details={"reason": str(exc)},
        ) from exc
    return RouterNeighborsResponse(
        router=name,
        neighbors=[
            OspfNeighborOut(
                neighbor_id=n.neighbor_id,
                state=n.state,
                interface=n.interface,
                address=n.address,
            )
            for n in neighbors
        ],
    )


def _validate_switch(gateway: LabGateway, name: str):
    switches = gateway.load_switches()
    if name not in switches:
        raise ApiError(
            404,
            "switch_not_found",
            f"Unknown switch '{name}'",
            details={"known_switches": sorted(switches.keys())},
        )
    return switches[name]


def get_switch_vlans(gateway: LabGateway, name: str) -> SwitchVlansResponse:
    spec = _validate_switch(gateway, name)
    meta_by_id = {v.id: v for v in spec.vlans}
    try:
        live_vlans = gateway.get_vlans(name)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        live_vlans = []
    try:
        live_ifaces = gateway.get_interfaces(name)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        live_ifaces = {}

    if live_vlans:
        vlan_rows = [
            SwitchVlanOut(
                vlan_id=v.vlan_id,
                name=meta_by_id[v.vlan_id].name if v.vlan_id in meta_by_id else "",
                isolated=meta_by_id[v.vlan_id].isolated if v.vlan_id in meta_by_id else False,
                bridge=v.bridge,
                tagged=list(v.tagged),
                untagged=list(v.untagged),
            )
            for v in live_vlans
        ]
    else:
        vlan_rows = [
            SwitchVlanOut(
                vlan_id=v.id,
                name=v.name,
                isolated=v.isolated,
                bridge="bridge0",
                tagged=[
                    p.name for p in spec.ports if p.mode == "trunk" and v.id in p.allowed_vlans
                ],
                untagged=[
                    p.name for p in spec.ports if p.mode == "access" and p.access_vlan == v.id
                ],
            )
            for v in spec.vlans
        ]

    ports = [
        SwitchPortOut(
            name=p.name,
            mode=p.mode,
            access_vlan=p.access_vlan,
            allowed_vlans=list(p.allowed_vlans),
            admin_up=live_ifaces[p.name].admin_up if p.name in live_ifaces else None,
            oper_up=live_ifaces[p.name].oper_up if p.name in live_ifaces else None,
        )
        for p in spec.ports
    ]
    return SwitchVlansResponse(
        switch=name,
        platform=spec.platform,
        vlans=vlan_rows,
        ports=ports,
    )


def get_switch_mac_table(gateway: LabGateway, name: str) -> SwitchMacTableResponse:
    _validate_switch(gateway, name)
    try:
        entries = gateway.get_mac_table(name)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
        raise ApiError(
            503,
            "switch_unreachable",
            f"Failed to query MAC table on '{name}'",
            details={"reason": str(exc)},
        ) from exc
    return SwitchMacTableResponse(
        switch=name,
        entries=[
            SwitchMacOut(
                mac_address=e.mac_address,
                vlan_id=e.vlan_id,
                interface=e.interface,
                dynamic=e.dynamic,
                local=e.local,
            )
            for e in entries
        ],
    )


def get_ap_wireless(gateway: LabGateway, name: str) -> ApWirelessResponse:
    aps = gateway.load_aps()
    if name not in aps:
        raise ApiError(
            404,
            "ap_not_found",
            f"Unknown access point '{name}'",
            details={"known_aps": sorted(aps.keys())},
        )
    spec = aps[name]
    return ApWirelessResponse(
        ap=spec.name,
        platform=spec.platform,
        country=spec.country,
        uplink=spec.uplink,
        radio_emulation_supported=False,
        limitation_note=(
            "Radio cannot be emulated in containers. Lab verifies configuration rendering "
            "and wired-side VLAN bridging only; over-the-air association requires real hardware."
        ),
        radios=[
            ApRadioOut(
                name=r.name,
                band=r.band,
                channel=r.channel,
                htmode=r.htmode,
            )
            for r in spec.radios
        ],
        ssids=[
            ApSsidOut(
                name=s.name,
                vlan_id=s.vlan_id,
                security=s.security,
                radios=list(s.radios),
                guest_isolation=s.guest_isolation,
            )
            for s in spec.ssids
        ],
    )


def get_router_routes(gateway: LabGateway, name: str) -> RouterRoutesResponse:
    _validate_router(gateway, name)
    try:
        routes = gateway.get_routes(name)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
        raise ApiError(
            503,
            "router_unreachable",
            f"Failed to query routes on '{name}'",
            details={"reason": str(exc)},
        ) from exc
    out: dict[str, list[RouteEntryOut]] = {}
    for prefix, entries in routes.items():
        out[prefix] = [
            RouteEntryOut(
                prefix=entry.prefix,
                protocol=entry.protocol,
                selected=entry.selected,
                metric=entry.metric,
                nexthops=[
                    NextHopOut(ip=nh.ip, interface=nh.interface, active=nh.active)
                    for nh in entry.nexthops
                ],
            )
            for entry in entries
        ]
    return RouterRoutesResponse(router=name, routes=out)


def _find_link(gateway: LabGateway, link_id: str) -> TopologyLink:
    links = gateway.list_topology_links()
    for link in links:
        if link.id == link_id:
            return link
    raise ApiError(
        404,
        "link_not_found",
        f"Unknown link '{link_id}'",
        details={"known_links": [link.id for link in links]},
    )


def set_link_action(gateway: LabGateway, link_id: str, up: bool) -> LinkActionResponse:
    link = _find_link(gateway, link_id)
    router_names = set(gateway.load_routers().keys())
    if link.a_node in router_names:
        target_node, target_iface = link.a_node, link.a_interface
    elif link.b_node in router_names:
        target_node, target_iface = link.b_node, link.b_interface
    else:
        raise ApiError(
            400,
            "invalid_link",
            f"Link '{link_id}' has no router endpoint",
        )
    try:
        gateway.set_link_state(target_node, target_iface, up=up)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
        raise ApiError(
            503,
            "link_command_failed",
            f"Failed to set link '{link_id}' {'up' if up else 'down'}",
            details={"reason": str(exc)},
        ) from exc
    action = "up" if up else "down"
    return LinkActionResponse(
        link_id=link_id,
        node=target_node,
        interface=target_iface,
        action=action,
        state=action,
    )


def _selected_nexthops(
    gateway: LabGateway, router: str, prefix: str
) -> list[tuple[str | None, str]]:
    routes = gateway.get_routes(router)
    result: list[tuple[str | None, str]] = []
    for entry in routes.get(prefix, []):
        if entry.selected:
            for nh in entry.nexthops:
                if nh.active:
                    result.append((nh.ip, nh.interface))
    return result


def _parse_traceroute_hops(output: str) -> list[str]:
    hops: list[str] = []
    for line in output.splitlines():
        match = TRACEROUTE_IP_RE.match(line)
        if match:
            hops.append(match.group(1))
    return hops


def _gateway_expectations(gateway: LabGateway) -> LabExpectations:
    loader = getattr(gateway, "load_expectations", None)
    if callable(loader):
        result = loader()
        if isinstance(result, LabExpectations):
            return result
    return LabExpectations()


def get_chaos_targets(gateway: LabGateway) -> ChaosTargetDefaults:
    hosts = [n.name for n in gateway.list_topology_nodes() if n.role == "host"]
    exp = _gateway_expectations(gateway)
    if exp.failover:
        first = exp.failover[0]
        return ChaosTargetDefaults(
            hosts=hosts,
            default_src=first.src,
            default_dst=first.dst,
            default_link_id=first.cut_link,
        )
    return ChaosTargetDefaults(
        hosts=hosts,
        default_src=hosts[0] if hosts else None,
        default_dst=hosts[1] if len(hosts) > 1 else None,
        default_link_id=None,
    )


def _find_nearest_router(
    gateway: LabGateway, start_node: str, router_names: set[str]
) -> str | None:
    if start_node in router_names:
        return start_node
    adj: dict[str, list[str]] = {}
    for link in gateway.list_topology_links():
        adj.setdefault(link.a_node, []).append(link.b_node)
        adj.setdefault(link.b_node, []).append(link.a_node)
    visited = {start_node}
    queue = deque([start_node])
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, []):
            if nxt in router_names:
                return nxt
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return None


def _resolve_target_prefix(gateway: LabGateway, dst_ip: str) -> str:
    addr = ip_address(dst_ip)
    for router in gateway.load_routers().values():
        for iface in router.interfaces:
            if iface.address and addr in ip_network(iface.address, strict=False):
                return str(ip_interface(iface.address).network)
            for sub in iface.subinterfaces:
                if addr in ip_network(sub.address, strict=False):
                    return str(ip_interface(sub.address).network)
    return f"{dst_ip}/32"


def _capture_path(
    gateway: LabGateway,
    router: str,
    target_prefix: str,
    src_host: str,
    dst_ip: str,
) -> PathSnapshot:
    nexthops = [ip for ip, _ in _selected_nexthops(gateway, router, target_prefix) if ip]
    trace_out = gateway.traceroute(src_host, dst_ip)
    return PathSnapshot(
        router=router,
        prefix=target_prefix,
        nexthops=nexthops,
        traceroute_hops=_parse_traceroute_hops(trace_out),
    )


def _router_interface_ip(gateway: LabGateway, router_name: str, iface_name: str) -> str | None:
    router = gateway.load_routers().get(router_name)
    if router is None:
        return None
    for iface in router.interfaces:
        if iface.name == iface_name:
            return str(ip_interface(iface.address).ip)
    return None


def run_convergence_test(
    gateway: LabGateway,
    db: DashboardDB,
    req: ConvergenceRequest,
    on_state_change: Callable[[], None] | None = None,
) -> ConvergenceResponse:
    link = _find_link(gateway, req.link_id)
    routers = gateway.load_routers()
    if link.a_node not in routers or link.b_node not in routers:
        raise ApiError(
            400,
            "invalid_link",
            f"Link '{req.link_id}' must connect two routers for convergence testing",
        )

    targets = get_chaos_targets(gateway)
    src_host = req.src_host or targets.default_src
    dst_host = req.dst_host or targets.default_dst
    if not src_host or not dst_host:
        raise ApiError(
            400,
            "missing_hosts",
            "Source and destination hosts are required for convergence testing",
        )
    exp = _gateway_expectations(gateway)
    topo_getter = getattr(gateway, "get_topology_path", None)
    topo_path = topo_getter() if callable(topo_getter) else None
    try:
        dst_ip = resolve_host_ip(dst_host, exp, topo_path)
    except ExpectationsError as exc:
        raise ApiError(400, "unknown_host", str(exc)) from exc

    primary_router = _find_nearest_router(gateway, src_host, set(routers.keys())) or link.a_node
    target_prefix = _resolve_target_prefix(gateway, dst_ip)

    created_at = utc_now_iso()
    run_id = uuid.uuid4().hex[:12]
    old_path = _capture_path(gateway, primary_router, target_prefix, src_host, dst_ip)
    a_ip = _router_interface_ip(gateway, link.a_node, link.a_interface)
    b_ip = _router_interface_ip(gateway, link.b_node, link.b_interface)
    path_ips = set(old_path.nexthops) | set(old_path.traceroute_hops)
    link_ips = {ip for ip in (a_ip, b_ip) if ip is not None}
    if not (link_ips & path_ips):
        raise ApiError(
            400,
            "link_not_on_path",
            f"Link '{req.link_id}' is not on the current {src_host}->{dst_host} primary path",
            details={
                "link_id": req.link_id,
                "nexthops": old_path.nexthops,
                "traceroute_hops": old_path.traceroute_hops,
            },
        )
    b_router_id = routers[link.b_node].router_id

    t0 = time.monotonic()
    gateway.set_link_state(link.a_node, link.a_interface, up=False)
    if on_state_change is not None:
        on_state_change()

    converged = False
    convergence_ms: float | None = None
    new_path: PathSnapshot | None = None
    restored = False
    error_msg: str | None = None

    try:
        deadline = t0 + req.timeout_seconds
        while time.monotonic() <= deadline:
            a_nexthops = _selected_nexthops(gateway, link.a_node, target_prefix)
            uses_failed_link = any(
                iface == link.a_interface or (b_ip is not None and ip == b_ip)
                for ip, iface in a_nexthops
            )
            primary_nexthops = (
                a_nexthops
                if link.a_node == primary_router
                else _selected_nexthops(gateway, primary_router, target_prefix)
            )
            if not uses_failed_link and primary_nexthops:
                if gateway.ping(src_host, dst_ip, count=1, timeout=1):
                    convergence_ms = round((time.monotonic() - t0) * 1000.0, 2)
                    converged = True
                    new_path = _capture_path(
                        gateway, primary_router, target_prefix, src_host, dst_ip
                    )
                    break
            time.sleep(0.25)

        if not converged:
            error_msg = f"Convergence timed out after {req.timeout_seconds}s"
        elif req.restore:
            min_down_window = min(MIN_DOWN_WINDOW_SECONDS, req.timeout_seconds * 0.25)
            remaining = (t0 + min_down_window) - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
    finally:
        if req.restore:
            try:
                gateway.set_link_state(link.a_node, link.a_interface, up=True)
                if on_state_change is not None:
                    on_state_change()
                restore_deadline = time.monotonic() + req.timeout_seconds
                while time.monotonic() <= restore_deadline:
                    neighbors = gateway.get_ospf_neighbors(link.a_node)
                    adj_full = any(
                        n.neighbor_id == b_router_id
                        and n.interface == link.a_interface
                        and n.state.startswith("Full")
                        for n in neighbors
                    )
                    current_ips = [
                        ip
                        for ip, _ in _selected_nexthops(gateway, primary_router, target_prefix)
                        if ip
                    ]
                    path_restored = not old_path.nexthops or set(current_ips) == set(
                        old_path.nexthops
                    )
                    if adj_full and path_restored:
                        if not old_path.traceroute_hops:
                            restored = True
                            break
                        current_hops = _parse_traceroute_hops(gateway.traceroute(src_host, dst_ip))
                        if current_hops == old_path.traceroute_hops:
                            restored = True
                            break
                    time.sleep(0.25)
            except (subprocess.CalledProcessError, FileNotFoundError, OSError):
                restored = False

    finished_at = utc_now_iso()
    status: Literal["succeeded", "timeout", "failed"] = "succeeded" if converged else "timeout"
    summary = ChaosRunSummary(
        id=run_id,
        link_id=req.link_id,
        status=status,
        convergence_ms=convergence_ms,
        old_path=old_path,
        new_path=new_path,
        restored=restored,
        error=error_msg,
        created_at=created_at,
        finished_at=finished_at,
    )
    db.save_chaos_run(summary)

    if not converged:
        raise ApiError(
            504,
            "convergence_timeout",
            error_msg or "Convergence timed out",
            details={"run_id": run_id, "link_id": req.link_id, "restored": restored},
        )

    return ConvergenceResponse(
        id=run_id,
        link_id=req.link_id,
        status="succeeded",
        convergence_ms=convergence_ms,
        old_path=old_path,
        new_path=new_path,
        restored=restored,
        created_at=created_at,
        finished_at=finished_at,
    )


def parse_junit_xml(
    xml_path: Path,
) -> tuple[int, int, int, int, float, list[TestCaseResult]]:
    tree = ET.parse(xml_path)
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))

    cases: list[TestCaseResult] = []
    total = 0
    passed = 0
    failed = 0
    skipped = 0
    total_time_s = 0.0

    for suite in suites:
        total_time_s += float(suite.attrib.get("time", "0") or "0")
        for tc in suite.findall("testcase"):
            total += 1
            name = tc.attrib.get("name", "")
            classname = tc.attrib.get("classname", "")
            nodeid = f"{classname}::{name}" if classname else name
            duration_ms = round(float(tc.attrib.get("time", "0") or "0") * 1000.0, 2)

            failure_el = tc.find("failure")
            error_el = tc.find("error")
            skipped_el = tc.find("skipped")

            if failure_el is not None:
                outcome = "failed"
                failed += 1
                message = (
                    failure_el.attrib.get("message") or (failure_el.text or "").strip() or None
                )
            elif error_el is not None:
                outcome = "error"
                failed += 1
                message = error_el.attrib.get("message") or (error_el.text or "").strip() or None
            elif skipped_el is not None:
                outcome = "skipped"
                skipped += 1
                message = (
                    skipped_el.attrib.get("message") or (skipped_el.text or "").strip() or None
                )
            else:
                outcome = "passed"
                passed += 1
                message = None

            cases.append(
                TestCaseResult(
                    nodeid=nodeid,
                    name=name,
                    classname=classname,
                    outcome=outcome,  # type: ignore[arg-type]
                    duration_ms=duration_ms,
                    message=message,
                )
            )

    return total, passed, failed, skipped, round(total_time_s * 1000.0, 2), cases
