import type {
  ActiveLabResponse,
  ApWirelessResponse,
  ChaosRunsListResponse,
  ChaosTargetDefaults,
  ConvergenceRequest,
  ConvergenceResponse,
  CreateLabResponse,
  ErrorEnvelope,
  ExpectationsListResponse,
  ImportKind,
  JobAcceptedResponse,
  JobDetailResponse,
  LabFileInfo,
  LabPositionsResponse,
  LabReportResponse,
  LabStatusResponse,
  LabSummary,
  LinkActionResponse,
  NodePosition,
  PolicyResponse,
  RouterInterfacesResponse,
  RouterNeighborsResponse,
  RouterPlatform,
  RouterRoutesResponse,
  SwitchMacTableResponse,
  SwitchVlansResponse,
  TestRunDetail,
  TestRunsListResponse,
} from "./types";

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: isFormData
        ? init?.headers
        : {
            "Content-Type": "application/json",
            ...(init?.headers ?? {}),
          },
    });
  } catch (err) {
    const reason = err instanceof Error ? err.message : "Network error";
    throw new ApiClientError(0, "api_unreachable", `Dashboard API unreachable: ${reason}`);
  }

  if (!response.ok) {
    let parsed: ErrorEnvelope | null = null;
    try {
      parsed = (await response.json()) as ErrorEnvelope;
    } catch {
      parsed = null;
    }
    if (parsed?.error) {
      throw new ApiClientError(
        response.status,
        parsed.error.code,
        parsed.error.message,
        parsed.error.details ?? {},
      );
    }
    throw new ApiClientError(
      response.status,
      "http_error",
      `Request failed with status ${response.status}`,
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function buildWsUrl(path: string): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}${path}`;
}

export function formatFriendlyApiError(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.code === "job_conflict" || err.status === 409) {
      return "Another lab operation is running. Wait for it to finish before starting a new action.";
    }
    if (err.code === "link_not_on_path") {
      return err.message;
    }
    if (err.code === "api_unreachable" || err.status === 0) {
      return "Dashboard API is unreachable. Check that the backend server is running on 127.0.0.1:8080.";
    }
    if (err.code === "router_unreachable") {
      return "Router is unreachable. Start and deploy the lab first.";
    }
    return err.message;
  }
  return err instanceof Error ? err.message : "Unexpected error";
}

export const api = {
  listLabs: () => requestJson<LabSummary[]>("/api/labs"),
  getActiveLab: () => requestJson<ActiveLabResponse>("/api/labs/active"),
  setActiveLab: (name: string) =>
    requestJson<ActiveLabResponse>("/api/labs/active", {
      method: "PUT",
      body: JSON.stringify({ name }),
    }),
  createLab: (name: string) =>
    requestJson<CreateLabResponse>("/api/labs", {
      method: "POST",
      body: JSON.stringify({ name, template: "minimal" }),
    }),
  importLab: (params: {
    name: string;
    kind: ImportKind;
    routerPlatform: RouterPlatform;
    files: File[];
  }) => {
    const formData = new FormData();
    formData.append("name", params.name);
    formData.append("kind", params.kind);
    formData.append("router_platform", params.routerPlatform);
    for (const file of params.files) {
      formData.append("files[]", file);
    }
    return requestJson<JobAcceptedResponse>("/api/labs/import", {
      method: "POST",
      body: formData,
    });
  },
  getLabReport: (name: string) =>
    requestJson<LabReportResponse>(`/api/labs/${encodeURIComponent(name)}/report`),
  getLabFiles: (name: string) =>
    requestJson<LabFileInfo[]>(`/api/labs/${encodeURIComponent(name)}/files`),
  updateLabPositions: (name: string, positions: Record<string, NodePosition>) =>
    requestJson<LabPositionsResponse>(`/api/labs/${encodeURIComponent(name)}/positions`, {
      method: "PUT",
      body: JSON.stringify({ positions }),
    }),
  deleteLabPositions: (name: string) =>
    requestJson<void>(`/api/labs/${encodeURIComponent(name)}/positions`, {
      method: "DELETE",
    }),
  deleteLab: (name: string) =>
    requestJson<void>(`/api/labs/${encodeURIComponent(name)}`, { method: "DELETE" }),
  getLab: () => requestJson<LabStatusResponse>("/api/lab"),
  labUp: () => requestJson<JobAcceptedResponse>("/api/lab/up", { method: "POST" }),
  labDeploy: () => requestJson<JobAcceptedResponse>("/api/lab/deploy", { method: "POST" }),
  labDown: () => requestJson<JobAcceptedResponse>("/api/lab/down", { method: "POST" }),
  getRouterNeighbors: (name: string) =>
    requestJson<RouterNeighborsResponse>(`/api/routers/${encodeURIComponent(name)}/ospf-neighbors`),
  getRouterInterfaces: (name: string) =>
    requestJson<RouterInterfacesResponse>(`/api/routers/${encodeURIComponent(name)}/interfaces`),
  getRouterRoutes: (name: string) =>
    requestJson<RouterRoutesResponse>(`/api/routers/${encodeURIComponent(name)}/routes`),
  getSwitchVlans: (name: string) =>
    requestJson<SwitchVlansResponse>(`/api/switches/${encodeURIComponent(name)}/vlans`),
  getSwitchMacTable: (name: string) =>
    requestJson<SwitchMacTableResponse>(`/api/switches/${encodeURIComponent(name)}/mac-table`),
  getApWireless: (name: string) =>
    requestJson<ApWirelessResponse>(`/api/aps/${encodeURIComponent(name)}/wireless`),
  setLinkDown: (linkId: string) =>
    requestJson<LinkActionResponse>(`/api/links/${encodeURIComponent(linkId)}/down`, {
      method: "POST",
    }),
  setLinkUp: (linkId: string) =>
    requestJson<LinkActionResponse>(`/api/links/${encodeURIComponent(linkId)}/up`, {
      method: "POST",
    }),
  runTests: () => requestJson<JobAcceptedResponse>("/api/tests/run", { method: "POST" }),
  listTestRuns: () => requestJson<TestRunsListResponse>("/api/tests/runs"),
  listExpectations: () => requestJson<ExpectationsListResponse>("/api/tests/expectations"),
  getTestRun: (runId: string) =>
    requestJson<TestRunDetail>(`/api/tests/runs/${encodeURIComponent(runId)}`),
  getChaosTargets: () => requestJson<ChaosTargetDefaults>("/api/chaos/targets"),
  getPolicy: () => requestJson<PolicyResponse>("/api/policy"),
  getJob: (jobId: string) =>
    requestJson<JobDetailResponse>(`/api/jobs/${encodeURIComponent(jobId)}`),
  runConvergence: (body: ConvergenceRequest) =>
    requestJson<ConvergenceResponse>("/api/chaos/convergence", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listChaosRuns: () => requestJson<ChaosRunsListResponse>("/api/chaos/runs"),
};
