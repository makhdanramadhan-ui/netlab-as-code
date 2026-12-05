import type { ElementDefinition, StylesheetStyle } from "cytoscape";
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
        "font-size": 12,
        "font-weight": 600,
        color: tokens.nodeText,
        width: 98,
        height: 46,
        shape: "round-rectangle",
        "border-width": 2,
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
        width: 112,
        height: 48,
      },
    },
    {
      selector: 'node[role = "ap"]',
      style: {
        "background-color": tokens.apBg,
        "border-color": tokens.apBorder,
        width: 124,
        height: 48,
      },
    },
    {
      selector: 'node[role = "host"]',
      style: {
        "background-color": tokens.hostBg,
        "border-color": tokens.hostBorder,
        width: 58,
        height: 38,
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
        width: 3.5,
        "curve-style": "bezier",
        label: "data(label)",
        "font-size": 9,
        "text-wrap": "wrap",
        "text-max-width": "76px",
        "text-rotation": "none",
        "text-margin-y": 0,
        color: tokens.edgeText,
        "text-background-color": tokens.edgeTextBg,
        "text-background-opacity": 0.92,
        "text-background-padding": "2px",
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
  x: 1.16,
  y: 1.1,
} as const;

export function scalePresetPosition(pos: NodePosition): NodePosition {
  return {
    x: Math.round(pos.x * PRESET_LAYOUT_SCALE.x),
    y: Math.round(pos.y * PRESET_LAYOUT_SCALE.y),
  };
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
