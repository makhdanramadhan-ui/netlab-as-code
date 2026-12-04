import uuid
from pathlib import Path

from fastapi import APIRouter, status

from netlab.dashboard.deps import DbDep, JobsDep, LabsDirDep
from netlab.dashboard.errors import ApiError
from netlab.dashboard.jobs import DEFAULT_REPO_ROOT, utc_now_iso
from netlab.dashboard.schemas import (
    ErrorResponse,
    ExpectationCaseSummary,
    ExpectationsListResponse,
    JobAcceptedResponse,
    TestRunDetail,
    TestRunsListResponse,
)
from netlab.dashboard.services import parse_junit_xml
from netlab.expectations import load_expectations
from netlab.lab import resolve_lab_paths

router = APIRouter(prefix="/api/tests", tags=["tests"])


@router.post(
    "/run",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={409: {"model": ErrorResponse}},
)
async def run_tests(jobs: JobsDep, db: DbDep, labs_dir: LabsDirDep) -> JobAcceptedResponse:
    run_id = uuid.uuid4().hex[:12]
    build_dir = DEFAULT_REPO_ROOT / ".build"
    build_dir.mkdir(parents=True, exist_ok=True)
    xml_path = build_dir / f"junit-{run_id}.xml"

    def on_complete(exit_code: int, _lines: list[str]) -> None:
        finished_at = utc_now_iso()
        if xml_path.exists():
            try:
                total, passed, failed, skipped, duration_ms, cases = parse_junit_xml(xml_path)
                run_status = "passed" if failed == 0 and exit_code == 0 else "failed"
                db.complete_test_run(
                    run_id=run_id,
                    status=run_status,
                    finished_at=finished_at,
                    total=total,
                    passed=passed,
                    failed=failed,
                    skipped=skipped,
                    duration_ms=duration_ms,
                    cases=cases,
                )
            finally:
                xml_path.unlink(missing_ok=True)
        else:
            db.complete_test_run(
                run_id=run_id,
                status="error",
                finished_at=finished_at,
                total=0,
                passed=0,
                failed=0,
                skipped=0,
                duration_ms=None,
                cases=[],
            )

    cmd: list[str] = [
        "uv",
        "run",
        "pytest",
        "-v",
        "tests/test_routing.py",
        "tests/test_switching.py",
        "tests/test_firewall.py",
        "tests/test_wireless.py",
        "tests/test_expectations.py",
        f"--junitxml={Path('.build') / f'junit-{run_id}.xml'}",
    ]
    active_lab = resolve_lab_paths(labs_dir=labs_dir).name
    job = jobs.start_job(
        "tests_run",
        cmd,
        mutating=True,
        on_complete=on_complete,
        env={"NETLAB_LAB": active_lab},
    )
    db.create_test_run(run_id=run_id, job_id=job.id, started_at=job.created_at)
    return JobAcceptedResponse(job_id=job.id, kind=job.kind, status=job.status, run_id=run_id)


@router.get("/expectations", response_model=ExpectationsListResponse)
def list_expectations(labs_dir: LabsDirDep) -> ExpectationsListResponse:
    lab = resolve_lab_paths(labs_dir=labs_dir)
    exp = load_expectations(lab.expectations_file) if lab.expectations_file.exists() else None
    cases: list[ExpectationCaseSummary] = []
    if exp is not None:
        for r in exp.reachability:
            proto = r.protocol if r.port is None else f"{r.protocol}/{r.port}"
            cases.append(
                ExpectationCaseSummary(
                    kind="reachability",
                    id=r.test_id,
                    summary=f"{r.src} -> {r.dst} ({r.expect} {proto})",
                )
            )
        for p in exp.paths:
            cases.append(
                ExpectationCaseSummary(
                    kind="path",
                    id=p.test_id,
                    summary=f"{p.src} -> {p.dst} via {' -> '.join(p.routers)}",
                )
            )
        for f in exp.failover:
            path_str = " -> ".join(f.expected_path)
            cases.append(
                ExpectationCaseSummary(
                    kind="failover",
                    id=f.test_id,
                    summary=f"{f.src} -> {f.dst} cut {f.cut_link} -> {path_str}",
                )
            )
        for v in exp.vlans:
            cases.append(
                ExpectationCaseSummary(
                    kind="vlan",
                    id=v.test_id,
                    summary=f"{v.host} on VLAN {v.vlan_id}",
                )
            )
    return ExpectationsListResponse(lab=lab.name, cases=cases)


@router.get("/runs", response_model=TestRunsListResponse)
def list_test_runs(db: DbDep) -> TestRunsListResponse:
    return TestRunsListResponse(runs=db.list_test_runs())


@router.get(
    "/runs/{run_id}",
    response_model=TestRunDetail,
    responses={404: {"model": ErrorResponse}},
)
def read_test_run(run_id: str, db: DbDep) -> TestRunDetail:
    run = db.get_test_run(run_id)
    if run is None:
        raise ApiError(404, "test_run_not_found", f"Test run '{run_id}' not found")
    return run
