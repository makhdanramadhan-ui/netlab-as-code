import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { LabSummary, PolicyResponse, StateSnapshotEvent, TestRunSummary } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import type { PageRoute } from "../components/Sidebar";
import { formatLabSourceLabel } from "../lib/labs";

interface OverviewPageProps {
  activeLabName: string;
  activeLabMeta: LabSummary | null;
  snapshot: StateSnapshotEvent | null;
  onNavigate: (path: PageRoute) => void;
}

export function OverviewPage({
  activeLabName,
  activeLabMeta,
  snapshot,
  onNavigate,
}: OverviewPageProps) {
  const [latestRun, setLatestRun] = useState<TestRunSummary | null>(null);
  const [policy, setPolicy] = useState<PolicyResponse | null>(null);

  useEffect(() => {
    let cancelled = false;
    void api
      .listTestRuns()
      .then((res) => {
        if (!cancelled) {
          setLatestRun(res.runs[0] ?? null);
        }
      })
      .catch(() => {
        if (!cancelled) setLatestRun(null);
      });
    void api
      .getPolicy()
      .then((res) => {
        if (!cancelled) {
          setPolicy(res);
        }
      })
      .catch(() => {
        if (!cancelled) setPolicy(null);
      });
    return () => {
      cancelled = true;
    };
  }, [activeLabName]);

  const running = snapshot?.running ?? activeLabMeta?.running ?? false;
  const nodeCount = snapshot?.nodes.length ?? activeLabMeta?.nodes ?? 0;
  const linkCount = snapshot?.links.length ?? activeLabMeta?.links ?? 0;
  const totalFull = (snapshot?.neighbors ?? []).reduce((acc, n) => acc + n.full_count, 0);
  const totalNeighbors = (snapshot?.neighbors ?? []).reduce((acc, n) => acc + n.total_count, 0);

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 16 }}>
        <div>
          <div className="btn-group" style={{ marginBottom: 4 }}>
            <h1 className="page-title">{activeLabMeta?.title || activeLabName}</h1>
            {activeLabMeta ? (
              <StatusBadge
                label={formatLabSourceLabel(activeLabMeta)}
                tone={activeLabMeta.example ? "neutral" : "warning"}
              />
            ) : null}
          </div>
          <p className="page-subtitle">
            {activeLabMeta?.description ||
              `Active lab workspace (${activeLabName}).`}
          </p>
        </div>
        <div className="btn-group">
          <StatusBadge
            label={running ? "Lab: running" : "Lab: stopped"}
            tone={running ? "success" : "neutral"}
          />
          <button
            type="button"
            className="btn"
            onClick={() => onNavigate("/labs")}
          >
            Switch lab
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigate(running ? "/topology" : "/control")}
          >
            {running ? "Open topology" : "Start lab"}
          </button>
        </div>
      </div>

      {!running ? (
        <div className="banner banner-warning" style={{ marginBottom: 16 }}>
          <div className="page-header">
            <span>
              Lab <span className="mono">{activeLabName}</span> is currently stopped. Start it on
              Control or from the Labs manager to inspect live routing and run verification tests.
            </span>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onNavigate("/control")}
            >
              Go to Control
            </button>
          </div>
        </div>
      ) : null}

      <div className="kv-grid" style={{ marginBottom: 16 }}>
        <div className="kv-card">
          <div className="kv-label">Nodes</div>
          <div className="kv-value mono">{nodeCount}</div>
        </div>
        <div className="kv-card">
          <div className="kv-label">Links</div>
          <div className="kv-value mono">{linkCount}</div>
        </div>
        <div className="kv-card">
          <div className="kv-label">OSPF Adjacencies</div>
          <div className="kv-value mono">
            {running && totalNeighbors > 0 ? `${totalFull}/${totalNeighbors} Full` : "-"}
          </div>
        </div>
        <div className="kv-card">
          <div className="kv-label">Latest Test Run</div>
          <div className="kv-value">
            {latestRun ? (
              <StatusBadge
                label={`${latestRun.passed}/${latestRun.total} ${latestRun.status}`}
                tone={
                  latestRun.status === "passed"
                    ? "success"
                    : latestRun.status === "running"
                      ? "warning"
                      : "danger"
                }
              />
            ) : (
              <span className="mono" style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Not run
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="grid-equal">
        <section className="panel" aria-label="Quick navigation">
          <div className="panel-header">
            <h2 className="panel-title">Inspect &amp; Verify</h2>
          </div>
          <div className="btn-group">
            <button type="button" className="btn" onClick={() => onNavigate("/topology")}>
              Topology graph
            </button>
            <button type="button" className="btn" onClick={() => onNavigate("/routing")}>
              OSPF &amp; VLAN tables
            </button>
            <button type="button" className="btn" onClick={() => onNavigate("/policy")}>
              Firewall policy ({policy?.rules.length ?? 0} rules)
            </button>
            <button type="button" className="btn" onClick={() => onNavigate("/tests")}>
              Run pytest suite
            </button>
            <button type="button" className="btn" onClick={() => onNavigate("/chaos")}>
              Chaos failover
            </button>
          </div>
        </section>

        <section className="panel" aria-label="Environment requirements">
          <div className="panel-header">
            <h2 className="panel-title">Host Requirements</h2>
          </div>
          <p className="page-subtitle" style={{ margin: 0 }}>
            Linux or WSL2 with Docker and containerlab; KVM enabled for MikroTik RouterOS CHR nodes.
          </p>
        </section>
      </div>
    </div>
  );
}
