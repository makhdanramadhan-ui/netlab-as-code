import { useCallback, useEffect, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type {
  RouterInterfacesResponse,
  RouterNeighborsResponse,
  StateSnapshotEvent,
} from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { TopologyGraph, type TopologySelection } from "../components/TopologyGraph";
import { formatPlatformLabel, isRouterNode, isRouterToRouterLink } from "../lib/topologyGraph";

interface TopologyPageProps {
  snapshot: StateSnapshotEvent | null;
  loading: boolean;
  error: string | null;
  theme: "dark" | "light";
  onRefresh: () => Promise<void>;
}

export function TopologyPage({ snapshot, loading, error, theme, onRefresh }: TopologyPageProps) {
  const [selection, setSelection] = useState<TopologySelection>({ kind: "node", id: "r1" });
  const [routerIfaces, setRouterIfaces] = useState<RouterInterfacesResponse | null>(null);
  const [routerNeighbors, setRouterNeighbors] = useState<RouterNeighborsResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [linkActionBusy, setLinkActionBusy] = useState(false);
  const [linkActionError, setLinkActionError] = useState<string | null>(null);

  const selectedNode =
    selection?.kind === "node"
      ? snapshot?.nodes.find((node) => node.name === selection.id) ?? null
      : null;

  const selectedLink =
    selection?.kind === "link"
      ? snapshot?.links.find((link) => link.id === selection.id) ?? null
      : null;

  const loadRouterDetails = useCallback(async (routerName: string, labRunning: boolean) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const ifacesPromise = api.getRouterInterfaces(routerName);
      const neighborsPromise = labRunning
        ? api.getRouterNeighbors(routerName)
        : Promise.resolve<RouterNeighborsResponse>({ router: routerName, neighbors: [] });
      const [ifacesRes, neighborsRes] = await Promise.all([ifacesPromise, neighborsPromise]);
      setRouterIfaces(ifacesRes);
      setRouterNeighbors(neighborsRes);
    } catch (err) {
      setDetailError(formatFriendlyApiError(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!selectedNode || !isRouterNode(selectedNode.name)) {
      setRouterIfaces(null);
      setRouterNeighbors(null);
      setDetailError(null);
      return;
    }
    void loadRouterDetails(selectedNode.name, selectedNode.state === "running");
  }, [selectedNode, snapshot?.links, loadRouterDetails]);

  const handleLinkToggle = async (linkId: string, up: boolean) => {
    setLinkActionBusy(true);
    setLinkActionError(null);
    try {
      if (up) {
        await api.setLinkUp(linkId);
      } else {
        await api.setLinkDown(linkId);
      }
      await onRefresh();
    } catch (err) {
      setLinkActionError(formatFriendlyApiError(err));
    } finally {
      setLinkActionBusy(false);
    }
  };

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 14 }}>
        <div>
          <h1 className="page-title">Topology</h1>
          <p className="page-subtitle">
            Live containerlab graph, router interfaces, OSPF adjacencies, and link state controls.
          </p>
        </div>
        <button type="button" className="btn" onClick={() => void onRefresh()}>
          Refresh
        </button>
      </div>

      {error ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 14 }}>
          {error}
        </div>
      ) : null}

      {snapshot && !snapshot.running ? (
        <div className="banner banner-warning" role="status" style={{ marginBottom: 14 }}>
          Lab is not running. Start and deploy the lab on the Control page to inspect live OSPF
          state.
        </div>
      ) : null}

      <div className="grid-two">
        <section className="panel" aria-label="Topology canvas">
          <div className="panel-header">
            <h2 className="panel-title">Lab Graph</h2>
            {snapshot ? (
              <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                {snapshot.nodes.length} nodes / {snapshot.links.length} links
              </span>
            ) : null}
          </div>
          {loading && !snapshot ? (
            <p className="empty-state">Loading topology...</p>
          ) : snapshot ? (
            <TopologyGraph
              nodes={snapshot.nodes}
              links={snapshot.links}
              neighbors={snapshot.neighbors}
              selection={selection}
              onSelect={(next) => {
                setLinkActionError(null);
                setSelection(next);
              }}
              theme={theme}
            />
          ) : (
            <p className="empty-state">No topology data available.</p>
          )}
        </section>

        <aside className="panel" aria-label="Selected element details">
          <div className="panel-header">
            <h2 className="panel-title">Inspector</h2>
          </div>

          {!selection ? (
            <p className="empty-state">Select a router, host, or link in the graph.</p>
          ) : null}

          {selectedNode ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div className="kv-grid">
                <div className="kv-card">
                  <div className="kv-label">Node</div>
                  <div className="kv-value mono">{selectedNode.name}</div>
                </div>
                <div className="kv-card">
                  <div className="kv-label">Platform</div>
                  <div className="kv-value">
                    <StatusBadge
                      label={formatPlatformLabel(
                        selectedNode.platform ?? (isRouterNode(selectedNode.name) ? "frr" : "host"),
                      )}
                      tone={selectedNode.platform === "routeros" ? "warning" : "neutral"}
                    />
                  </div>
                </div>
                <div className="kv-card">
                  <div className="kv-label">State</div>
                  <div className="kv-value">
                    <StatusBadge
                      label={selectedNode.state}
                      tone={selectedNode.state === "running" ? "success" : "danger"}
                    />
                  </div>
                </div>
                <div className="kv-card">
                  <div className="kv-label">Mgmt IP</div>
                  <div className="kv-value mono" style={{ fontSize: 13 }}>
                    {selectedNode.management_ip ?? "-"}
                  </div>
                </div>
              </div>

              {isRouterNode(selectedNode.name) ? (
                <>
                  {detailError ? (
                    <div className="banner banner-error" role="alert">
                      {detailError}
                    </div>
                  ) : null}
                  {detailLoading && !routerIfaces ? (
                    <p className="empty-state">Loading router details...</p>
                  ) : null}
                  {routerIfaces ? (
                    <div>
                      <h3 className="panel-title" style={{ marginBottom: 8 }}>
                        Interfaces ({routerIfaces.router_id})
                      </h3>
                      <div className="table-wrap">
                        <table>
                          <thead>
                            <tr>
                              <th>Interface</th>
                              <th>Addresses</th>
                              <th>State</th>
                              <th>OSPF</th>
                            </tr>
                          </thead>
                          <tbody>
                            {routerIfaces.interfaces.map((iface) => (
                              <tr key={iface.name}>
                                <td className="mono">{iface.name}</td>
                                <td className="mono">{iface.addresses.join(", ")}</td>
                                <td>
                                  {iface.oper_up === null ? (
                                    <StatusBadge label="unknown" tone="neutral" />
                                  ) : (
                                    <StatusBadge
                                      label={iface.oper_up ? "up" : "down"}
                                      tone={iface.oper_up ? "success" : "danger"}
                                    />
                                  )}
                                </td>
                                <td className="mono">
                                  {iface.passive
                                    ? "passive"
                                    : iface.ospf_cost !== null
                                      ? `cost ${iface.ospf_cost}`
                                      : "-"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ) : null}

                  <div>
                    <h3 className="panel-title" style={{ marginBottom: 8 }}>
                      OSPF Neighbors
                    </h3>
                    {selectedNode.state !== "running" ? (
                      <p className="empty-state">Container is not running.</p>
                    ) : routerNeighbors && routerNeighbors.neighbors.length > 0 ? (
                      <div className="table-wrap">
                        <table>
                          <thead>
                            <tr>
                              <th>Neighbor ID</th>
                              <th>Interface</th>
                              <th>Address</th>
                              <th>State</th>
                            </tr>
                          </thead>
                          <tbody>
                            {routerNeighbors.neighbors.map((nbr) => (
                              <tr key={`${nbr.neighbor_id}-${nbr.interface}`}>
                                <td className="mono">{nbr.neighbor_id}</td>
                                <td className="mono">{nbr.interface}</td>
                                <td className="mono">{nbr.address}</td>
                                <td>
                                  <StatusBadge
                                    label={nbr.state}
                                    tone={nbr.state.startsWith("Full") ? "success" : "warning"}
                                  />
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="empty-state">No OSPF neighbors reported.</p>
                    )}
                  </div>
                </>
              ) : (
                <div className="banner banner-info">
                  Host container <span className="mono">{selectedNode.name}</span> ({selectedNode.image}).
                </div>
              )}
            </div>
          ) : null}

          {selectedLink ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div className="kv-grid">
                <div className="kv-card">
                  <div className="kv-label">Link</div>
                  <div className="kv-value mono" style={{ fontSize: 13 }}>
                    {selectedLink.id}
                  </div>
                </div>
                <div className="kv-card">
                  <div className="kv-label">State</div>
                  <div className="kv-value">
                    <StatusBadge
                      label={selectedLink.state}
                      tone={
                        selectedLink.state === "up"
                          ? "success"
                          : selectedLink.state === "down"
                            ? "danger"
                            : "neutral"
                      }
                    />
                  </div>
                </div>
              </div>

              {linkActionError ? (
                <div className="banner banner-error" role="alert">
                  {linkActionError}
                </div>
              ) : null}

              {isRouterToRouterLink(selectedLink) ? (
                <div className="btn-group">
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={linkActionBusy || !snapshot?.running || selectedLink.state === "down"}
                    onClick={() => void handleLinkToggle(selectedLink.id, false)}
                  >
                    Take down
                  </button>
                  <button
                    type="button"
                    className="btn btn-success"
                    disabled={linkActionBusy || !snapshot?.running || selectedLink.state === "up"}
                    onClick={() => void handleLinkToggle(selectedLink.id, true)}
                  >
                    Bring up
                  </button>
                </div>
              ) : (
                <p className="empty-state">
                  Only router-to-router links can be toggled from the dashboard.
                </p>
              )}
            </div>
          ) : null}
        </aside>
      </div>
    </div>
  );
}
