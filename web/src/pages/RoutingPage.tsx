import { useCallback, useEffect, useMemo, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type {
  OspfNeighbor,
  RouteEntry,
  StateSnapshotEvent,
} from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { isRouterNode } from "../lib/topologyGraph";

interface RoutingPageProps {
  snapshot: StateSnapshotEvent | null;
}

export function RoutingPage({ snapshot }: RoutingPageProps) {
  const routerNames = useMemo(() => {
    const fromSnapshot = snapshot?.nodes
      .filter((node) => isRouterNode(node.name))
      .map((node) => node.name);
    return fromSnapshot && fromSnapshot.length > 0 ? fromSnapshot : ["r1", "r2", "r3", "r4"];
  }, [snapshot?.nodes]);

  const [selectedRouter, setSelectedRouter] = useState("r1");
  const [neighbors, setNeighbors] = useState<OspfNeighbor[]>([]);
  const [routes, setRoutes] = useState<Record<string, RouteEntry[]>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  useEffect(() => {
    void loadRouting(selectedRouter);
  }, [selectedRouter, snapshot, loadRouting]);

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
              value={selectedRouter}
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
            onClick={() => void loadRouting(selectedRouter)}
          >
            Refresh
          </button>
        </div>
      </div>

      {error ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 14 }}>
          {error}
        </div>
      ) : null}

      <div className="grid-equal">
        <section className="panel" aria-label="OSPF neighbors">
          <div className="panel-header">
            <h2 className="panel-title">OSPF Neighbors ({selectedRouter})</h2>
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
            <h2 className="panel-title">Routing Table ({selectedRouter})</h2>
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
    </div>
  );
}
