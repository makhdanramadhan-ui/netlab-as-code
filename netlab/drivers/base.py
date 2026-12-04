from typing import Protocol

from netlab.models import InterfaceState, MacEntry, OspfNeighbor, RouteEntry, VlanEntry


class DriverError(OSError):
    pass


class RouterDriver(Protocol):
    def get_ospf_neighbors(self) -> list[OspfNeighbor]: ...

    def get_routes(self) -> dict[str, list[RouteEntry]]: ...

    def get_interfaces(self) -> dict[str, InterfaceState]: ...

    def set_link_state(self, interface: str, up: bool) -> None: ...


class SwitchDriver(Protocol):
    def get_interfaces(self) -> dict[str, InterfaceState]: ...

    def set_link_state(self, interface: str, up: bool) -> None: ...

    def get_vlans(self) -> list[VlanEntry]: ...

    def get_mac_table(self) -> list[MacEntry]: ...
