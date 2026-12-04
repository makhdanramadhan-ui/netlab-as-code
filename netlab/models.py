from dataclasses import dataclass


@dataclass(frozen=True)
class InterfaceSpec:
    name: str
    address: str
    ospf_network: str | None = None
    ospf_cost: int | None = None
    passive: bool = False


@dataclass(frozen=True)
class RouterSpec:
    name: str
    router_id: str
    loopback: str
    interfaces: tuple[InterfaceSpec, ...]
    platform: str = "frr"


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
