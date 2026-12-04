import type { ElementDefinition } from "cytoscape";
import type { LinkState, LinkStatus, NodeStatus, RouterNeighborSummary } from "../api/types";

export interface NodePosition {
  x: number;
  y: number;
}

const SQUARE_LAYOUT: Record<string, NodePosition> = {
  h1: { x: 20, y: 40 },
  h3: { x: 20, y: 145 },
  h4: { x: 20, y: 255 },
  h5: { x: 20, y: 360 },
  sw1: { x: 230, y: 200 },
  ap1: { x: 230, y: 365 },
  r1: { x: 430, y: 200 },
  r2: { x: 610, y: 95 },
  r3: { x: 610, y: 305 },
  r4: { x: 790, y: 200 },
  h2: { x: 940, y: 200 },
};

const LINK_COST_LABELS: Record<string, string> = {
  "r1-eth1--r2-eth1": "cost 10",
  "r2-eth2--r4-eth1": "cost 10",
  "r1-eth2--r3-ether2": "cost 100",
  "r3-ether3--r4-eth2": "cost 100",
};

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

export function isRouterToRouterLink(link: LinkStatus): boolean {
  if (link.endpoints.length !== 2) {
    return false;
  }
  const [a, b] = link.endpoints;
  if (!a || !b) {
    return false;
  }
  return isRouterNode(a.node) && isRouterNode(b.node);
}

export function getNodePosition(name: string, index: number): NodePosition {
  const preset = SQUARE_LAYOUT[name];
  if (preset) {
    return preset;
  }
  return { x: 140 + index * 120, y: 420 };
}

export function formatLinkLabel(
  link: LinkStatus,
  nodeMap?: Map<string, NodeStatus>,
): string {
  const [a, b] = link.endpoints;
  if (!a || !b) {
    return link.id;
  }
  const cost = LINK_COST_LABELS[link.id];
  const base = `${a.interface} - ${b.interface}`;
  if (cost) {
    return `${base} (${cost})`;
  }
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

  const nodeElements: ElementDefinition[] = nodes.map((node, index) => {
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
      position: getNodePosition(node.name, index),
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
        routerToRouter: isRouterToRouterLink(link),
      };
      return {
        group: "edges",
        data,
      };
    });

  return [...nodeElements, ...edgeElements];
}
