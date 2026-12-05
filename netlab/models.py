from dataclasses import dataclass


@dataclass(frozen=True)
class SpfThrottleSpec:
    delay_ms: int = 0
    initial_hold_ms: int = 50
    max_hold_ms: int = 500


@dataclass(frozen=True)
class OspfTimersSpec:
    spf_throttle: SpfThrottleSpec | None = None
    lsa_min_arrival_ms: int | None = None
    lsa_throttle_ms: int | None = None


@dataclass(frozen=True)
class BfdSpec:
    enabled: bool = True
    min_rx_ms: int = 100
    min_tx_ms: int = 100
    multiplier: int = 3


@dataclass(frozen=True)
class BfdPeer:
    interface: str
    peer: str
    status: str


@dataclass(frozen=True)
class StaticRouteSpec:
    prefix: str
    next_hop: str


@dataclass(frozen=True)
class SubinterfaceSpec:
    vlan_id: int
    address: str
    name: str = ""
    passive: bool = True
    isolated: bool = False
    ospf_area: str = "0"


@dataclass(frozen=True)
class InterfaceSpec:
    name: str
    address: str | None = None
    ospf_network: str | None = None
    ospf_cost: int | None = None
    passive: bool = False
    ospf_area: str = "0"
    bfd: BfdSpec | None = None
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
    static_routes: tuple[StaticRouteSpec, ...] = ()
    ospf: OspfTimersSpec | None = None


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


@dataclass(frozen=True)
class RadioSpec:
    name: str
    band: str
    channel: int
    htmode: str = "HT20"


@dataclass(frozen=True)
class ApVlanSpec:
    id: int
    name: str
    bridge: str
    address: str | None = None


@dataclass(frozen=True)
class SsidSpec:
    name: str
    vlan_id: int
    security: str
    passphrase_env: str
    radios: tuple[str, ...] = ()
    guest_isolation: bool = False
    hidden: bool = False


@dataclass(frozen=True)
class ApSpec:
    name: str
    platform: str
    uplink: str
    country: str
    radios: tuple[RadioSpec, ...]
    vlans: tuple[ApVlanSpec, ...]
    ssids: tuple[SsidSpec, ...]
    management_vlan: int | None = None
    role: str = "ap"
