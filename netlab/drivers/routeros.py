import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from ipaddress import ip_address, ip_interface
from typing import Any

from librouteros import connect
from librouteros.api import Api
from librouteros.exceptions import LibRouterosError

from netlab.drivers.base import DriverError
from netlab.models import (
    BfdPeer,
    InterfaceState,
    MacEntry,
    NextHop,
    OspfNeighbor,
    RouteEntry,
    VlanEntry,
)


def _parse_gateway(raw_gw: str, active: bool) -> tuple[NextHop, ...]:
    if not raw_gw:
        return ()
    hops: list[NextHop] = []
    for part in raw_gw.split(","):
        item = part.strip()
        if not item:
            continue
        if "%" in item:
            ip_part, iface_part = item.split("%", 1)
            hops.append(NextHop(ip=ip_part or None, interface=iface_part, active=active))
            continue
        try:
            ip_address(item)
            hops.append(NextHop(ip=item, interface="", active=active))
        except ValueError:
            hops.append(NextHop(ip=None, interface=item, active=active))
    return tuple(hops)


class RouterOSDriver:
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        port: int = 8728,
        use_ssl: bool = False,
        timeout: float = 10.0,
    ) -> None:
        self._host = host
        self._username = username
        self._password = password
        self._port = 8729 if (use_ssl and port == 8728) else port
        self._use_ssl = use_ssl
        self._timeout = timeout

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @contextmanager
    def _api(self) -> Iterator[Api]:
        ssl_wrapper = None
        if self._use_ssl:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            ssl_wrapper = ctx.wrap_socket
        try:
            api = connect(
                host=self._host,
                username=self._username,
                password=self._password,
                port=self._port,
                timeout=self._timeout,
                ssl_wrapper=ssl_wrapper,
            )
        except (LibRouterosError, OSError) as exc:
            raise DriverError(f"RouterOS API connection failed for {self._host}: {exc}") from exc
        try:
            yield api
        except LibRouterosError as exc:
            raise DriverError(f"RouterOS API command failed for {self._host}: {exc}") from exc
        finally:
            api.close()

    def get_ospf_neighbors(self) -> list[OspfNeighbor]:
        with self._api() as api:
            rows = list(api.path("/routing/ospf/neighbor"))
            addr_rows = list(api.path("/ip/address"))

        iface_nets = []
        for addr in addr_rows:
            if addr.get("disabled"):
                continue
            cidr = str(addr.get("address", ""))
            ifname = str(addr.get("interface", ""))
            if cidr and ifname:
                try:
                    iface_nets.append((ip_interface(cidr).network, ifname))
                except ValueError:
                    continue

        neighbors: list[OspfNeighbor] = []
        for row in rows:
            raw_state = str(row.get("state", ""))
            state = "Full" if raw_state.lower() == "full" else raw_state
            nbr_addr = str(row.get("address", ""))
            iface = str(row.get("interface", "")).split("%")[0]
            if not iface and nbr_addr:
                try:
                    parsed_ip = ip_address(nbr_addr)
                    for net, ifname in iface_nets:
                        if parsed_ip in net:
                            iface = ifname
                            break
                except ValueError:
                    pass
            neighbors.append(
                OspfNeighbor(
                    neighbor_id=str(row.get("router-id", "")),
                    state=state,
                    interface=iface,
                    address=nbr_addr,
                )
            )
        return neighbors

    def get_bfd_peers(self) -> list[BfdPeer]:
        with self._api() as api:
            rows = list(api.path("/routing/bfd/session"))
        peers: list[BfdPeer] = []
        for row in rows:
            raw_state = str(row.get("state", "")).lower()
            if not raw_state:
                raw_state = (
                    "up" if (not row.get("inactive") and not row.get("disabled")) else "down"
                )
            raw_peer = str(row.get("remote-address") or row.get("address") or "")
            peer, _, peer_iface = raw_peer.partition("%")
            iface = str(row.get("interface", "")).split("%")[0] or peer_iface
            peers.append(
                BfdPeer(
                    interface=iface,
                    peer=peer,
                    status=raw_state,
                )
            )
        return peers

    def get_routes(self) -> dict[str, list[RouteEntry]]:
        with self._api() as api:
            rows = list(api.path("/ip/route"))
        routes: dict[str, list[RouteEntry]] = {}
        for row in rows:
            dst = str(row.get("dst-address", ""))
            if not dst:
                continue
            if "/" not in dst:
                dst = f"{dst}/32"
            active = bool(row.get("active", False))
            protocol = (
                "ospf"
                if row.get("ospf")
                else "connected"
                if row.get("connect")
                else "static"
                if row.get("static")
                else "unknown"
            )
            raw_gw = str(row.get("immediate-gw") or row.get("gateway") or "")
            metric = int(row.get("distance", 0) or 0)
            entry = RouteEntry(
                prefix=dst,
                protocol=protocol,
                selected=active,
                metric=metric,
                nexthops=_parse_gateway(raw_gw, active),
            )
            routes.setdefault(dst, []).append(entry)
        return routes

    def get_interfaces(self) -> dict[str, InterfaceState]:
        with self._api() as api:
            iface_rows = list(api.path("/interface"))
            addr_rows = list(api.path("/ip/address"))

        addrs_by_iface: dict[str, list[str]] = {}
        for addr in addr_rows:
            if addr.get("disabled"):
                continue
            iface_name = str(addr.get("interface", ""))
            ip_val = str(addr.get("address", ""))
            if iface_name and ip_val:
                addrs_by_iface.setdefault(iface_name, []).append(ip_val)

        interfaces: dict[str, InterfaceState] = {}
        for row in iface_rows:
            name = str(row.get("name", ""))
            if not name:
                continue
            interfaces[name] = InterfaceState(
                name=name,
                admin_up=not bool(row.get("disabled", False)),
                oper_up=bool(row.get("running", False)),
                addresses=tuple(addrs_by_iface.get(name, [])),
            )

        if "loopback0" in interfaces:
            lo0 = interfaces["loopback0"]
            if "lo" not in interfaces or not interfaces["lo"].addresses:
                interfaces["lo"] = InterfaceState(
                    name="lo",
                    admin_up=lo0.admin_up,
                    oper_up=lo0.oper_up,
                    addresses=lo0.addresses,
                )
        return interfaces

    def set_link_state(self, interface: str, up: bool) -> None:
        with self._api() as api:
            iface_path = api.path("/interface")
            target: dict[str, Any] | None = None
            for row in iface_path:
                if row.get("name") == interface:
                    target = row
                    break
            if target is None or ".id" not in target:
                raise DriverError(f"Interface '{interface}' not found on {self._host}")
            iface_path.update(**{".id": target[".id"], "disabled": not up})

    def get_vlans(self) -> list[VlanEntry]:
        with self._api() as api:
            rows = list(api.path("/interface/bridge/vlan"))
        vlans: list[VlanEntry] = []
        for row in rows:
            if row.get("disabled") or row.get("dynamic"):
                continue
            bridge = str(row.get("bridge", ""))
            raw_ids = str(row.get("vlan-ids", ""))
            tagged_raw = str(row.get("tagged") or row.get("current-tagged") or "")
            untagged_raw = str(row.get("untagged") or row.get("current-untagged") or "")
            tagged = tuple(p.strip() for p in tagged_raw.split(",") if p.strip())
            untagged = tuple(p.strip() for p in untagged_raw.split(",") if p.strip())
            for part in raw_ids.split(","):
                part_s = part.strip()
                if not part_s.isdigit():
                    continue
                vlans.append(
                    VlanEntry(
                        vlan_id=int(part_s),
                        bridge=bridge,
                        tagged=tagged,
                        untagged=untagged,
                    )
                )
        return sorted(vlans, key=lambda v: v.vlan_id)

    def get_mac_table(self) -> list[MacEntry]:
        with self._api() as api:
            rows = list(api.path("/interface/bridge/host"))
        entries: list[MacEntry] = []
        seen: set[tuple[str, int, str]] = set()
        for row in rows:
            mac = str(row.get("mac-address", ""))
            if not mac:
                continue
            vid_raw = str(row.get("vid", "1")).strip()
            vid = int(vid_raw) if vid_raw.isdigit() else 1
            on_iface = str(row.get("on-interface", ""))
            key = (mac, vid, on_iface)
            if key in seen:
                continue
            seen.add(key)
            entries.append(
                MacEntry(
                    mac_address=mac,
                    vlan_id=vid,
                    interface=on_iface,
                    dynamic=bool(row.get("dynamic", False)),
                    local=bool(row.get("local", False)),
                )
            )
        return entries
