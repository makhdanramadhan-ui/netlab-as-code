from fastapi import APIRouter

from netlab.dashboard.deps import DbDep
from netlab.dashboard.schemas import (
    FirewallDefaultPolicyOut,
    PolicyResponse,
    PolicyRuleOut,
    TestCaseResult,
)
from netlab.firewall import DEFAULT_FIREWALL_FILE, load_firewall_policy

router = APIRouter(prefix="/api/policy", tags=["policy"])

RULE_TEST_MAP: dict[str, str] = {
    "allow-mgmt-admin-ssh": "test_management_access_restricted_to_admin_host",
    "allow-mgmt-admin-ros-api": "test_management_access_restricted_to_admin_host",
    "allow-core-ospf": "test_ospf_adjacencies_full",
    "allow-internal-icmp": "test_host_vlan_gateways",
    "allow-users-to-servers-http": "test_users_allowed_http_and_return_traffic",
    "deny-users-to-servers-ssh": "test_users_denied_ssh_times_out",
    "allow-users-to-remote-icmp": "test_h1_pings_h2",
    "allow-users-to-remote-traceroute": "test_primary_path_via_r2",
    "allow-servers-to-remote-icmp": "test_routed_inter_vlan_reachability",
    "allow-core-to-core": "test_h1_pings_h2",
    "allow-core-to-remote": "test_h1_pings_h2",
    "allow-remote-to-core": "test_h1_pings_h2",
}


def _observed_text(case: TestCaseResult | None) -> tuple[str, str]:
    if case is None:
        return "not_run", "No test run recorded yet"
    if case.outcome == "passed":
        return "passed", f"{case.name} passed ({case.duration_ms:.1f} ms)"
    detail = f": {case.message}" if case.message else ""
    return case.outcome, f"{case.name} {case.outcome}{detail}"


@router.get("", response_model=PolicyResponse)
def get_policy(db: DbDep) -> PolicyResponse:
    policy = load_firewall_policy(DEFAULT_FIREWALL_FILE)
    runs = db.list_test_runs(limit=10)
    latest_run = next((r for r in runs if r.status != "running"), None)
    cases_by_name: dict[str, TestCaseResult] = {}
    if latest_run is not None:
        detail = db.get_test_run(latest_run.id)
        if detail is not None:
            for case in detail.tests:
                cases_by_name[case.name] = case

    rules_out: list[PolicyRuleOut] = []
    for idx, rule in enumerate(policy.rules, start=1):
        test_name = RULE_TEST_MAP.get(rule.id, "test_default_deny_and_stateful_return_only")
        case = cases_by_name.get(test_name)
        outcome, observed = _observed_text(case)
        rules_out.append(
            PolicyRuleOut(
                order=idx,
                id=rule.id,
                chain=rule.chain,
                src_zone=rule.src_zone,
                dst_zone=rule.dst_zone,
                protocol=rule.protocol,
                port=rule.port,
                action=rule.action,
                description=rule.description,
                test_name=test_name,
                test_outcome=outcome,  # type: ignore[arg-type]
                observed_outcome=observed,
            )
        )

    return PolicyResponse(
        default_policy=FirewallDefaultPolicyOut(
            input=policy.default_policy.input,
            forward=policy.default_policy.forward,
            established_related=policy.default_policy.established_related,
        ),
        admin_hosts=list(policy.admin_hosts),
        latest_run_id=latest_run.id if latest_run else None,
        latest_run_at=latest_run.finished_at if latest_run else None,
        rules=rules_out,
    )
