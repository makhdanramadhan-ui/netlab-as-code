import { useCallback, useEffect, useMemo, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type {
  ChaosRunSummary,
  ConvergenceResponse,
  NodeStatus,
  PathSnapshot,
  StateSnapshotEvent,
} from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import type { PageRoute } from "../components/Sidebar";
import { TopologyGraph } from "../components/TopologyGraph";
import { isRouterToRouterLink } from "../lib/topologyGraph";

interface ChaosPageProps {
  snapshot: StateSnapshotEvent | null;
  theme: "dark" | "light";
  onRefresh: () => Promise<void>;
  onNavigate?: (path: PageRoute) => void;
}

function chaosTone(status: string): "success" | "danger" | "warning" {
  if (status === "succeeded") {
    return "success";
  }
  if (status === "timeout") {
    return "warning";
  }
  return "danger";
}

function PathBox({ title, path }: { title: string; path: PathSnapshot | null }) {
  return (
    <div className="kv-card">
      <div className="kv-label">{title}</div>
      {!path ? (
        <div className="empty-state" style={{ padding: "6px 0 0" }}>
          Not captured
        </div>
      ) : (
        <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 4 }}>
          <div className="mono" style={{ fontSize: 12 }}>
            {path.router} -&gt; {path.prefix} via {path.nexthops.join(", ") || "-"}
          </div>
          <div className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
            Hops: {path.traceroute_hops.join(" -> ") || "-"}
          </div>
        </div>
      )}
    </div>
  );
}

export function ChaosPage({ snapshot, theme, onRefresh, onNavigate }: ChaosPageProps) {
  const nodeMap = useMemo(() => {
    const map = new Map<string, NodeStatus>();
    for (const node of snapshot?.nodes ?? []) {
      map.set(node.name, node);
    }
    return map;
  }, [snapshot?.nodes]);

  const routerLinks = useMemo(() => {
    return (
      snapshot?.links
        .filter((link) => isRouterToRouterLink(link, nodeMap))
        .map((link) => link.id) ?? []
    );
  }, [snapshot?.links, nodeMap]);

  const hostNames = useMemo(() => {
    return (
      snapshot?.nodes
        .filter((node) => node.role === "host")
        .map((node) => node.name) ?? []
    );
  }, [snapshot?.nodes]);

  const [selectedLinkId, setSelectedLinkId] = useState("");
  const [srcHost, setSrcHost] = useState("");
  const [dstHost, setDstHost] = useState("");
  const [restore, setRestore] = useState(true);
  const [timeoutSeconds, setTimeoutSeconds] = useState(45);
  const [running, setRunning] = useState(false);
  const [latestResult, setLatestResult] = useState<ConvergenceResponse | null>(null);
  const [history, setHistory] = useState<ChaosRunSummary[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    try {
      const res = await api.listChaosRuns();
      setHistory(res.runs);
    } catch (err) {
      setError(formatFriendlyApiError(err));
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  useEffect(() => {
    void loadHistory();
    void api
      .getChaosTargets()
      .then((targets) => {
        if (targets.default_src) {
          setSrcHost((prev) => prev || targets.default_src || "");
        }
        if (targets.default_dst) {
          setDstHost((prev) => prev || targets.default_dst || "");
        }
        if (targets.default_link_id) {
          setSelectedLinkId((prev) => prev || targets.default_link_id || "");
        }
      })
      .catch(() => {});
  }, [loadHistory]);

  useEffect(() => {
    if (!selectedLinkId && routerLinks.length > 0) {
      setSelectedLinkId(routerLinks[0] ?? "");
    }
  }, [routerLinks, selectedLinkId]);

  useEffect(() => {
    if (!srcHost && hostNames.length > 0) {
      setSrcHost(hostNames[0] ?? "");
    }
    if (!dstHost && hostNames.length > 1) {
      setDstHost(hostNames[1] ?? "");
    }
  }, [hostNames, srcHost, dstHost]);

  const handleRunChaos = async () => {
    if (!selectedLinkId) {
      return;
    }
    setRunning(true);
    setError(null);
    try {
      const res = await api.runConvergence({
        link_id: selectedLinkId,
        restore,
        timeout_seconds: timeoutSeconds,
        src_host: srcHost || undefined,
        dst_host: dstHost || undefined,
      });
      setLatestResult(res);
      await Promise.all([loadHistory(), onRefresh()]);
    } catch (err) {
      setError(formatFriendlyApiError(err));
      await loadHistory();
    } finally {
      setRunning(false);
    }
  };

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 14 }}>
        <div>
          <h1 className="page-title">Chaos</h1>
          <p className="page-subtitle">
            Measure OSPF failover convergence time by taking down an active path link.
          </p>
        </div>
      </div>

      {snapshot && !snapshot.running ? (
        <div className="banner banner-warning" role="status" style={{ marginBottom: 14 }}>
          <div className="page-header">
            <span>Lab is stopped. Start and deploy the lab before running failover chaos tests.</span>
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

      <div className="grid-two" style={{ marginBottom: 16 }}>
        <section className="panel" aria-label="Live topology during chaos test">
          <div className="panel-header">
            <h2 className="panel-title">Live Link State</h2>
            <StatusBadge
              label={running ? "Measuring convergence" : "Ready"}
              tone={running ? "warning" : "neutral"}
            />
          </div>
          {snapshot ? (
            <TopologyGraph
              nodes={snapshot.nodes}
              links={snapshot.links}
              neighbors={snapshot.neighbors}
              selection={{ kind: "link", id: selectedLinkId }}
              onSelect={(next) => {
                if (next?.kind === "link" && routerLinks.includes(next.id)) {
                  setSelectedLinkId(next.id);
                }
              }}
              theme={theme}
              height={340}
              dimmed={!snapshot.running}
            />
          ) : (
            <p className="empty-state">Waiting for topology state...</p>
          )}
        </section>

        <section className="panel" aria-label="Convergence test controls">
          <div className="panel-header">
            <h2 className="panel-title">Convergence Measurement</h2>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="field-row">
              <label className="field-label">
                Source Host
                <select
                  aria-label="Source Host"
                  value={srcHost}
                  disabled={running || hostNames.length === 0}
                  onChange={(event) => setSrcHost(event.target.value)}
                >
                  {hostNames.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>

              <label className="field-label">
                Destination Host
                <select
                  aria-label="Destination Host"
                  value={dstHost}
                  disabled={running || hostNames.length === 0}
                  onChange={(event) => setDstHost(event.target.value)}
                >
                  {hostNames.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <label className="field-label">
              Target Link
              <select
                aria-label="Target Link"
                value={selectedLinkId}
                disabled={running || routerLinks.length === 0}
                onChange={(event) => setSelectedLinkId(event.target.value)}
              >
                {routerLinks.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </select>
            </label>

            <div className="field-row">
              <label className="field-label">
                Timeout (seconds)
                <input
                  type="number"
                  min={1}
                  max={120}
                  step={1}
                  value={timeoutSeconds}
                  disabled={running}
                  onChange={(event) => setTimeoutSeconds(Number(event.target.value) || 45)}
                />
              </label>

              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 8,
                  marginTop: 16,
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={restore}
                  disabled={running}
                  onChange={(event) => setRestore(event.target.checked)}
                />
                Restore link after measurement
              </label>
            </div>

            <div>
              <button
                type="button"
                className="btn btn-primary"
                disabled={running || !snapshot?.running || !selectedLinkId}
                onClick={() => void handleRunChaos()}
              >
                {running ? "Running convergence test..." : "Run convergence test"}
              </button>
            </div>

            {latestResult ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div className="kv-grid">
                  <div className="kv-card">
                    <div className="kv-label">Status</div>
                    <div className="kv-value">
                      <StatusBadge
                        label={latestResult.status}
                        tone={chaosTone(latestResult.status)}
                      />
                    </div>
                  </div>
                  <div className="kv-card">
                    <div className="kv-label">Convergence Time</div>
                    <div className="kv-value mono" data-testid="chaos-convergence-ms">
                      {latestResult.convergence_ms !== null
                        ? `${latestResult.convergence_ms.toFixed(2)} ms`
                        : "-"}
                    </div>
                  </div>
                </div>
                <PathBox title="Old Path" path={latestResult.old_path} />
                <PathBox title="New Path" path={latestResult.new_path} />
              </div>
            ) : null}
          </div>
        </section>
      </div>

      <section className="panel" aria-label="Chaos run history">
        <div className="panel-header">
          <h2 className="panel-title">Chaos History</h2>
          <button type="button" className="btn" onClick={() => void loadHistory()}>
            Refresh
          </button>
        </div>
        {loadingHistory ? (
          <p className="empty-state">Loading chaos runs...</p>
        ) : history.length === 0 ? (
          <p className="empty-state">No chaos runs recorded yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Link</th>
                  <th>Status</th>
                  <th>Convergence</th>
                  <th>Old Next Hop</th>
                  <th>New Next Hop</th>
                  <th>Restored</th>
                </tr>
              </thead>
              <tbody>
                {history.map((run) => (
                  <tr key={run.id}>
                    <td className="mono">{run.id}</td>
                    <td className="mono">{run.link_id}</td>
                    <td>
                      <StatusBadge label={run.status} tone={chaosTone(run.status)} />
                    </td>
                    <td className="mono">
                      {run.convergence_ms !== null ? `${run.convergence_ms.toFixed(2)} ms` : "-"}
                    </td>
                    <td className="mono">{run.old_path.nexthops.join(", ") || "-"}</td>
                    <td className="mono">{run.new_path?.nexthops.join(", ") || "-"}</td>
                    <td>{run.restored ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
