import { useEffect, useState } from "react";
import { api, buildWsUrl, formatFriendlyApiError } from "../api/client";
import type { JobStatus, JobWsEvent } from "../api/types";
import { applyJobWsEvent, createInitialJobLogState, type JobLogState } from "../lib/jobLog";

export interface UseJobStreamResult {
  jobState: JobLogState | null;
  streamError: string | null;
}

export function useJobStream(
  jobId: string | null,
  initialStatus: JobStatus = "queued",
  onFinished?: (finalState: JobLogState) => void,
): UseJobStreamResult {
  const [jobState, setJobState] = useState<JobLogState | null>(null);
  const [streamError, setStreamError] = useState<string | null>(null);

  useEffect(() => {
    if (!jobId) {
      setJobState(null);
      setStreamError(null);
      return;
    }

    let disposed = false;
    let latestState = createInitialJobLogState(initialStatus);
    let finishedNotified = false;
    setJobState(latestState);
    setStreamError(null);

    const notifyFinished = (state: JobLogState) => {
      if (!finishedNotified && (state.status === "succeeded" || state.status === "failed")) {
        finishedNotified = true;
        onFinished?.(state);
      }
    };

    const socket = new WebSocket(buildWsUrl(`/ws/jobs/${encodeURIComponent(jobId)}`));

    socket.onmessage = (event: MessageEvent<string>) => {
      if (disposed) {
        return;
      }
      try {
        const parsed = JSON.parse(event.data) as JobWsEvent;
        latestState = applyJobWsEvent(latestState, parsed);
        setJobState(latestState);
        notifyFinished(latestState);
      } catch {
        setStreamError("Received malformed job event.");
      }
    };

    socket.onerror = async () => {
      if (disposed) {
        return;
      }
      try {
        const detail = await api.getJob(jobId);
        if (disposed) {
          return;
        }
        latestState = {
          lines: detail.output_lines,
          status: detail.status,
          exitCode: detail.exit_code,
          error: detail.error,
        };
        setJobState(latestState);
        notifyFinished(latestState);
      } catch (err) {
        if (!disposed) {
          setStreamError(formatFriendlyApiError(err));
        }
      }
    };

    return () => {
      disposed = true;
      if (socket.readyState <= WebSocket.OPEN) {
        socket.close();
      }
    };
  }, [jobId, initialStatus, onFinished]);

  return { jobState, streamError };
}
