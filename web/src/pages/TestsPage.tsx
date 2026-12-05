import { useCallback, useEffect, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type {
  ExpectationCaseSummary,
  JobStatus,
  TestRunDetail,
  TestRunSummary,
} from "../api/types";
import { JobLogPanel } from "../components/JobLogPanel";
import { StatusBadge } from "../components/StatusBadge";
import type { PageRoute } from "../components/Sidebar";
import { useJobStream } from "../hooks/useJobStream";
import { isJobActive } from "../lib/jobLog";

function runTone(status: string): "success" | "danger" | "warning" | "neutral" {
  if (status === "passed") {
    return "success";
  }
  if (status === "failed" || status === "error") {
    return "danger";
  }
  if (status === "running") {
    return "warning";
  }
  return "neutral";
}

export function TestsPage({ onNavigate }: { onNavigate?: (path: PageRoute) => void }) {
  const [runs, setRuns] = useState<TestRunSummary[]>([]);
  const [expectations, setExpectations] = useState<ExpectationCaseSummary[]>([]);
  const [expectationsLab, setExpectationsLab] = useState<string>("");
  const [selectedRun, setSelectedRun] = useState<TestRunDetail | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [activeJobInitialStatus, setActiveJobInitialStatus] = useState<JobStatus>("queued");
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = useCallback(async (preferRunId?: string | null) => {
    try {
      const listRes = await api.listTestRuns();
      setRuns(listRes.runs);
      const targetId = preferRunId ?? listRes.runs[0]?.id ?? null;
      if (targetId) {
        const detail = await api.getTestRun(targetId);
        setSelectedRun(detail);
      } else {
        setSelectedRun(null);
      }
      setError(null);
    } catch (err) {
      setError(formatFriendlyApiError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRuns();
    void api
      .listExpectations()
      .then((res) => {
        setExpectationsLab(res.lab);
        setExpectations(res.cases);
      })
      .catch(() => {});
  }, [loadRuns]);

  const handleJobFinished = useCallback(() => {
    void loadRuns(activeRunId);
  }, [activeRunId, loadRuns]);

  const { jobState, streamError } = useJobStream(
    activeJobId,
    activeJobInitialStatus,
    handleJobFinished,
  );

  const running = starting || (jobState ? isJobActive(jobState.status) : false);

  const handleRunTests = async () => {
    setStarting(true);
    setError(null);
    try {
      const accepted = await api.runTests();
      setActiveJobId(accepted.job_id);
      setActiveJobInitialStatus(accepted.status);
      setActiveRunId(accepted.run_id);
      await loadRuns(accepted.run_id);
    } catch (err) {
      setError(formatFriendlyApiError(err));
    } finally {
      setStarting(false);
    }
  };

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 14 }}>
        <div>
          <h1 className="page-title">Tests</h1>
          <p className="page-subtitle">
            Execute pytest routing verification with live output and persisted per-test results.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={running}
          onClick={() => void handleRunTests()}
        >
          {running ? "Running tests..." : "Run tests"}
        </button>
      </div>

      {error || streamError ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 14 }}>
          {error ?? streamError}
        </div>
      ) : null}

      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <JobLogPanel
          title="Live Test Output"
          jobId={activeJobId}
          jobState={jobState}
          emptyMessage="Start a test run to stream pytest output."
        />

        <section className="panel" aria-label="Lab expectations">
          <div className="panel-header">
            <h2 className="panel-title">
              Expectation Cases {expectationsLab ? `(${expectationsLab})` : ""}
            </h2>
            <span className="mono" style={{ fontSize: 12 }}>
              {expectations.length} defined
            </span>
          </div>
          {expectations.length === 0 ? (
            <p className="empty-state">No expectations defined for this lab.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Type</th>
                    <th>Test ID</th>
                    <th>Expectation</th>
                  </tr>
                </thead>
                <tbody>
                  {expectations.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <StatusBadge label={item.kind} tone="neutral" />
                      </td>
                      <td className="mono">{item.id}</td>
                      <td className="mono" style={{ fontSize: 12 }}>
                        {item.summary}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <div className="grid-equal">
          <section className="panel" aria-label="Selected test run results">
            <div className="panel-header">
              <h2 className="panel-title">
                Test Cases {selectedRun ? `(${selectedRun.id})` : ""}
              </h2>
              {selectedRun ? (
                <div className="btn-group">
                  <StatusBadge label={selectedRun.status} tone={runTone(selectedRun.status)} />
                  <span className="mono" style={{ fontSize: 12 }}>
                    {selectedRun.passed}/{selectedRun.total} passed
                  </span>
                </div>
              ) : null}
            </div>
            {loading && !selectedRun ? (
              <p className="empty-state">Loading test results...</p>
            ) : !selectedRun ? (
              <div className="empty-state empty-state-inline">
                <span>No test runs recorded yet.</span>
                <button
                  type="button"
                  className="btn"
                  disabled={running}
                  onClick={() => void handleRunTests()}
                >
                  Run tests
                </button>
                <span>
                  or run <span className="mono">make test</span> in a terminal.
                </span>
                {onNavigate ? (
                  <button type="button" className="btn" onClick={() => onNavigate("/control")}>
                    Control
                  </button>
                ) : null}
              </div>
            ) : selectedRun.tests.length === 0 ? (
              <p className="empty-state">
                {selectedRun.status === "running"
                  ? "Test suite is running..."
                  : "No test case details recorded for this run."}
              </p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Test</th>
                      <th>Outcome</th>
                      <th>Duration</th>
                      <th>Message</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedRun.tests.map((test) => (
                      <tr key={test.nodeid}>
                        <td className="mono">{test.name}</td>
                        <td>
                          <StatusBadge label={test.outcome} tone={runTone(test.outcome)} />
                        </td>
                        <td className="mono">{test.duration_ms.toFixed(0)} ms</td>
                        <td className="mono" style={{ fontSize: 12 }}>
                          {test.message ?? "-"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel" aria-label="Test run history">
            <div className="panel-header">
              <h2 className="panel-title">Run History</h2>
              <button type="button" className="btn" onClick={() => void loadRuns(selectedRun?.id)}>
                Refresh
              </button>
            </div>
            {runs.length === 0 ? (
              <p className="empty-state">No historical test runs.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Run ID</th>
                      <th>Status</th>
                      <th>Passed</th>
                      <th>Duration</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((run) => (
                      <tr key={run.id}>
                        <td>
                          <button
                            type="button"
                            className="chip-btn mono"
                            aria-pressed={selectedRun?.id === run.id}
                            onClick={() => void loadRuns(run.id)}
                          >
                            {run.id}
                          </button>
                        </td>
                        <td>
                          <StatusBadge label={run.status} tone={runTone(run.status)} />
                        </td>
                        <td className="mono">
                          {run.passed}/{run.total}
                        </td>
                        <td className="mono">
                          {run.duration_ms !== null ? `${run.duration_ms.toFixed(0)} ms` : "-"}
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
    </div>
  );
}
