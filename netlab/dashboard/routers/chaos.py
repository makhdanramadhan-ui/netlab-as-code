import asyncio

from fastapi import APIRouter

from netlab.dashboard.deps import DbDep, GatewayDep, JobsDep
from netlab.dashboard.schemas import (
    ChaosRunsListResponse,
    ConvergenceRequest,
    ConvergenceResponse,
    ErrorResponse,
)
from netlab.dashboard.services import run_convergence_test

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
) -> ConvergenceResponse:
    with jobs.lab_lock("chaos_convergence"):
        return await asyncio.to_thread(run_convergence_test, gateway, db, req)


@router.get("/runs", response_model=ChaosRunsListResponse)
def list_chaos_runs(db: DbDep) -> ChaosRunsListResponse:
    return ChaosRunsListResponse(runs=db.list_chaos_runs())
