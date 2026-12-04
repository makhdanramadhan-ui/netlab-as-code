import type { JobStatus, JobWsEvent } from "../api/types";

export interface JobLogState {
  lines: string[];
  status: JobStatus;
  exitCode: number | null;
  error: string | null;
}

export function createInitialJobLogState(initialStatus: JobStatus = "queued"): JobLogState {
  return {
    lines: [],
    status: initialStatus,
    exitCode: null,
    error: null,
  };
}

export function applyJobWsEvent(state: JobLogState, event: JobWsEvent): JobLogState {
  if (event.type === "line") {
    return {
      ...state,
      status: state.status === "queued" ? "running" : state.status,
      lines: [...state.lines, event.line],
    };
  }
  return {
    ...state,
    status: event.status,
    exitCode: event.exit_code,
    error: event.error,
  };
}

export function isJobActive(status: JobStatus | null): boolean {
  return status === "queued" || status === "running";
}
