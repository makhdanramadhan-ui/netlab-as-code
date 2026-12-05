import type { EdgeSingular, ElementDefinition, NodeSingular, StylesheetStyle } from "cytoscape";
import type { LinkState, LinkStatus, NodeStatus, RouterNeighborSummary } from "../api/types";

export type GraphTheme = "dark" | "light";

interface GraphThemeTokens {
  nodeText: string;
  routerBg: string;
  routerBorder: string;
  switchBg: string;
  switchBorder: string;
  apBg: string;
  apBorder: string;
  hostBg: string;
  hostBorder: string;
  downNodeBg: string;
  downNodeBorder: string;
  edgeText: string;
  edgeTextBg: string;
  linkUp: string;
  linkDown: string;
  linkUnknown: string;
  selectedBorder: string;
}

const GRAPH_THEME_TOKENS: Record<GraphTheme, GraphThemeTokens> = {
  dark: {
    nodeText: "#f8fafc",
    routerBg: "#1d4ed8",
    routerBorder: "#60a5fa",
    switchBg: "#0f766e",
    switchBorder: "#2dd4bf",
    apBg: "#6d28d9",
    apBorder: "#a78bfa",
    hostBg: "#334155",
    hostBorder: "#94a3b8",
    downNodeBg: "#475569",
    downNodeBorder: "#94a3b8",
    edgeText: "#cbd5e1",
    edgeTextBg: "#0f172a",
    linkUp: "#22c55e",
    linkDown: "#ef4444",
    linkUnknown: "#64748b",
    selectedBorder: "#38bdf8",
  },
  light: {
    nodeText: "#f8fafc",
    routerBg: "#1d4ed8",
    routerBorder: "#1e40af",
    switchBg: "#0f766e",
    switchBorder: "#115e59",
    apBg: "#6d28d9",
    apBorder: "#5b21b6",
    hostBg: "#475569",
    hostBorder: "#334155",
    downNodeBg: "#94a3b8",
    downNodeBorder: "#64748b",
    edgeText: "#0f172a",
    edgeTextBg: "#ffffff",
    linkUp: "#15803d",
    linkDown: "#b91c1c",
    linkUnknown: "#475569",
    selectedBorder: "#0284c7",
  },
};

function edgeColor(state: string, tokens: GraphThemeTokens): string {
  if (state === "up") {
    return tokens.linkUp;
  }
  if (state === "down") {
    return tokens.linkDown;
  }
  return tokens.linkUnknown;
}

export const NODE_FONT_SIZE = 23;
export const EDGE_FONT_SIZE = 19;
export const MAX_RENDERED_NODE_FONT_PX = 18;
export const MIN_MOBILE_NODE_FONT_PX = 10.5;

const NODE_FONT_FAMILY = '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';
const NODE_FONT_WEIGHT = 600;
const NODE_LINE_HEIGHT = Math.ceil(NODE_FONT_SIZE * 1.15);
const NODE_PADDING_X = 16;
const NODE_PADDING_Y = 9;
const MIN_HOST_WIDTH = 76;
const MIN_DEVICE_WIDTH = 120;
const MIN_NODE_HEIGHT = 44;

let measureContext: CanvasRenderingContext2D | null | undefined;

function getMeasureContext(): CanvasRenderingContext2D | null {
  if (measureContext !== undefined) {
    return measureContext;
  }
  if (
    typeof document === "undefined" ||
    (typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent))
  ) {
    measureContext = null;
    return null;
  }
  try {
    const canvas = document.createElement("canvas");
    measureContext = canvas.getContext("2d");
  } catch {
    measureContext = null;
  }
  return measureContext;
}

function measureLineWidth(line: string): number {
  const ctx = getMeasureContext();
  if (ctx) {
    ctx.font = `${NODE_FONT_WEIGHT} ${NODE_FONT_SIZE}px ${NODE_FONT_FAMILY}`;
    const metrics = ctx.measureText(line);
    const visualWidth =
      (metrics.actualBoundingBoxLeft ?? 0) + (metrics.actualBoundingBoxRight ?? 0);
    return Math.max(metrics.width, visualWidth);
  }
  return line.length * NODE_FONT_SIZE * 0.62;
}

export function measureNodeDimensions(
  label: string,
  role?: string,
): { width: number; height: number } {
  const lines = label.split("\n").filter((line) => line.length > 0);
  const longestLine = lines.reduce((max, line) => Math.max(max, measureLineWidth(line)), 0);
  const minWidth = role === "host" ? MIN_HOST_WIDTH : MIN_DEVICE_WIDTH;
  const width = Math.max(minWidth, Math.ceil(longestLine + NODE_PADDING_X * 2));
  const lineCount = Math.max(lines.length, 1);
  const height = Math.max(MIN_NODE_HEIGHT, Math.ceil(lineCount * NODE_LINE_HEIGHT + NODE_PADDING_Y * 2));
  return { width, height };
}

export function buildGraphStyle(theme: GraphTheme): StylesheetStyle[] {
  const tokens = GRAPH_THEME_TOKENS[theme];
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        "text-wrap": "wrap",
        "text-valign": "center",
        "text-halign": "center",
        "font-family": NODE_FONT_FAMILY,
        "font-size": NODE_FONT_SIZE,
        "font-weight": NODE_FONT_WEIGHT,
        color: tokens.nodeText,
        width: (ele: NodeSingular) =>
          measureNodeDimensions(String(ele.data("label") ?? ""), String(ele.data("role") ?? ""))
            .width,
        height: (ele: NodeSingular) =>
          measureNodeDimensions(String(ele.data("label") ?? ""), String(ele.data("role") ?? ""))
            .height,
        shape: "round-rectangle",
        "border-width": 2.5,
      },
    },
    {
      selector: 'node[role = "router"]',
      style: {
        "background-color": tokens.routerBg,
        "border-color": tokens.routerBorder,
      },
    },
    {
      selector: 'node[role = "switch"]',
      style: {
        "background-color": tokens.switchBg,
        "border-color": tokens.switchBorder,
      },
    },
    {
      selector: 'node[role = "ap"]',
      style: {
        "background-color": tokens.apBg,
        "border-color": tokens.apBorder,
      },
    },
    {
      selector: 'node[role = "host"]',
      style: {
        "background-color": tokens.hostBg,
        "border-color": tokens.hostBorder,
      },
    },
    {
      selector: 'node[state != "running"]',
      style: {
        "background-color": tokens.downNodeBg,
        "border-color": tokens.downNodeBorder,
      },
    },
    {
      selector: "edge",
      style: {
        width: 4,
        "curve-style": "bezier",
        label: "data(displayLabel)",
        "font-size": EDGE_FONT_SIZE,
        "font-weight": 500,
        "text-wrap": "wrap",
        "text-max-width": "130px",
        "text-rotation": "none",
        "text-margin-y": (ele: EdgeSingular) => Number(ele.data("labelOffsetY") ?? 0),
        color: tokens.edgeText,
        "text-background-color": tokens.edgeTextBg,
        "text-background-opacity": 0.94,
        "text-background-padding": "4px",
        "text-background-shape": "roundrectangle",
        "line-color": (ele) => edgeColor(String(ele.data("state")), tokens),
        "target-arrow-color": (ele) => edgeColor(String(ele.data("state")), tokens),
      },
    },
    {
      selector: "node:selected",
      style: {
        "border-color": tokens.selectedBorder,
        "border-width": 4,
      },
    },
    {
      selector: "edge:selected",
      style: {
        width: 6,
        "underlay-color": tokens.selectedBorder,
        "underlay-padding": 3,
        "underlay-opacity": 0.45,
      },
    },
  ];
}

export interface NodePosition {
  x: number;
  y: number;
}

export const PRESET_LAYOUT_SCALE = {
  x: 1.08,
  y: 1.38,
} as const;

export function scalePresetPosition(pos: NodePosition): NodePosition {
  return {
    x: Math.round(pos.x * PRESET_LAYOUT_SCALE.x),
    y: Math.round(pos.y * PRESET_LAYOUT_SCALE.y),
  };
}

export function unscalePresetPosition(pos: NodePosition): NodePosition {
  return {
    x: Math.round(pos.x / PRESET_LAYOUT_SCALE.x),
    y: Math.round(pos.y / PRESET_LAYOUT_SCALE.y),
  };
}

export function computeAutoPositions(
  nodes: NodeStatus[],
  links: LinkStatus[],
): Map<string, NodePosition> {
  const positions = new Map<string, NodePosition>();
  if (nodes.length === 0) {
    return positions;
  }

  const adj = new Map<string, string[]>();
  const nodeMap = new Map<string, NodeStatus>();
  for (const node of nodes) {
    adj.set(node.name, []);
    nodeMap.set(node.name, node);
  }
  for (const link of links) {
    if (link.endpoints.length !== 2) {
      continue;
    }
    const [a, b] = link.endpoints;
    if (!a || !b || !adj.has(a.node) || !adj.has(b.node)) {
      continue;
    }
    adj.get(a.node)!.push(b.node);
    adj.get(b.node)!.push(a.node);
  }

  const pickRoot = (candidates: NodeStatus[]): string => {
    const sorted = [...candidates].sort((a, b) => {
      const aRouter = isRouterNode(a.name, a.role) ? 1 : 0;
      const bRouter = isRouterNode(b.name, b.role) ? 1 : 0;
      if (aRouter !== bRouter) {
        return bRouter - aRouter;
      }
      const degDiff = (adj.get(b.name)?.length ?? 0) - (adj.get(a.name)?.length ?? 0);
      if (degDiff !== 0) {
        return degDiff;
      }
      return a.name.localeCompare(b.name);
    });
    return sorted[0]!.name;
  };

  const visited = new Set<string>();
  const layers: string[][] = [];

  while (visited.size < nodes.length) {
    const remaining = nodes.filter((n) => !visited.has(n.name));
    const root = pickRoot(remaining);
    const startLayer = layers.length;
    const queue: Array<{ id: string; depth: number }> = [{ id: root, depth: 0 }];
    visited.add(root);

    while (queue.length > 0) {
      const current = queue.shift()!;
      const layerIdx = startLayer + current.depth;
      while (layers.length <= layerIdx) {
        layers.push([]);
      }
      layers[layerIdx]!.push(current.id);

      const neighbors = [...(adj.get(current.id) ?? [])].sort((a, b) => a.localeCompare(b));
      for (const next of neighbors) {
        if (!visited.has(next)) {
          visited.add(next);
          queue.push({ id: next, depth: current.depth + 1 });
        }
      }
    }
  }

  const layerGapX = 320;
  const rowGapY = 160;
  const maxRows = Math.max(...layers.map((layer) => layer.length), 1);
  const totalHeight = (maxRows - 1) * rowGapY;

  layers.forEach((layer, colIdx) => {
    const layerHeight = (layer.length - 1) * rowGapY;
    const startY = (totalHeight - layerHeight) / 2;
    layer.forEach((id, rowIdx) => {
      positions.set(id, {
        x: Math.round(colIdx * layerGapX),
        y: Math.round(startY + rowIdx * rowGapY),
      });
    });
  });

  return positions;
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

export function hasAnyPresetPosition(nodes: NodeStatus[]): boolean {
  return nodes.some((node) => node.position != null);
}

export function resolveNodePositions(
  nodes: NodeStatus[],
  links: LinkStatus[],
): Map<string, NodePosition> {
  if (hasPresetPositions(nodes)) {
    const resolved = new Map<string, NodePosition>();
    for (const node of nodes) {
      if (node.position != null) {
        resolved.set(node.name, scalePresetPosition(node.position));
      }
    }
    return resolved;
  }
  const autoPositions = computeAutoPositions(nodes, links);
  for (const node of nodes) {
    if (node.position != null) {
      autoPositions.set(node.name, scalePresetPosition(node.position));
    }
  }
  return autoPositions;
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

function shortenIface(iface: string): string {
  return iface
    .replace(/^GigabitEthernet/i, "Gi")
    .replace(/^FastEthernet/i, "Fa")
    .replace(/^Ethernet/i, "E")
    .replace(/^ether(\d+)/, "e$1");
}

export function formatCompactLinkLabel(
  link: LinkStatus,
  nodeMap?: Map<string, NodeStatus>,
): string {
  const [a, b] = link.endpoints;
  if (!a || !b) {
    return link.id;
  }
  const aVlan = nodeMap?.get(a.node)?.port_vlans?.[a.interface];
  const bVlan = nodeMap?.get(b.node)?.port_vlans?.[b.interface];
  const vlanTag = aVlan ?? bVlan;
  const iface = shortenIface(aVlan ? a.interface : bVlan ? b.interface : a.interface);
  if (vlanTag) {
    if (vlanTag.startsWith("Trunk")) {
      return `${iface} Trunk`;
    }
    const vlanMatch = vlanTag.match(/^VLAN\s+(\d+)$/i);
    if (vlanMatch) {
      return `${iface} V${vlanMatch[1]}`;
    }
    return `${iface} (${vlanTag})`;
  }
  return `${shortenIface(a.interface)}-${shortenIface(b.interface)}`;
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
  displayLabel: string;
  labelOffsetY: number;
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
      const ssidCount = node.ssids?.length ?? 0;
      label =
        ssidCount > 0
          ? `${node.name} (${platformLabel})\n${ssidCount} ${ssidCount === 1 ? "SSID" : "SSIDs"}`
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
      const posA = nodeMap.get(a!.node)?.position;
      const posB = nodeMap.get(b!.node)?.position;
      const scaledA = posA ? scalePresetPosition(posA) : null;
      const scaledB = posB ? scalePresetPosition(posB) : null;
      const isTightHorizontal =
        scaledA != null &&
        scaledB != null &&
        Math.abs(scaledA.y - scaledB.y) < 20 &&
        Math.abs(scaledA.x - scaledB.x) < 260;
      const data: GraphEdgeData = {
        id: link.id,
        source: a!.node,
        target: b!.node,
        label: formatLinkLabel(link, nodeMap),
        displayLabel: formatCompactLinkLabel(link, nodeMap),
        labelOffsetY: isTightHorizontal ? -54 : 0,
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
