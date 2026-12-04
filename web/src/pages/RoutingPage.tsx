import { useCallback, useEffect, useMemo, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type {
  OspfNeighbor,
  RouteEntry,
  StateSnapshotEvent,
  SwitchMacEntry,
  SwitchVlan,
} from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import type { PageRoute } from "../components/Sidebar";
import { isRouterNode, isSwitchNode } from "../lib/topologyGraph";

interface RoutingPageProps {
  snapshot: StateSnapshotEvent | null;
  onNavigate?: (path: PageRoute) => void;
}

export function RoutingPage({ snapshot, onNavigate }: RoutingPageProps) {
  const routerNames = useMemo(() => {
    const fromSnapshot = snapshot?.nodes
      .filter((node) => isRouterNode(node.name, node.role))
      .map((node) => node.name);
    return fromSnapshot ?? [];
  }, [snapshot?.nodes]);

  const switchNames = useMemo(() => {
    const fromSnapshot = snapshot?.nodes
      .filter((node) => isSwitchNode(node.name, node.role))
      .map((node) => node.name);
    return fromSnapshot ?? [];
  }, [snapshot?.nodes]);

  const [selectedRouter, setSelectedRouter] = useState("");
  const [selectedSwitch, setSelectedSwitch] = useState("");
  const activeRouter = routerNames.includes(selectedRouter) ? selectedRouter : (routerNames[0] ?? "");
  const activeSwitch = switchNames.includes(selectedSwitch) ? selectedSwitch : (switchNames[0] ?? "");
  const [neighbors, setNeighbors] = useState<OspfNeighbor[]>([]);
  const [routes, setRoutes] = useState<Record<string, RouteEntry[]>>({});
  const [switchVlans, setSwitchVlans] = useState<SwitchVlan[]>([]);
  const [macEntries, setMacEntries] = useState<SwitchMacEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [switchError, setSwitchError] = useState<string | null>(null);

  const loadRouting = useCallback(async (routerName: string) => {
    setLoading(true);
    setError(null);
    try {
      const [nbrRes, routesRes] = await Promise.all([
        api.getRouterNeighbors(routerName),
        api.getRouterRoutes(routerName),
      ]);
      setNeighbors(nbrRes.neighbors);
      setRoutes(routesRes.routes);
    } catch (err) {
      setError(formatFriendlyApiError(err));
      setNeighbors([]);
      setRoutes({});
    } finally {
      setLoading(false);
    }
  }, []);

  const loadSwitch = useCallback(async (switchName: string) => {
    setSwitchError(null);
    try {
      const [vlanRes, macRes] = await Promise.all([
        api.getSwitchVlans(switchName),
        api.getSwitchMacTable(switchName),
      ]);
      setSwitchVlans(vlanRes.vlans);
      setMacEntries(macRes.entries);
    } catch (err) {
      setSwitchError(formatFriendlyApiError(err));
      setSwitchVlans([]);
      setMacEntries([]);
    }
  }, []);

  useEffect(() => {
    if (activeRouter) {
      void loadRouting(activeRouter);
    } else {
      setNeighbors([]);
      setRoutes({});
      setLoading(false);
    }
  }, [activeRouter, snapshot, loadRouting]);

  useEffect(() => {
    if (activeSwitch) {
      void loadSwitch(activeSwitch);
    } else {
      setSwitchVlans([]);
      setMacEntries([]);
    }
  }, [activeSwitch, snapshot, loadSwitch]);

  const routeRows = useMemo(() => {
    return Object.entries(routes)
      .sort(([a], [b]) => a.localeCompare(b))
      .flatMap(([prefix, entries]) =>
        entries.map((entry, idx) => ({
          key: `${prefix}-${entry.protocol}-${idx}`,
          entry,
        })),
      );
  }, [routes]);

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 14 }}>
        <div>
          <h1 className="page-title">Routing</h1>
          <p className="page-subtitle">
            Live OSPF neighbor adjacencies and RIB entries across FRR and RouterOS routers.
          </p>
        </div>
        <div className="field-row">
          <label className="field-label">
            Router
            <select
              aria-label="Select router"
              value={activeRouter}
              onChange={(event) => setSelectedRouter(event.target.value)}
            >
              {routerNames.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn"
            style={{ alignSelf: "flex-end" }}
            onClick={() => activeRouter && void loadRouting(activeRouter)}
          >
            Refresh
          </button>
        </div>
      </div>

      {snapshot && !snapshot.running ? (
        <div className="banner banner-warning" role="status" style={{ marginBottom: 14 }}>
          <div className="page-header">
            <span>Lab is stopped. Start it to inspect live OSPF neighbors, routes, and MAC tables.</span>
            {onNavigate ? (
              <button type="button" className="btn btn-primary" onClick={() => onNavigate("/control")}>
                Start lab
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {error ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 14 }}>
          {error}
        </div>
      ) : null}

      <div className="grid-equal">
        <section className="panel" aria-label="OSPF neighbors">
          <div className="panel-header">
            <h2 className="panel-title">OSPF Neighbors ({activeRouter || "-"})</h2>
            <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {neighbors.length} total
            </span>
          </div>
          {loading && neighbors.length === 0 ? (
            <p className="empty-state">Loading OSPF neighbors...</p>
          ) : neighbors.length === 0 ? (
            <p className="empty-state">No OSPF neighbors found.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Neighbor ID</th>
                    <th>State</th>
                    <th>Interface</th>
                    <th>Address</th>
                  </tr>
                </thead>
                <tbody>
                  {neighbors.map((nbr) => (
                    <tr key={`${nbr.neighbor_id}-${nbr.interface}`}>
                      <td className="mono">{nbr.neighbor_id}</td>
                      <td>
                        <StatusBadge
                          label={nbr.state}
                          tone={nbr.state.startsWith("Full") ? "success" : "warning"}
                        />
                      </td>
                      <td className="mono">{nbr.interface}</td>
                      <td className="mono">{nbr.address}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="panel" aria-label="Routing table">
          <div className="panel-header">
            <h2 className="panel-title">Routing Table ({activeRouter || "-"})</h2>
            <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {routeRows.length} entries
            </span>
          </div>
          {loading && routeRows.length === 0 ? (
            <p className="empty-state">Loading routing table...</p>
          ) : routeRows.length === 0 ? (
            <p className="empty-state">No routes found.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Prefix</th>
                    <th>Proto</th>
                    <th>Metric</th>
                    <th>Next Hops</th>
                    <th>Selected</th>
                  </tr>
                </thead>
                <tbody>
                  {routeRows.map(({ key, entry }) => (
                    <tr key={key}>
                      <td className="mono">{entry.prefix}</td>
                      <td className="mono">{entry.protocol}</td>
                      <td className="mono">{entry.metric}</td>
                      <td className="mono">
                        {entry.nexthops
                          .map((nh) => `${nh.ip ?? "direct"} via ${nh.interface}${nh.active ? " *" : ""}`)
                          .join(", ")}
                      </td>
                      <td>
                        <StatusBadge
                          label={entry.selected ? "selected" : "backup"}
                          tone={entry.selected ? "success" : "neutral"}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      <div className="page-header" style={{ marginTop: 22, marginBottom: 14 }}>
        <div>
          <h2 className="page-title" style={{ fontSize: 18 }}>
            Switching (VLAN &amp; MAC Table)
          </h2>
          <p className="page-subtitle">
            Bridge VLAN membership and learned MAC table entries on RouterOS switches.
          </p>
        </div>
        <div className="field-row">
          <label className="field-label">
            Switch
            <select
              aria-label="Select switch"
              value={activeSwitch}
              onChange={(event) => setSelectedSwitch(event.target.value)}
            >
              {switchNames.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn"
            style={{ alignSelf: "flex-end" }}
            onClick={() => activeSwitch && void loadSwitch(activeSwitch)}
          >
            Refresh Switch
          </button>
        </div>
      </div>

      {switchError ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 14 }}>
          {switchError}
        </div>
      ) : null}

      <div className="grid-equal">
        <section className="panel" aria-label="Switch VLAN table">
          <div className="panel-header">
            <h2 className="panel-title">VLAN Table ({activeSwitch || "-"})</h2>
            <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {switchVlans.length} VLANs
            </span>
          </div>
          {switchVlans.length === 0 ? (
            <p className="empty-state">No VLANs configured.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>VLAN ID</th>
                    <th>Name</th>
                    <th>Policy</th>
                    <th>Tagged Ports</th>
                    <th>Untagged Ports</th>
                  </tr>
                </thead>
                <tbody>
                  {switchVlans.map((vlan) => (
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
          )}
        </section>

        <section className="panel" aria-label="Switch MAC table">
          <div className="panel-header">
            <h2 className="panel-title">MAC Table ({activeSwitch || "-"})</h2>
            <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
              {macEntries.length} entries
            </span>
          </div>
          {macEntries.length === 0 ? (
            <p className="empty-state">No MAC entries learned yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>MAC Address</th>
                    <th>VLAN</th>
                    <th>Port</th>
                    <th>Type</th>
                  </tr>
                </thead>
                <tbody>
                  {macEntries.map((entry) => (
                    <tr key={`${entry.mac_address}-${entry.vlan_id}-${entry.interface}`}>
                      <td className="mono">{entry.mac_address}</td>
                      <td className="mono">{entry.vlan_id}</td>
                      <td className="mono">{entry.interface}</td>
                      <td>
                        <StatusBadge
                          label={entry.local ? "local" : entry.dynamic ? "dynamic" : "static"}
                          tone={entry.dynamic ? "success" : "neutral"}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
