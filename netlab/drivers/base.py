from typing import Protocol

from netlab.models import InterfaceState, OspfNeighbor, RouteEntry


class DriverError(OSError):
    pass


class RouterDriver(Protocol):
    def get_ospf_neighbors(self) -> list[OspfNeighbor]: ...

    def get_routes(self) -> dict[str, list[RouteEntry]]: ...

    def get_interfaces(self) -> dict[str, InterfaceState]: ...

    def set_link_state(self, interface: str, up: bool) -> None: ...
