import { useEffect, useRef } from "react";
import type { JobLogState } from "../lib/jobLog";
import { StatusBadge } from "./StatusBadge";

interface JobLogPanelProps {
  title: string;
  jobId: string | null;
  jobState: JobLogState | null;
  emptyMessage: string;
}

function statusTone(status: string): "success" | "danger" | "warning" | "neutral" {
  if (status === "succeeded" || status === "passed") {
    return "success";
  }
  if (status === "failed" || status === "error") {
    return "danger";
  }
  if (status === "running" || status === "queued") {
    return "warning";
  }
  return "neutral";
}

export function JobLogPanel({ title, jobId, jobState, emptyMessage }: JobLogPanelProps) {
  const preRef = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    if (preRef.current) {
      preRef.current.scrollTop = preRef.current.scrollHeight;
    }
  }, [jobState?.lines.length]);

  return (
    <section className="panel" aria-label={title}>
      <div className="panel-header">
        <h2 className="panel-title">{title}</h2>
        <div className="btn-group">
          {jobId ? <span className="mono">{jobId}</span> : null}
          {jobState ? <StatusBadge label={jobState.status} tone={statusTone(jobState.status)} /> : null}
        </div>
      </div>
      {!jobState ? (
        <p className="empty-state">{emptyMessage}</p>
      ) : (
        <>
          {jobState.error ? (
            <div className="banner banner-error" role="alert" style={{ marginBottom: 10 }}>
              {jobState.error}
            </div>
          ) : null}
          <pre ref={preRef} className="terminal-log" aria-live="polite">
            {jobState.lines.length > 0 ? jobState.lines.join("\n") : "Waiting for output..."}
          </pre>
        </>
      )}
    </section>
  );
}
