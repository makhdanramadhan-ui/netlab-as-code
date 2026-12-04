import type { ElementDefinition } from "cytoscape";
import type { LinkState, LinkStatus, NodeStatus, RouterNeighborSummary } from "../api/types";

export interface NodePosition {
  x: number;
  y: number;
}

const SQUARE_LAYOUT: Record<string, NodePosition> = {
  h1: { x: 80, y: 200 },
  r1: { x: 240, y: 200 },
  r2: { x: 430, y: 95 },
  r3: { x: 430, y: 305 },
  r4: { x: 620, y: 200 },
  h2: { x: 780, y: 200 },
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
  if (!platform || platform === "host") {
    return "Host";
  }
  return platform;
}

export function isRouterNode(name: string): boolean {
  return name.startsWith("r");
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
  return { x: 140 + index * 120, y: 400 };
}

export function formatLinkLabel(link: LinkStatus): string {
  const [a, b] = link.endpoints;
  if (!a || !b) {
    return link.id;
  }
  const cost = LINK_COST_LABELS[link.id];
  const base = `${a.interface} - ${b.interface}`;
  return cost ? `${base} (${cost})` : base;
}

export interface GraphNodeData {
  id: string;
  label: string;
  role: "router" | "host";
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

  const nodeElements: ElementDefinition[] = nodes.map((node, index) => {
    const role = isRouterNode(node.name) ? "router" : "host";
    const platformLabel = formatPlatformLabel(
      node.platform ?? (role === "router" ? "frr" : "host"),
    );
    const summary = neighborMap.get(node.name);
    const fullNeighbors = summary?.full_count ?? 0;
    const totalNeighbors = summary?.total_count ?? 0;
    const baseLabel = role === "router" ? `${node.name} (${platformLabel})` : node.name;
    const label =
      role === "router" && node.state === "running" && totalNeighbors > 0
        ? `${baseLabel}\n${fullNeighbors}/${totalNeighbors} Full`
        : baseLabel;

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
        label: formatLinkLabel(link),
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
