import { useEffect, useRef } from "react";
import cytoscape, { type Core } from "cytoscape";
import type { LinkStatus, NodeStatus, RouterNeighborSummary } from "../api/types";
import { buildGraphElements, hasPresetPositions } from "../lib/topologyGraph";

export type TopologySelection =
  | { kind: "node"; id: string }
  | { kind: "link"; id: string }
  | null;

interface TopologyGraphProps {
  nodes: NodeStatus[];
  links: LinkStatus[];
  neighbors: RouterNeighborSummary[];
  selection: TopologySelection;
  onSelect?: (selection: TopologySelection) => void;
  theme: "dark" | "light";
  height?: number;
}

function edgeColor(state: string): string {
  if (state === "up") {
    return "#22c55e";
  }
  if (state === "down") {
    return "#ef4444";
  }
  return "#64748b";
}

export function TopologyGraph({
  nodes,
  links,
  neighbors,
  selection,
  onSelect,
  theme,
  height,
}: TopologyGraphProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<Core | null>(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) {
      return;
    }

    const cy = cytoscape({
      container,
      elements: [],
      layout: { name: "preset" },
      userZoomingEnabled: true,
      userPanningEnabled: true,
      boxSelectionEnabled: false,
      autoungrabify: true,
      style: [
        {
          selector: "node",
          style: {
            label: "data(label)",
            "text-wrap": "wrap",
            "text-valign": "center",
            "text-halign": "center",
            "font-size": 12,
            "font-weight": 600,
            color: "#f8fafc",
            width: 98,
            height: 46,
            shape: "round-rectangle",
            "border-width": 2,
          },
        },
        {
          selector: 'node[role = "router"]',
          style: {
            "background-color": "#1d4ed8",
            "border-color": "#60a5fa",
          },
        },
        {
          selector: 'node[role = "switch"]',
          style: {
            "background-color": "#0f766e",
            "border-color": "#2dd4bf",
            width: 112,
            height: 48,
          },
        },
        {
          selector: 'node[role = "ap"]',
          style: {
            "background-color": "#6d28d9",
            "border-color": "#a78bfa",
            width: 168,
            height: 52,
          },
        },
        {
          selector: 'node[role = "host"]',
          style: {
            "background-color": "#334155",
            "border-color": "#94a3b8",
            width: 58,
            height: 38,
          },
        },
        {
          selector: 'node[state != "running"]',
          style: {
            "background-color": "#475569",
            "border-color": "#94a3b8",
          },
        },
        {
          selector: "edge",
          style: {
            width: 4,
            "curve-style": "bezier",
            label: "data(label)",
            "font-size": 10,
            "text-wrap": "wrap",
            "text-rotation": "none",
            "text-margin-y": 0,
            color: theme === "dark" ? "#cbd5e1" : "#1e293b",
            "text-background-color": theme === "dark" ? "#0b1017" : "#f4f7fb",
            "text-background-opacity": 0.9,
            "text-background-padding": "2px",
            "line-color": (ele) => edgeColor(String(ele.data("state"))),
            "target-arrow-color": (ele) => edgeColor(String(ele.data("state"))),
          },
        },
        {
          selector: "node:selected",
          style: {
            "border-color": "#38bdf8",
            "border-width": 4,
          },
        },
        {
          selector: "edge:selected",
          style: {
            width: 6,
            "underlay-color": "#38bdf8",
            "underlay-padding": 3,
            "underlay-opacity": 0.45,
          },
        },
      ],
    });

    cy.on("tap", "node", (evt) => {
      onSelectRef.current?.({ kind: "node", id: evt.target.id() });
    });

    cy.on("tap", "edge", (evt) => {
      onSelectRef.current?.({ kind: "link", id: evt.target.id() });
    });

    cyRef.current = cy;

    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [theme]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) {
      return;
    }
    const elements = buildGraphElements(nodes, links, neighbors);
    const usePreset = hasPresetPositions(nodes);
    cy.batch(() => {
      cy.elements().remove();
      cy.add(elements);
      cy.layout(
        usePreset
          ? { name: "preset" }
          : {
              name: "cose",
              animate: false,
              randomize: false,
              nodeRepulsion: () => 8000,
              idealEdgeLength: () => 120,
              padding: 28,
            },
      ).run();
    });
    cy.fit(undefined, 28);
  }, [nodes, links, neighbors]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) {
      return;
    }
    cy.elements().unselect();
    if (selection) {
      cy.getElementById(selection.id).select();
    }
  }, [selection]);

  return (
    <div>
      <div
        ref={containerRef}
        className="graph-frame"
        style={height ? { height } : undefined}
        data-testid="topology-graph"
        data-node-count={nodes.length}
        data-link-count={links.length}
        aria-label="Network topology graph"
      />
      <div className="graph-legend">
        <span className="legend-item">
          <span className="legend-swatch" style={{ backgroundColor: "#22c55e" }} />
          Link up
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ backgroundColor: "#ef4444" }} />
          Link down
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ backgroundColor: "#64748b" }} />
          Unknown / stopped
        </span>
      </div>
      {onSelect ? (
        <div className="chip-list" aria-label="Topology elements">
          {nodes.map((node) => (
            <button
              key={node.name}
              type="button"
              className="chip-btn mono"
              aria-pressed={selection?.kind === "node" && selection.id === node.name}
              onClick={() => onSelect({ kind: "node", id: node.name })}
            >
              {node.name} ({node.state})
            </button>
          ))}
          {links.map((link) => (
            <button
              key={link.id}
              type="button"
              className="chip-btn mono"
              aria-pressed={selection?.kind === "link" && selection.id === link.id}
              data-link-state={link.state}
              onClick={() => onSelect({ kind: "link", id: link.id })}
            >
              {link.id} [{link.state}]
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
