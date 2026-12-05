export type JobKind = "lab_up" | "lab_deploy" | "lab_down" | "tests_run" | "lab_import";
export type JobStatus = "queued" | "running" | "succeeded" | "failed";
export type LinkState = "up" | "down" | "unknown";
export type LabSource = "example" | "user" | "imported";
export type ImportKind = "pkt" | "configs";
export type RouterPlatform = "frr" | "routeros";

export interface LabSummary {
  name: string;
  title: string;
  description: string;
  example: boolean;
  source: LabSource;
  nodes: number;
  links: number;
  running: boolean;
  active: boolean;
  has_import_report: boolean;
}

export interface ActiveLabResponse {
  name: string;
  running: boolean;
}

export interface CreateLabResponse {
  name: string;
}

export interface LabReportResponse {
  markdown: string;
}

export interface LabFileInfo {
  path: string;
  purpose: string;
}

export interface ErrorDetail {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface ErrorEnvelope {
  error: ErrorDetail;
}

export interface ApSsid {
  name: string;
  vlan_id: number;
  security: string;
  radios: string[];
  guest_isolation: boolean;
}

export interface ApRadio {
  name: string;
  band: string;
  channel: number;
  htmode: string;
}

export interface ApWirelessResponse {
  ap: string;
  platform: string;
  country: string;
  uplink: string;
  radio_emulation_supported: boolean;
  limitation_note: string;
  radios: ApRadio[];
  ssids: ApSsid[];
}

export interface NodePosition {
  x: number;
  y: number;
}

export interface LabPositionsResponse {
  lab: string;
  positions: Record<string, NodePosition>;
}

export interface NodeStatus {
  name: string;
  kind: string;
  image: string;
  state: string;
  management_ip: string | null;
  platform?: string;
  role?: "router" | "switch" | "ap" | "host";
  port_vlans?: Record<string, string>;
  ssids?: ApSsid[];
  position?: NodePosition | null;
}

export interface SwitchVlan {
  vlan_id: number;
  name: string;
  isolated: boolean;
  bridge: string;
  tagged: string[];
  untagged: string[];
}

export interface SwitchPort {
  name: string;
  mode: string;
  access_vlan: number | null;
  allowed_vlans: number[];
  admin_up: boolean | null;
  oper_up: boolean | null;
}

export interface SwitchVlansResponse {
  switch: string;
  platform: string;
  vlans: SwitchVlan[];
  ports: SwitchPort[];
}

export interface SwitchMacEntry {
  mac_address: string;
  vlan_id: number;
  interface: string;
  dynamic: boolean;
  local: boolean;
}

export interface SwitchMacTableResponse {
  switch: string;
  entries: SwitchMacEntry[];
}

export interface LinkEndpoint {
  node: string;
  interface: string;
}

export interface LinkStatus {
  id: string;
  endpoints: LinkEndpoint[];
  state: LinkState;
}

export interface LabStatusResponse {
  running: boolean;
  nodes: NodeStatus[];
  links: LinkStatus[];
}

export interface OspfNeighbor {
  neighbor_id: string;
  state: string;
  interface: string;
  address: string;
}

export interface RouterNeighborsResponse {
  router: string;
  neighbors: OspfNeighbor[];
}

export interface RouterInterface {
  name: string;
  addresses: string[];
  admin_up: boolean | null;
  oper_up: boolean | null;
  ospf_cost: number | null;
  passive: boolean;
}

export interface RouterInterfacesResponse {
  router: string;
  router_id: string;
  loopback: string;
  interfaces: RouterInterface[];
}

export interface NextHop {
  ip: string | null;
  interface: string;
  active: boolean;
}

export interface RouteEntry {
  prefix: string;
  protocol: string;
  selected: boolean;
  metric: number;
  nexthops: NextHop[];
}

export interface RouterRoutesResponse {
  router: string;
  routes: Record<string, RouteEntry[]>;
}

export interface LinkActionResponse {
  link_id: string;
  node: string;
  interface: string;
  action: "up" | "down";
  state: "up" | "down";
}

export interface JobAcceptedResponse {
  job_id: string;
  kind: JobKind;
  status: JobStatus;
  run_id: string | null;
}

export interface JobDetailResponse {
  id: string;
  kind: JobKind;
  status: JobStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  exit_code: number | null;
  error: string | null;
  output_lines: string[];
}

export interface TestCaseResult {
  nodeid: string;
  name: string;
  classname: string;
  outcome: "passed" | "failed" | "skipped" | "error";
  duration_ms: number;
  message: string | null;
}

export interface TestRunSummary {
  id: string;
  job_id: string;
  status: "running" | "passed" | "failed" | "error";
  started_at: string;
  finished_at: string | null;
  total: number;
  passed: number;
  failed: number;
  skipped: number;
  duration_ms: number | null;
}

export interface TestRunDetail extends TestRunSummary {
  tests: TestCaseResult[];
}

export interface TestRunsListResponse {
  runs: TestRunSummary[];
}

export interface ExpectationCaseSummary {
  kind: string;
  id: string;
  summary: string;
}

export interface ExpectationsListResponse {
  lab: string;
  cases: ExpectationCaseSummary[];
}

export interface ConvergenceRequest {
  link_id: string;
  restore: boolean;
  timeout_seconds: number;
  src_host?: string;
  dst_host?: string;
}

export interface ChaosTargetDefaults {
  hosts: string[];
  default_src: string | null;
  default_dst: string | null;
  default_link_id: string | null;
}

export interface PathSnapshot {
  router: string;
  prefix: string;
  nexthops: string[];
  traceroute_hops: string[];
}

export interface ConvergenceResponse {
  id: string;
  link_id: string;
  status: "succeeded" | "timeout" | "failed";
  convergence_ms: number | null;
  old_path: PathSnapshot;
  new_path: PathSnapshot | null;
  restored: boolean;
  created_at: string;
  finished_at: string;
}

export interface ChaosRunSummary {
  id: string;
  link_id: string;
  status: "succeeded" | "timeout" | "failed";
  convergence_ms: number | null;
  old_path: PathSnapshot;
  new_path: PathSnapshot | null;
  restored: boolean;
  error: string | null;
  created_at: string;
  finished_at: string;
}

export interface ChaosRunsListResponse {
  runs: ChaosRunSummary[];
}

export interface RouterNeighborSummary {
  router: string;
  full_count: number;
  total_count: number;
  neighbors: OspfNeighbor[];
}

export interface StateSnapshotEvent {
  running: boolean;
  nodes: NodeStatus[];
  links: LinkStatus[];
  neighbors: RouterNeighborSummary[];
}

export type JobWsEvent =
  | { type: "line"; line: string }
  | { type: "status"; status: JobStatus; exit_code: number | null; error: string | null };

export interface FirewallDefaultPolicy {
  input: string;
  forward: string;
  established_related: boolean;
}

export interface PolicyRule {
  order: number;
  id: string;
  chain: string;
  src_zone: string;
  dst_zone: string;
  protocol: string;
  port: string | null;
  action: string;
  description: string;
  test_name: string;
  test_outcome: "passed" | "failed" | "skipped" | "error" | "not_run" | "not_covered";
  observed_outcome: string;
}

export interface PolicyResponse {
  default_policy: FirewallDefaultPolicy;
  admin_hosts: string[];
  latest_run_id: string | null;
  latest_run_at: string | null;
  rules: PolicyRule[];
}
