from dataclasses import dataclass


@dataclass(frozen=True)
class SubinterfaceSpec:
    vlan_id: int
    address: str
    name: str = ""
    passive: bool = True
    isolated: bool = False


@dataclass(frozen=True)
class InterfaceSpec:
    name: str
    address: str | None = None
    ospf_network: str | None = None
    ospf_cost: int | None = None
    passive: bool = False
    trunk_vlans: tuple[int, ...] = ()
    subinterfaces: tuple[SubinterfaceSpec, ...] = ()


@dataclass(frozen=True)
class RouterSpec:
    name: str
    router_id: str
    loopback: str
    interfaces: tuple[InterfaceSpec, ...]
    platform: str = "frr"
    role: str = "router"


@dataclass(frozen=True)
class VlanSpec:
    id: int
    name: str
    isolated: bool = False


@dataclass(frozen=True)
class SwitchPortSpec:
    name: str
    mode: str
    access_vlan: int | None = None
    allowed_vlans: tuple[int, ...] = ()


@dataclass(frozen=True)
class SwitchSpec:
    name: str
    platform: str
    vlans: tuple[VlanSpec, ...]
    ports: tuple[SwitchPortSpec, ...]
    role: str = "switch"


@dataclass(frozen=True)
class ExpectedAdjacency:
    router: str
    interface: str
    peer: str
    peer_router_id: str
    peer_ip: str


@dataclass(frozen=True)
class OspfNeighbor:
    neighbor_id: str
    state: str
    interface: str
    address: str


@dataclass(frozen=True)
class NextHop:
    ip: str | None
    interface: str
    active: bool


@dataclass(frozen=True)
class RouteEntry:
    prefix: str
    protocol: str
    selected: bool
    metric: int
    nexthops: tuple[NextHop, ...]


@dataclass(frozen=True)
class InterfaceState:
    name: str
    admin_up: bool
    oper_up: bool
    addresses: tuple[str, ...]


@dataclass(frozen=True)
class VlanEntry:
    vlan_id: int
    bridge: str
    tagged: tuple[str, ...]
    untagged: tuple[str, ...]


@dataclass(frozen=True)
class MacEntry:
    mac_address: str
    vlan_id: int
    interface: str
    dynamic: bool
    local: bool
