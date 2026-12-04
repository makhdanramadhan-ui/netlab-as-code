import { useCallback, useState } from "react";
import { api, formatFriendlyApiError } from "../api/client";
import type { JobAcceptedResponse, JobKind, JobStatus, StateSnapshotEvent } from "../api/types";
import { JobLogPanel } from "../components/JobLogPanel";
import { StatusBadge } from "../components/StatusBadge";
import { useJobStream } from "../hooks/useJobStream";
import { isJobActive } from "../lib/jobLog";

interface ControlPageProps {
  snapshot: StateSnapshotEvent | null;
  onRefresh: () => Promise<void>;
}

export function ControlPage({ snapshot, onRefresh }: ControlPageProps) {
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [activeJobKind, setActiveJobKind] = useState<JobKind | null>(null);
  const [initialStatus, setInitialStatus] = useState<JobStatus>("queued");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFinished = useCallback(() => {
    void onRefresh();
  }, [onRefresh]);

  const { jobState, streamError } = useJobStream(activeJobId, initialStatus, handleFinished);
  const busy = submitting || (jobState ? isJobActive(jobState.status) : false);

  const runAction = async (kind: "lab_up" | "lab_deploy" | "lab_down") => {
    setSubmitting(true);
    setError(null);
    try {
      let accepted: JobAcceptedResponse;
      if (kind === "lab_up") {
        accepted = await api.labUp();
      } else if (kind === "lab_deploy") {
        accepted = await api.labDeploy();
      } else {
        accepted = await api.labDown();
      }
      setActiveJobId(accepted.job_id);
      setActiveJobKind(accepted.kind);
      setInitialStatus(accepted.status);
    } catch (err) {
      setError(formatFriendlyApiError(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div>
      <div className="page-header" style={{ marginBottom: 14 }}>
        <div>
          <h1 className="page-title">Control</h1>
          <p className="page-subtitle">
            Manage containerlab lifecycle and Ansible FRR configuration deployment.
          </p>
        </div>
        <StatusBadge
          label={snapshot?.running ? "Lab running" : "Lab stopped"}
          tone={snapshot?.running ? "success" : "neutral"}
        />
      </div>

      {error || streamError ? (
        <div className="banner banner-error" role="alert" style={{ marginBottom: 14 }}>
          {error ?? streamError}
        </div>
      ) : null}

      <section className="panel" aria-label="Lab lifecycle actions" style={{ marginBottom: 16 }}>
        <div className="panel-header">
          <h2 className="panel-title">Lifecycle Commands</h2>
          {activeJobKind ? (
            <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Last action: {activeJobKind}
            </span>
          ) : null}
        </div>
        <div className="btn-group">
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void runAction("lab_up")}
          >
            Up
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => void runAction("lab_deploy")}
          >
            Deploy
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={busy}
            onClick={() => void runAction("lab_down")}
          >
            Down
          </button>
        </div>
      </section>

      <JobLogPanel
        title="Job Output"
        jobId={activeJobId}
        jobState={jobState}
        emptyMessage="Select Up, Deploy, or Down to stream live command output."
      />
    </div>
  );
}
