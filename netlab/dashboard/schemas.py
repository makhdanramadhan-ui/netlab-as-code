from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

JobKind = Literal["lab_up", "lab_deploy", "lab_down", "tests_run", "lab_import"]
JobStatus = Literal["queued", "running", "succeeded", "failed"]


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ApSsidOut(BaseModel):
    name: str
    vlan_id: int
    security: str
    radios: list[str] = Field(default_factory=list)
    guest_isolation: bool = False


class ApRadioOut(BaseModel):
    name: str
    band: str
    channel: int
    htmode: str


class ApWirelessResponse(BaseModel):
    ap: str
    platform: str
    country: str
    uplink: str
    radio_emulation_supported: bool = False
    limitation_note: str
    radios: list[ApRadioOut]
    ssids: list[ApSsidOut]


class NodePositionOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float


class NodeStatus(BaseModel):
    name: str
    kind: str
    image: str
    state: str
    management_ip: str | None = None
    platform: str = "host"
    role: Literal["router", "switch", "ap", "host"] = "host"
    port_vlans: dict[str, str] = Field(default_factory=dict)
    ssids: list[ApSsidOut] = Field(default_factory=list)
    position: NodePositionOut | None = None


class SwitchVlanOut(BaseModel):
    vlan_id: int
    name: str = ""
    isolated: bool = False
    bridge: str = "bridge0"
    tagged: list[str] = Field(default_factory=list)
    untagged: list[str] = Field(default_factory=list)


class SwitchPortOut(BaseModel):
    name: str
    mode: str
    access_vlan: int | None = None
    allowed_vlans: list[int] = Field(default_factory=list)
    admin_up: bool | None = None
    oper_up: bool | None = None


class SwitchVlansResponse(BaseModel):
    switch: str
    platform: str
    vlans: list[SwitchVlanOut]
    ports: list[SwitchPortOut]


class SwitchMacOut(BaseModel):
    mac_address: str
    vlan_id: int
    interface: str
    dynamic: bool
    local: bool


class SwitchMacTableResponse(BaseModel):
    switch: str
    entries: list[SwitchMacOut]


class LinkEndpoint(BaseModel):
    node: str
    interface: str


class LinkStatus(BaseModel):
    id: str
    endpoints: list[LinkEndpoint]
    state: Literal["up", "down", "unknown"]


class LabStatusResponse(BaseModel):
    running: bool
    nodes: list[NodeStatus]
    links: list[LinkStatus]


class OspfNeighborOut(BaseModel):
    neighbor_id: str
    state: str
    interface: str
    address: str


class RouterNeighborsResponse(BaseModel):
    router: str
    neighbors: list[OspfNeighborOut]


class RouterInterfaceOut(BaseModel):
    name: str
    addresses: list[str]
    admin_up: bool | None = None
    oper_up: bool | None = None
    ospf_cost: int | None = None
    passive: bool = False


class RouterInterfacesResponse(BaseModel):
    router: str
    router_id: str
    loopback: str
    interfaces: list[RouterInterfaceOut]


class NextHopOut(BaseModel):
    ip: str | None = None
    interface: str
    active: bool


class RouteEntryOut(BaseModel):
    prefix: str
    protocol: str
    selected: bool
    metric: int
    nexthops: list[NextHopOut]


class RouterRoutesResponse(BaseModel):
    router: str
    routes: dict[str, list[RouteEntryOut]]


class LinkActionResponse(BaseModel):
    link_id: str
    node: str
    interface: str
    action: Literal["up", "down"]
    state: Literal["up", "down"]


class JobAcceptedResponse(BaseModel):
    job_id: str
    kind: JobKind
    status: JobStatus
    run_id: str | None = None


class JobDetailResponse(BaseModel):
    id: str
    kind: JobKind
    status: JobStatus
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    error: str | None = None
    output_lines: list[str] = Field(default_factory=list)
    result: dict[str, Any] | None = None


class TestCaseResult(BaseModel):
    nodeid: str
    name: str
    classname: str
    outcome: Literal["passed", "failed", "skipped", "error"]
    duration_ms: float
    message: str | None = None


class TestRunSummary(BaseModel):
    id: str
    job_id: str
    status: Literal["running", "passed", "failed", "error"]
    started_at: str
    finished_at: str | None = None
    total: int
    passed: int
    failed: int
    skipped: int
    duration_ms: float | None = None


class TestRunDetail(TestRunSummary):
    tests: list[TestCaseResult]


class TestRunsListResponse(BaseModel):
    runs: list[TestRunSummary]


class ExpectationCaseSummary(BaseModel):
    kind: str
    id: str
    summary: str


class ExpectationsListResponse(BaseModel):
    lab: str
    cases: list[ExpectationCaseSummary]


class ConvergenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_id: str
    restore: bool = True
    timeout_seconds: float = Field(default=45.0, ge=1.0, le=120.0)
    src_host: str | None = None
    dst_host: str | None = None


class ChaosTargetDefaults(BaseModel):
    hosts: list[str]
    default_src: str | None = None
    default_dst: str | None = None
    default_link_id: str | None = None


class PathSnapshot(BaseModel):
    router: str
    prefix: str
    nexthops: list[str]
    traceroute_hops: list[str]


class ConvergenceResponse(BaseModel):
    id: str
    link_id: str
    status: Literal["succeeded", "timeout", "failed"]
    convergence_ms: float | None = None
    old_path: PathSnapshot
    new_path: PathSnapshot | None = None
    restored: bool
    created_at: str
    finished_at: str


class ChaosRunSummary(BaseModel):
    id: str
    link_id: str
    status: Literal["succeeded", "timeout", "failed"]
    convergence_ms: float | None = None
    old_path: PathSnapshot
    new_path: PathSnapshot | None = None
    restored: bool
    error: str | None = None
    created_at: str
    finished_at: str


class ChaosRunsListResponse(BaseModel):
    runs: list[ChaosRunSummary]


class RouterNeighborSummary(BaseModel):
    router: str
    full_count: int
    total_count: int
    neighbors: list[OspfNeighborOut]


class StateSnapshotEvent(BaseModel):
    running: bool
    nodes: list[NodeStatus]
    links: list[LinkStatus]
    neighbors: list[RouterNeighborSummary]


class FirewallDefaultPolicyOut(BaseModel):
    input: str
    forward: str
    established_related: bool


class PolicyRuleOut(BaseModel):
    order: int
    id: str
    chain: str
    src_zone: str
    dst_zone: str
    protocol: str
    port: str | None = None
    action: str
    description: str = ""
    test_name: str
    test_outcome: Literal["passed", "failed", "skipped", "error", "not_run", "not_covered"]
    observed_outcome: str


class PolicyResponse(BaseModel):
    default_policy: FirewallDefaultPolicyOut
    admin_hosts: list[str]
    latest_run_id: str | None = None
    latest_run_at: str | None = None
    rules: list[PolicyRuleOut]


class LabSummaryOut(BaseModel):
    name: str
    title: str
    description: str
    example: bool
    source: Literal["example", "user", "imported"]
    nodes: int
    links: int
    running: bool
    active: bool
    has_import_report: bool


class ActiveLabResponse(BaseModel):
    name: str
    running: bool


class SwitchActiveLabRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str


class CreateLabRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    template: Literal["minimal"] = "minimal"


class CreateLabResponse(BaseModel):
    name: str


class LabReportResponse(BaseModel):
    markdown: str


class LabFileOut(BaseModel):
    path: str
    purpose: str


class LabPositionsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    positions: dict[str, NodePositionOut]


class LabPositionsResponse(BaseModel):
    lab: str
    positions: dict[str, NodePositionOut]
