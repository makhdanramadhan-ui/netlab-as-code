import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import yaml

from netlab.docker import CONTAINER_PREFIX, container_name
from netlab.inventory import DEFAULT_INVENTORY_DIR, load_aps, load_routers, load_switches
from netlab.models import (
    ApSpec,
    InterfaceState,
    MacEntry,
    OspfNeighbor,
    RouteEntry,
    RouterSpec,
    SwitchSpec,
    VlanEntry,
)
from netlab.state import (
    get_interfaces,
    get_mac_table,
    get_ospf_neighbors,
    get_routes,
    get_vlans,
    ping,
    set_link_state,
    traceroute,
)

DEFAULT_TOPOLOGY_PATH = (
    Path(__file__).resolve().parent.parent.parent / "topology" / "topology.clab.yml"
)


@dataclass(frozen=True)
class TopologyNode:
    name: str
    kind: str
    image: str
    platform: str = "host"
    role: str = "host"


@dataclass(frozen=True)
class TopologyLink:
    id: str
    a_node: str
    a_interface: str
    b_node: str
    b_interface: str


@dataclass(frozen=True)
class ContainerRuntime:
    state: str
    management_ip: str | None


class LabGateway(Protocol):
    def list_topology_nodes(self) -> list[TopologyNode]: ...

    def list_topology_links(self) -> list[TopologyLink]: ...

    def load_routers(self) -> dict[str, RouterSpec]: ...

    def load_switches(self) -> dict[str, SwitchSpec]: ...

    def load_aps(self) -> dict[str, ApSpec]: ...

    def get_container_runtime(self, node: str) -> ContainerRuntime: ...

    def get_interfaces(self, node: str) -> dict[str, InterfaceState]: ...

    def get_ospf_neighbors(self, node: str) -> list[OspfNeighbor]: ...

    def get_routes(self, node: str) -> dict[str, list[RouteEntry]]: ...

    def get_vlans(self, node: str) -> list[VlanEntry]: ...

    def get_mac_table(self, node: str) -> list[MacEntry]: ...

    def set_link_state(self, node: str, interface: str, up: bool) -> None: ...

    def ping(self, host: str, target: str, count: int = 1, timeout: int = 1) -> bool: ...

    def traceroute(self, host: str, target: str, max_hops: int = 10) -> str: ...


def make_link_id(a_node: str, a_interface: str, b_node: str, b_interface: str) -> str:
    return f"{a_node}-{a_interface}--{b_node}-{b_interface}"


def parse_topology(
    topology_path: Path = DEFAULT_TOPOLOGY_PATH,
) -> tuple[list[TopologyNode], list[TopologyLink]]:
    data = yaml.safe_load(topology_path.read_text(encoding="utf-8"))
    topo = data.get("topology", {})
    nodes: list[TopologyNode] = []
    for name, spec in topo.get("nodes", {}).items():
        nodes.append(
            TopologyNode(
                name=name,
                kind=str(spec.get("kind", "")),
                image=str(spec.get("image", "")),
            )
        )
    links: list[TopologyLink] = []
    for entry in topo.get("links", []):
        endpoints = entry.get("endpoints", [])
        if len(endpoints) != 2:
            continue
        a_node, a_iface = endpoints[0].split(":", 1)
        b_node, b_iface = endpoints[1].split(":", 1)
        links.append(
            TopologyLink(
                id=make_link_id(a_node, a_iface, b_node, b_iface),
                a_node=a_node,
                a_interface=a_iface,
                b_node=b_node,
                b_interface=b_iface,
            )
        )
    return nodes, links


class LiveLabGateway:
    def __init__(
        self,
        topology_path: Path = DEFAULT_TOPOLOGY_PATH,
        inventory_dir: Path = DEFAULT_INVENTORY_DIR,
        prefix: str = CONTAINER_PREFIX,
    ) -> None:
        self._topology_path = topology_path
        self._inventory_dir = inventory_dir
        self._prefix = prefix

    def list_topology_nodes(self) -> list[TopologyNode]:
        nodes, _ = parse_topology(self._topology_path)
        routers = self.load_routers()
        switches = self.load_switches()
        aps = self.load_aps()
        result: list[TopologyNode] = []
        for node in nodes:
            if node.name in routers:
                platform = routers[node.name].platform
                role = "router"
            elif node.name in switches:
                platform = switches[node.name].platform
                role = "switch"
            elif node.name in aps:
                platform = aps[node.name].platform
                role = "ap"
            else:
                platform = "host"
                role = "host"
            result.append(
                TopologyNode(
                    name=node.name,
                    kind=node.kind,
                    image=node.image,
                    platform=platform,
                    role=role,
                )
            )
        return result

    def list_topology_links(self) -> list[TopologyLink]:
        _, links = parse_topology(self._topology_path)
        return links

    def load_routers(self) -> dict[str, RouterSpec]:
        return load_routers(self._inventory_dir)

    def load_switches(self) -> dict[str, SwitchSpec]:
        return load_switches(self._inventory_dir)

    def load_aps(self) -> dict[str, ApSpec]:
        return load_aps(self._inventory_dir)

    def get_container_runtime(self, node: str) -> ContainerRuntime:
        try:
            result = subprocess.run(
                ["docker", "inspect", container_name(node, self._prefix)],
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError:
            return ContainerRuntime(state="unknown", management_ip=None)
        if result.returncode != 0:
            return ContainerRuntime(state="not_found", management_ip=None)
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            return ContainerRuntime(state="unknown", management_ip=None)
        if not payload:
            return ContainerRuntime(state="not_found", management_ip=None)
        info = payload[0]
        state = str(info.get("State", {}).get("Status", "unknown"))
        networks = info.get("NetworkSettings", {}).get("Networks", {})
        mgmt_ip: str | None = None
        for net in networks.values():
            ip = net.get("IPAddress")
            if ip:
                mgmt_ip = str(ip)
                break
        return ContainerRuntime(state=state, management_ip=mgmt_ip)

    def get_interfaces(self, node: str) -> dict[str, InterfaceState]:
        return get_interfaces(node, prefix=self._prefix)

    def get_ospf_neighbors(self, node: str) -> list[OspfNeighbor]:
        return get_ospf_neighbors(node, prefix=self._prefix)

    def get_routes(self, node: str) -> dict[str, list[RouteEntry]]:
        return get_routes(node, prefix=self._prefix)

    def get_vlans(self, node: str) -> list[VlanEntry]:
        return get_vlans(node, prefix=self._prefix)

    def get_mac_table(self, node: str) -> list[MacEntry]:
        return get_mac_table(node, prefix=self._prefix)

    def set_link_state(self, node: str, interface: str, up: bool) -> None:
        set_link_state(node, interface, up=up, prefix=self._prefix)

    def ping(self, host: str, target: str, count: int = 1, timeout: int = 1) -> bool:
        return ping(host, target, count=count, timeout=timeout, prefix=self._prefix)

    def traceroute(self, host: str, target: str, max_hops: int = 10) -> str:
        return traceroute(host, target, max_hops=max_hops, prefix=self._prefix)
