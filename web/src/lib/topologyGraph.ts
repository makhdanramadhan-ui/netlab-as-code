import type { ElementDefinition } from "cytoscape";
import type { LinkState, LinkStatus, NodeStatus, RouterNeighborSummary } from "../api/types";

export interface NodePosition {
  x: number;
  y: number;
}

export function formatPlatformLabel(platform?: string): string {
  if (platform === "routeros") {
    return "RouterOS";
  }
  if (platform === "frr") {
    return "FRR";
  }
  if (platform === "openwrt") {
    return "OpenWrt";
  }
  if (platform === "cisco_ios") {
    return "Cisco IOS";
  }
  if (!platform || platform === "host") {
    return "Host";
  }
  return platform;
}

export function isRouterNode(name: string, role?: string): boolean {
  return role ? role === "router" : name.startsWith("r");
}

export function isSwitchNode(name: string, role?: string): boolean {
  return role ? role === "switch" : name.startsWith("sw");
}

export function isApNode(name: string, role?: string): boolean {
  return role ? role === "ap" : name.startsWith("ap");
}

export function isRouterToRouterLink(
  link: LinkStatus,
  nodeMap?: Map<string, NodeStatus>,
): boolean {
  if (link.endpoints.length !== 2) {
    return false;
  }
  const [a, b] = link.endpoints;
  if (!a || !b) {
    return false;
  }
  const aRole = nodeMap?.get(a.node)?.role;
  const bRole = nodeMap?.get(b.node)?.role;
  return isRouterNode(a.node, aRole) && isRouterNode(b.node, bRole);
}

export function hasPresetPositions(nodes: NodeStatus[]): boolean {
  return nodes.length > 0 && nodes.every((node) => node.position != null);
}

export function formatLinkLabel(
  link: LinkStatus,
  nodeMap?: Map<string, NodeStatus>,
): string {
  const [a, b] = link.endpoints;
  if (!a || !b) {
    return link.id;
  }
  const base = `${a.interface} - ${b.interface}`;
  const aVlan = nodeMap?.get(a.node)?.port_vlans?.[a.interface];
  const bVlan = nodeMap?.get(b.node)?.port_vlans?.[b.interface];
  if (aVlan) {
    return `${a.interface} (${aVlan})`;
  }
  if (bVlan) {
    return `${b.interface} (${bVlan})`;
  }
  return base;
}

export interface GraphNodeData {
  id: string;
  label: string;
  role: "router" | "switch" | "ap" | "host";
  platform: string;
  state: string;
  managementIp: string;
  fullNeighbors: number;
  totalNeighbors: number;
}

export interface GraphEdgeData {
  id: string;
  source: string;
  target: string;
  label: string;
  state: LinkState;
  routerToRouter: boolean;
}

export function buildGraphElements(
  nodes: NodeStatus[],
  links: LinkStatus[],
  neighbors: RouterNeighborSummary[],
): ElementDefinition[] {
  const neighborMap = new Map<string, RouterNeighborSummary>();
  for (const summary of neighbors) {
    neighborMap.set(summary.router, summary);
  }
  const nodeMap = new Map<string, NodeStatus>();
  for (const node of nodes) {
    nodeMap.set(node.name, node);
  }

  const nodeElements: ElementDefinition[] = nodes.map((node) => {
    const role: "router" | "switch" | "ap" | "host" = isSwitchNode(node.name, node.role)
      ? "switch"
      : isApNode(node.name, node.role)
        ? "ap"
        : isRouterNode(node.name, node.role)
          ? "router"
          : "host";
    const platformLabel = formatPlatformLabel(
      node.platform ??
        (role === "router"
          ? "frr"
          : role === "switch"
            ? "routeros"
            : role === "ap"
              ? "openwrt"
              : node.kind === "cisco_iol" || node.kind === "cisco_c8000v"
                ? "cisco_ios"
                : "host"),
    );
    const summary = neighborMap.get(node.name);
    const fullNeighbors = summary?.full_count ?? 0;
    const totalNeighbors = summary?.total_count ?? 0;

    let label = node.name;
    if (role === "router") {
      const baseLabel = `${node.name} (${platformLabel})`;
      label =
        node.state === "running" && totalNeighbors > 0
          ? `${baseLabel}\n${fullNeighbors}/${totalNeighbors} Full`
          : baseLabel;
    } else if (role === "switch") {
      label = `${node.name} (${platformLabel})\nSwitch`;
    } else if (role === "ap") {
      const ssidSummary = (node.ssids ?? [])
        .map((s) => `${s.name} (V${s.vlan_id})`)
        .join(", ");
      label = ssidSummary
        ? `${node.name} (${platformLabel})\n${ssidSummary}`
        : `${node.name} (${platformLabel})\nAP`;
    }

    const data: GraphNodeData = {
      id: node.name,
      label,
      role,
      platform: platformLabel,
      state: node.state,
      managementIp: node.management_ip ?? "-",
      fullNeighbors,
      totalNeighbors,
    };

    return {
      group: "nodes",
      data,
      position: node.position ?? undefined,
    };
  });

  const edgeElements: ElementDefinition[] = links
    .filter((link) => link.endpoints.length === 2)
    .map((link) => {
      const [a, b] = link.endpoints;
      const data: GraphEdgeData = {
        id: link.id,
        source: a!.node,
        target: b!.node,
        label: formatLinkLabel(link, nodeMap),
        state: link.state,
        routerToRouter: isRouterToRouterLink(link, nodeMap),
      };
      return {
        group: "edges",
        data,
      };
    });

  return [...nodeElements, ...edgeElements];
}
