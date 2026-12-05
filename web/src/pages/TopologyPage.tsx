import { useCallback, useEffect, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type {
  ApWirelessResponse,
  RouterInterfacesResponse,
  RouterNeighborsResponse,
  StateSnapshotEvent,
  SwitchVlansResponse,
} from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import type { PageRoute } from "../components/Sidebar";
import { TopologyGraph, type TopologySelection } from "../components/TopologyGraph";
import {
  formatPlatformLabel,
  isApNode,
  isRouterNode,
  isRouterToRouterLink,
  isSwitchNode,
} from "../lib/topologyGraph";

interface TopologyPageProps {
  snapshot: StateSnapshotEvent | null;
  loading: boolean;
  error: string | null;
  theme: "dark" | "light";
  onRefresh: () => Promise<void>;
  onNavigate?: (path: PageRoute) => void;
}

export function TopologyPage({
  snapshot,
  loading,
  error,
  theme,
  onRefresh,
  onNavigate,
}: TopologyPageProps) {
  const [selection, setSelection] = useState<TopologySelection | null>(null);
  const [routerIfaces, setRouterIfaces] = useState<RouterInterfacesResponse | null>(null);
  const [routerNeighbors, setRouterNeighbors] = useState<RouterNeighborsResponse | null>(null);
  const [switchVlans, setSwitchVlans] = useState<SwitchVlansResponse | null>(null);
  const [apWireless, setApWireless] = useState<ApWirelessResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [linkActionBusy, setLinkActionBusy] = useState(false);
  const [linkActionError, setLinkActionError] = useState<string | null>(null);

  const selectedNode =
    selection?.kind === "node"
      ? snapshot?.nodes.find((node) => node.name === selection.id) ?? null
      : selection === null && snapshot && snapshot.nodes.length > 0
        ? snapshot.nodes.find((node) => isRouterNode(node.name, node.role)) ?? snapshot.nodes[0] ?? null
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

  const loadSwitchDetails = useCallback(async (switchName: string) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const res = await api.getSwitchVlans(switchName);
      setSwitchVlans(res);
    } catch (err) {
      setDetailError(formatFriendlyApiError(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const loadApDetails = useCallback(async (apName: string) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const res = await api.getApWireless(apName);
      setApWireless(res);
    } catch (err) {
      setDetailError(formatFriendlyApiError(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!selectedNode) {
      setRouterIfaces(null);
      setRouterNeighbors(null);
      setSwitchVlans(null);
      setApWireless(null);
      setDetailError(null);
      return;
    }
    if (isRouterNode(selectedNode.name, selectedNode.role)) {
      setSwitchVlans(null);
      setApWireless(null);
      void loadRouterDetails(selectedNode.name, selectedNode.state === "running");
      return;
    }
    if (isSwitchNode(selectedNode.name, selectedNode.role)) {
      setRouterIfaces(null);
      setRouterNeighbors(null);
      setApWireless(null);
      void loadSwitchDetails(selectedNode.name);
      return;
    }
    if (isApNode(selectedNode.name, selectedNode.role)) {
      setRouterIfaces(null);
      setRouterNeighbors(null);
      setSwitchVlans(null);
      void loadApDetails(selectedNode.name);
      return;
    }
    setRouterIfaces(null);
    setRouterNeighbors(null);
    setSwitchVlans(null);
    setApWireless(null);
    setDetailError(null);
  }, [selectedNode, snapshot?.links, loadRouterDetails, loadSwitchDetails, loadApDetails]);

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
          <div className="page-header">
            <span>
              Lab is stopped. Start it to inspect live OSPF adjacencies, routes, and link state.
            </span>
            <div className="btn-group">
              {onNavigate ? (
                <>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => onNavigate("/control")}
                  >
                    Start it
                  </button>
                  <button type="button" className="btn" onClick={() => onNavigate("/labs")}>
                    Switch lab
                  </button>
                </>
              ) : null}
            </div>
          </div>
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
              dimmed={!snapshot.running}
            />
          ) : (
            <div className="empty-state">
              No topology data available.{" "}
              {onNavigate ? (
                <button type="button" className="btn" onClick={() => onNavigate("/labs")}>
                  Choose a lab
                </button>
              ) : null}
            </div>
          )}
        </section>

        <aside className="panel inspector-panel" aria-label="Selected element details">
          <div className="panel-header">
            <h2 className="panel-title">Inspector</h2>
          </div>

          {!selectedNode && !selectedLink ? (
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

              {isRouterNode(selectedNode.name, selectedNode.role) ? (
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
                        <table className="inspector-table">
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
                                <td className="mono nowrap-cell">{iface.name}</td>
                                <td className="mono addr-cell">
                                  {iface.addresses.map((addr) => (
                                    <div key={addr}>{addr}</div>
                                  ))}
                                </td>
                                <td>
                                  {iface.oper_up === null ? (
                                    <StatusBadge label="unknown" tone="neutral" />
                                  ) : isSwitchNode(selectedNode.name, selectedNode.role) ? (
                <>
                  {detailError ? (
                    <div className="banner banner-error" role="alert">
                      {detailError}
                    </div>
                  ) : null}
                  {detailLoading && !switchVlans ? (
                    <p className="empty-state">Loading switch VLANs...</p>
                  ) : null}
                  {switchVlans ? (
                    <>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          VLANs ({switchVlans.switch})
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>VLAN</th>
                                <th>Name</th>
                                <th>Policy</th>
                                <th>Tagged</th>
                                <th>Untagged</th>
                              </tr>
                            </thead>
                            <tbody>
                              {switchVlans.vlans.map((vlan) => (
                                <tr key={vlan.vlan_id}>
                                  <td className="mono">{vlan.vlan_id}</td>
                                  <td>{vlan.name || "-"}</td>
                                  <td>
                                    <StatusBadge
                                      label={vlan.isolated ? "isolated" : "routed"}
                                      tone={vlan.isolated ? "warning" : "success"}
                                    />
                                  </td>
                                  <td className="mono">{vlan.tagged.join(", ") || "-"}</td>
                                  <td className="mono">{vlan.untagged.join(", ") || "-"}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          Switch Ports
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>Port</th>
                                <th>Mode</th>
                                <th>VLANs</th>
                                <th>State</th>
                              </tr>
                            </thead>
                            <tbody>
                              {switchVlans.ports.map((port) => (
                                <tr key={port.name}>
                                  <td className="mono">{port.name}</td>
                                  <td className="mono">{port.mode}</td>
                                  <td className="mono">
                                    {port.mode === "access"
                                      ? `VLAN ${port.access_vlan ?? "-"}`
                                      : `Trunk ${port.allowed_vlans.join(",")}`}
                                  </td>
                                  <td>
                                    {port.oper_up === null ? (
                                      <StatusBadge label="unknown" tone="neutral" />
                                    ) : (
                                      <StatusBadge
                                        label={port.oper_up ? "up" : "down"}
                                        tone={port.oper_up ? "success" : "danger"}
                                      />
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </>
                  ) : null}
                </>
              ) : (
                                    <StatusBadge
                                      label={iface.oper_up ? "up" : "down"}
                                      tone={iface.oper_up ? "success" : "danger"}
                                    />
                                  )}
                                </td>
                                <td className="mono nowrap-cell">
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
                    ) : isSwitchNode(selectedNode.name, selectedNode.role) ? (
                <>
                  {detailError ? (
                    <div className="banner banner-error" role="alert">
                      {detailError}
                    </div>
                  ) : null}
                  {detailLoading && !switchVlans ? (
                    <p className="empty-state">Loading switch VLANs...</p>
                  ) : null}
                  {switchVlans ? (
                    <>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          VLANs ({switchVlans.switch})
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>VLAN</th>
                                <th>Name</th>
                                <th>Policy</th>
                                <th>Tagged</th>
                                <th>Untagged</th>
                              </tr>
                            </thead>
                            <tbody>
                              {switchVlans.vlans.map((vlan) => (
                                <tr key={vlan.vlan_id}>
                                  <td className="mono">{vlan.vlan_id}</td>
                                  <td>{vlan.name || "-"}</td>
                                  <td>
                                    <StatusBadge
                                      label={vlan.isolated ? "isolated" : "routed"}
                                      tone={vlan.isolated ? "warning" : "success"}
                                    />
                                  </td>
                                  <td className="mono">{vlan.tagged.join(", ") || "-"}</td>
                                  <td className="mono">{vlan.untagged.join(", ") || "-"}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          Switch Ports
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>Port</th>
                                <th>Mode</th>
                                <th>VLANs</th>
                                <th>State</th>
                              </tr>
                            </thead>
                            <tbody>
                              {switchVlans.ports.map((port) => (
                                <tr key={port.name}>
                                  <td className="mono">{port.name}</td>
                                  <td className="mono">{port.mode}</td>
                                  <td className="mono">
                                    {port.mode === "access"
                                      ? `VLAN ${port.access_vlan ?? "-"}`
                                      : `Trunk ${port.allowed_vlans.join(",")}`}
                                  </td>
                                  <td>
                                    {port.oper_up === null ? (
                                      <StatusBadge label="unknown" tone="neutral" />
                                    ) : (
                                      <StatusBadge
                                        label={port.oper_up ? "up" : "down"}
                                        tone={port.oper_up ? "success" : "danger"}
                                      />
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </>
                  ) : null}
                </>
              ) : (
                      <p className="empty-state">No OSPF neighbors reported.</p>
                    )}
                  </div>
                </>
              ) : isSwitchNode(selectedNode.name, selectedNode.role) ? (
                <>
                  {detailError ? (
                    <div className="banner banner-error" role="alert">
                      {detailError}
                    </div>
                  ) : null}
                  {detailLoading && !switchVlans ? (
                    <p className="empty-state">Loading switch VLANs...</p>
                  ) : null}
                  {switchVlans ? (
                    <>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          VLANs ({switchVlans.switch})
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>VLAN</th>
                                <th>Name</th>
                                <th>Policy</th>
                                <th>Tagged</th>
                                <th>Untagged</th>
                              </tr>
                            </thead>
                            <tbody>
                              {switchVlans.vlans.map((vlan) => (
                                <tr key={vlan.vlan_id}>
                                  <td className="mono">{vlan.vlan_id}</td>
                                  <td>{vlan.name || "-"}</td>
                                  <td>
                                    <StatusBadge
                                      label={vlan.isolated ? "isolated" : "routed"}
                                      tone={vlan.isolated ? "warning" : "success"}
                                    />
                                  </td>
                                  <td className="mono">{vlan.tagged.join(", ") || "-"}</td>
                                  <td className="mono">{vlan.untagged.join(", ") || "-"}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          Switch Ports
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>Port</th>
                                <th>Mode</th>
                                <th>VLANs</th>
                                <th>State</th>
                              </tr>
                            </thead>
                            <tbody>
                              {switchVlans.ports.map((port) => (
                                <tr key={port.name}>
                                  <td className="mono">{port.name}</td>
                                  <td className="mono">{port.mode}</td>
                                  <td className="mono">
                                    {port.mode === "access"
                                      ? `VLAN ${port.access_vlan ?? "-"}`
                                      : `Trunk ${port.allowed_vlans.join(",")}`}
                                  </td>
                                  <td>
                                    {port.oper_up === null ? (
                                      <StatusBadge label="unknown" tone="neutral" />
                                    ) : (
                                      <StatusBadge
                                        label={port.oper_up ? "up" : "down"}
                                        tone={port.oper_up ? "success" : "danger"}
                                      />
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </>
                  ) : null}
                </>
              ) : isApNode(selectedNode.name, selectedNode.role) ? (
                <>
                  {detailError ? (
                    <div className="banner banner-error" role="alert">
                      {detailError}
                    </div>
                  ) : null}
                  {detailLoading && !apWireless ? (
                    <p className="empty-state">Loading wireless configuration...</p>
                  ) : null}
                  {apWireless ? (
                    <>
                      <div className="banner banner-warning" role="status">
                        {apWireless.limitation_note}
                      </div>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          SSIDs ({apWireless.ap}, {apWireless.country})
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>SSID</th>
                                <th>VLAN</th>
                                <th>Security</th>
                                <th>Isolation</th>
                              </tr>
                            </thead>
                            <tbody>
                              {apWireless.ssids.map((ssid) => (
                                <tr key={ssid.name}>
                                  <td className="mono">{ssid.name}</td>
                                  <td className="mono">VLAN {ssid.vlan_id}</td>
                                  <td className="mono">{ssid.security}</td>
                                  <td>
                                    <StatusBadge
                                      label={ssid.guest_isolation ? "isolated" : "standard"}
                                      tone={ssid.guest_isolation ? "warning" : "neutral"}
                                    />
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                      <div>
                        <h3 className="panel-title" style={{ marginBottom: 8 }}>
                          Radios (uplink {apWireless.uplink})
                        </h3>
                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>Radio</th>
                                <th>Band</th>
                                <th>Channel</th>
                                <th>Width</th>
                              </tr>
                            </thead>
                            <tbody>
                              {apWireless.radios.map((radio) => (
                                <tr key={radio.name}>
                                  <td className="mono">{radio.name}</td>
                                  <td className="mono">{radio.band}</td>
                                  <td className="mono">{radio.channel}</td>
                                  <td className="mono">{radio.htmode}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </>
                  ) : null}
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

      {snapshot?.nodes.some((n) => isApNode(n.name, n.role)) ? (
        <section className="panel" style={{ marginTop: 14 }} aria-label="Wireless access points">
          <div className="panel-header">
            <h2 className="panel-title">Wireless Access Points</h2>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Config and wired VLAN bridging verified in lab; radio requires physical hardware
            </span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>AP</th>
                  <th>Platform</th>
                  <th>State</th>
                  <th>SSIDs and VLANs</th>
                </tr>
              </thead>
              <tbody>
                {snapshot.nodes
                  .filter((n) => isApNode(n.name, n.role))
                  .map((apNode) => (
                    <tr key={apNode.name}>
                      <td className="mono">{apNode.name}</td>
                      <td>
                        <StatusBadge
                          label={formatPlatformLabel(apNode.platform)}
                          tone="neutral"
                        />
                      </td>
                      <td>
                        <StatusBadge
                          label={apNode.state}
                          tone={apNode.state === "running" ? "success" : "danger"}
                        />
                      </td>
                      <td className="mono">
                        {(apNode.ssids ?? [])
                          .map(
                            (s) =>
                              `${s.name} (VLAN ${s.vlan_id}${s.guest_isolation ? ", isolated" : ""})`,
                          )
                          .join(" | ") || "-"}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </div>
  );
}
