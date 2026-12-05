import { useEffect, useRef } from "react";
import cytoscape, { type Core } from "cytoscape";
import type { LinkStatus, NodePosition, NodeStatus, RouterNeighborSummary } from "../api/types";
import {
  MAX_RENDERED_NODE_FONT_PX,
  MIN_MOBILE_NODE_FONT_PX,
  NODE_FONT_SIZE,
  buildGraphElements,
  buildGraphStyle,
  resolveNodePositions,
  unscalePresetPosition,
} from "../lib/topologyGraph";

function fitGraphToContainer(cy: Core, container: HTMLDivElement): void {
  if (cy.elements().length === 0) {
    return;
  }
  cy.fit(undefined, 12);
  const maxReadableZoom = MAX_RENDERED_NODE_FONT_PX / NODE_FONT_SIZE;
  if (cy.zoom() > maxReadableZoom) {
    cy.zoom(maxReadableZoom);
    cy.center();
  }
  if (container.clientWidth > 0 && container.clientWidth < 480) {
    const minReadableZoom = MIN_MOBILE_NODE_FONT_PX / NODE_FONT_SIZE;
    if (cy.zoom() < minReadableZoom) {
      cy.zoom(minReadableZoom);
      const core = cy.nodes('[role = "router"], [role = "switch"]');
      cy.center(core.length > 0 ? core : undefined);
    }
  }
}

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
  onSavePositions?: (positions: Record<string, NodePosition>) => void | Promise<void>;
  theme: "dark" | "light";
  height?: number;
  dimmed?: boolean;
}

export function TopologyGraph({
  nodes,
  links,
  neighbors,
  selection,
  onSelect,
  onSavePositions,
  theme,
  height,
  dimmed = false,
}: TopologyGraphProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<Core | null>(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const onSavePositionsRef = useRef(onSavePositions);
  onSavePositionsRef.current = onSavePositions;
  const pendingPositionsRef = useRef<Record<string, NodePosition>>({});
  const saveTimerRef = useRef<number | null>(null);
  const initialThemeRef = useRef(theme);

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
      autoungrabify: !onSavePositionsRef.current,
      style: buildGraphStyle(initialThemeRef.current),
    });

    cy.on("tap", "node", (evt) => {
      onSelectRef.current?.({ kind: "node", id: evt.target.id() });
    });

    cy.on("tap", "edge", (evt) => {
      onSelectRef.current?.({ kind: "link", id: evt.target.id() });
    });

    cy.on("dragfree", "node", (evt) => {
      if (!onSavePositionsRef.current) {
        return;
      }
      const node = evt.target;
      const pos = node.position();
      pendingPositionsRef.current[node.id()] = unscalePresetPosition({ x: pos.x, y: pos.y });
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
      saveTimerRef.current = window.setTimeout(() => {
        saveTimerRef.current = null;
        const batch = { ...pendingPositionsRef.current };
        pendingPositionsRef.current = {};
        if (Object.keys(batch).length > 0) {
          void onSavePositionsRef.current?.(batch);
        }
      }, 250);
    });

    cyRef.current = cy;

    const resizeObserver =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => {
            cy.resize();
            fitGraphToContainer(cy, container);
          })
        : null;
    resizeObserver?.observe(container);

    return () => {
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
      resizeObserver?.disconnect();
      cy.destroy();
      cyRef.current = null;
    };
  }, []);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) {
      return;
    }
    cy.autoungrabify(!onSavePositions);
  }, [onSavePositions]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) {
      return;
    }
    cy.style(buildGraphStyle(theme));
  }, [theme]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) {
      return;
    }
    const elements = buildGraphElements(nodes, links, neighbors);
    const resolvedPositions = resolveNodePositions(nodes, links);
    cy.batch(() => {
      cy.elements().remove();
      cy.add(elements);
      cy.layout({
        name: "preset",
        positions: Object.fromEntries(resolvedPositions),
      }).run();
    });
    const container = containerRef.current;
    if (container) {
      fitGraphToContainer(cy, container);
    } else {
      cy.fit(undefined, 12);
    }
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
        className={`graph-frame${dimmed ? " graph-dimmed" : ""}`}
        style={height ? { height } : undefined}
        data-testid="topology-graph"
        data-node-count={nodes.length}
        data-link-count={links.length}
        aria-label="Network topology graph"
      />
      <div className="graph-legend">
        <span className="legend-item">
          <span className="legend-swatch" style={{ backgroundColor: "var(--success)" }} />
          Link up
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ backgroundColor: "var(--danger)" }} />
          Link down
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ backgroundColor: "var(--neutral)" }} />
          Unknown / stopped
        </span>
        <span className="graph-pan-hint">
          {onSavePositions
            ? "Drag nodes to arrange, drag canvas to pan, scroll to zoom"
            : "Drag to pan, pinch or scroll to zoom"}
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
