import asyncio

from fastapi import APIRouter

from netlab.dashboard.deps import DbDep, GatewayDep, JobsDep, StateNotifierDep
from netlab.dashboard.schemas import (
    ChaosRunsListResponse,
    ChaosTargetDefaults,
    ConvergenceRequest,
    ConvergenceResponse,
    ErrorResponse,
)
from netlab.dashboard.services import get_chaos_targets, run_convergence_test

router = APIRouter(prefix="/api/chaos", tags=["chaos"])


@router.post(
    "/convergence",
    response_model=ConvergenceResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)
async def trigger_convergence(
    req: ConvergenceRequest,
    gateway: GatewayDep,
    db: DbDep,
    jobs: JobsDep,
    notifier: StateNotifierDep,
) -> ConvergenceResponse:
    with jobs.lab_lock("chaos_convergence"):
        res = await asyncio.to_thread(run_convergence_test, gateway, db, req, notifier.notify)
        notifier.notify()
        return res


@router.get("/targets", response_model=ChaosTargetDefaults)
def read_chaos_targets(gateway: GatewayDep) -> ChaosTargetDefaults:
    return get_chaos_targets(gateway)


@router.get("/runs", response_model=ChaosRunsListResponse)
def list_chaos_runs(db: DbDep) -> ChaosRunsListResponse:
    return ChaosRunsListResponse(runs=db.list_chaos_runs())
