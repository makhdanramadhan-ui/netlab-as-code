from fastapi import APIRouter

from netlab.dashboard.deps import DbDep, LabsDirDep
from netlab.dashboard.schemas import (
    FirewallDefaultPolicyOut,
    PolicyResponse,
    PolicyRuleOut,
    TestCaseResult,
)
from netlab.expectations import LabExpectations, load_expectations
from netlab.firewall import (
    FirewallDefaultPolicy,
    FirewallPolicy,
    load_firewall_policy,
)
from netlab.lab import resolve_lab_paths

router = APIRouter(prefix="/api/policy", tags=["policy"])


def _rule_test_index(exp: LabExpectations) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for reach in exp.reachability:
        if reach.rule:
            mapping.setdefault(reach.rule, []).append(f"test_reachability[{reach.test_id}]")
    for path in exp.paths:
        if path.rule:
            mapping.setdefault(path.rule, []).append(f"test_paths[{path.test_id}]")
    return mapping


def _aggregate_outcome(
    linked_tests: list[str],
    cases_by_name: dict[str, TestCaseResult],
) -> tuple[str, str, str]:
    if not linked_tests:
        return "-", "not_covered", "No expectation linked to this rule"

    test_label = ", ".join(linked_tests)
    matched = [cases_by_name[name] for name in linked_tests if name in cases_by_name]
    if not matched:
        return test_label, "not_run", "No test run recorded yet"

    for status in ("error", "failed"):
        bad = next((c for c in matched if c.outcome == status), None)
        if bad is not None:
            detail = f": {bad.message}" if bad.message else ""
            return test_label, status, f"{bad.name} {status}{detail}"

    passed = [c for c in matched if c.outcome == "passed"]
    if len(passed) == len(matched):
        if len(passed) == 1:
            c = passed[0]
            return test_label, "passed", f"{c.name} passed ({c.duration_ms:.1f} ms)"
        return (
            test_label,
            "passed",
            f"{len(passed)}/{len(linked_tests)} linked expectations passed",
        )

    skipped = next((c for c in matched if c.outcome == "skipped"), matched[0])
    detail = f": {skipped.message}" if skipped.message else ""
    return test_label, "skipped", f"{skipped.name} skipped{detail}"


@router.get("", response_model=PolicyResponse)
def get_policy(db: DbDep, labs_dir: LabsDirDep) -> PolicyResponse:
    lab = resolve_lab_paths(labs_dir=labs_dir)
    if lab.firewall_file.exists():
        policy = load_firewall_policy(lab.firewall_file)
    else:
        policy = FirewallPolicy(
            zones={},
            admin_hosts=(),
            management_ports=(),
            default_policy=FirewallDefaultPolicy(),
            rules=(),
        )
    exp = (
        load_expectations(lab.expectations_file, firewall_file=lab.firewall_file)
        if lab.expectations_file.exists()
        else LabExpectations()
    )
    rule_tests = _rule_test_index(exp)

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
        test_name, outcome, observed = _aggregate_outcome(
            rule_tests.get(rule.id, []),
            cases_by_name,
        )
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
