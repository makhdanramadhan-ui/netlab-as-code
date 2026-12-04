import { useCallback, useEffect, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type { PolicyResponse } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import type { PageRoute } from "../components/Sidebar";

function outcomeTone(outcome: string): "success" | "danger" | "warning" | "neutral" {
  if (outcome === "passed") {
    return "success";
  }
  if (outcome === "failed" || outcome === "error") {
    return "danger";
  }
  if (outcome === "skipped") {
    return "warning";
  }
  return "neutral";
}

function actionTone(action: string): "success" | "danger" {
  return action === "accept" ? "success" : "danger";
}

export function PolicyPage({ onNavigate }: { onNavigate?: (path: PageRoute) => void }) {
  const [policy, setPolicy] = useState<PolicyResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getPolicy();
      setPolicy(data);
      setError(null);
    } catch (err) {
      setError(formatFriendlyApiError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 14 }}>
        <div>
          <h1 className="page-title">Policy</h1>
          <p className="page-subtitle">
            Ordered firewall intent rules, default policy, and latest per-rule verification.
          </p>
        </div>
        <button type="button" className="btn" onClick={() => void load()} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 14 }}>
          {error}
        </div>
      ) : null}

      {policy ? (
        <>
          <div className="kv-grid" style={{ marginBottom: 16 }}>
            <div className="kv-card">
              <div className="kv-label">Default Input</div>
              <div className="kv-value">
                <StatusBadge label={policy.default_policy.input} tone="danger" />
              </div>
            </div>
            <div className="kv-card">
              <div className="kv-label">Default Forward</div>
              <div className="kv-value">
                <StatusBadge label={policy.default_policy.forward} tone="danger" />
              </div>
            </div>
            <div className="kv-card">
              <div className="kv-label">Stateful Return</div>
              <div className="kv-value">
                <StatusBadge
                  label={
                    policy.default_policy.established_related
                      ? "established,related accept"
                      : "disabled"
                  }
                  tone={policy.default_policy.established_related ? "success" : "neutral"}
                />
              </div>
            </div>
            <div className="kv-card">
              <div className="kv-label">Admin Hosts</div>
              <div className="kv-value mono" style={{ fontSize: 13 }}>
                {policy.admin_hosts.join(", ") || "-"}
              </div>
            </div>
          </div>

          <section className="panel" aria-label="Firewall rules">
            <div className="panel-header">
              <h2 className="panel-title">Firewall Rules</h2>
              <div className="btn-group">
                <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  {policy.latest_run_id
                    ? `Run ${policy.latest_run_id}`
                    : "No test run recorded"}
                </span>
                {!policy.latest_run_id && onNavigate ? (
                  <button type="button" className="btn" onClick={() => onNavigate("/tests")}>
                    Run tests
                  </button>
                ) : null}
              </div>
            </div>
            <div className="panel-body">
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Rule</th>
                      <th>Chain</th>
                      <th>Source</th>
                      <th>Destination</th>
                      <th>Proto / Port</th>
                      <th>Action</th>
                      <th>Test Result</th>
                      <th>Observed Outcome</th>
                    </tr>
                  </thead>
                  <tbody>
                    {policy.rules.map((rule) => (
                      <tr key={rule.id}>
                        <td className="mono">{rule.order}</td>
                        <td className="mono">{rule.id}</td>
                        <td className="mono">{rule.chain}</td>
                        <td className="mono">{rule.src_zone}</td>
                        <td className="mono">{rule.dst_zone}</td>
                        <td className="mono">
                          {rule.port ? `${rule.protocol}/${rule.port}` : rule.protocol}
                        </td>
                        <td>
                          <StatusBadge label={rule.action} tone={actionTone(rule.action)} />
                        </td>
                        <td>
                          <StatusBadge
                            label={rule.test_outcome}
                            tone={outcomeTone(rule.test_outcome)}
                          />
                        </td>
                        <td className="mono" style={{ fontSize: 12 }}>
                          {rule.observed_outcome}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
