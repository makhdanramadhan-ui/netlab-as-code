import asyncio

from fastapi import APIRouter, status

from netlab.dashboard.deps import GatewayDep, JobsDep, LabsDirDep, StateNotifierDep
from netlab.dashboard.errors import ApiError
from netlab.dashboard.lab_store import find_other_running_lab
from netlab.dashboard.schemas import (
    ApWirelessResponse,
    ErrorResponse,
    JobAcceptedResponse,
    LabStatusResponse,
    LinkActionResponse,
    RouterInterfacesResponse,
    RouterNeighborsResponse,
    RouterRoutesResponse,
    SwitchMacTableResponse,
    SwitchVlansResponse,
)
from netlab.dashboard.services import (
    build_lab_status,
    get_ap_wireless,
    get_router_interfaces,
    get_router_neighbors,
    get_router_routes,
    get_switch_mac_table,
    get_switch_vlans,
    set_link_action,
)
from netlab.lab import resolve_lab_paths

router = APIRouter(prefix="/api", tags=["lab"])


@router.get("/lab", response_model=LabStatusResponse)
def read_lab_status(gateway: GatewayDep) -> LabStatusResponse:
    return build_lab_status(gateway)


@router.post(
    "/lab/up",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={409: {"model": ErrorResponse}},
)
async def start_lab_up(jobs: JobsDep, labs_dir: LabsDirDep) -> JobAcceptedResponse:
    active_lab = resolve_lab_paths(labs_dir=labs_dir).name
    other = find_other_running_lab(active_lab, labs_dir)
    if other is not None:
        raise ApiError(
            409,
            "other_lab_running",
            f"Another lab '{other}' is currently running",
            details={"running_lab": other},
        )
    job = jobs.start_job("lab_up", ["make", "up", f"LAB={active_lab}"], mutating=True)
    return JobAcceptedResponse(job_id=job.id, kind=job.kind, status=job.status)


@router.post(
    "/lab/deploy",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={409: {"model": ErrorResponse}},
)
async def start_lab_deploy(jobs: JobsDep, labs_dir: LabsDirDep) -> JobAcceptedResponse:
    active_lab = resolve_lab_paths(labs_dir=labs_dir).name
    job = jobs.start_job("lab_deploy", ["make", "deploy", f"LAB={active_lab}"], mutating=True)
    return JobAcceptedResponse(job_id=job.id, kind=job.kind, status=job.status)


@router.post(
    "/lab/down",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={409: {"model": ErrorResponse}},
)
async def start_lab_down(jobs: JobsDep, labs_dir: LabsDirDep) -> JobAcceptedResponse:
    active_lab = resolve_lab_paths(labs_dir=labs_dir).name
    job = jobs.start_job("lab_down", ["make", "down", f"LAB={active_lab}"], mutating=True)
    return JobAcceptedResponse(job_id=job.id, kind=job.kind, status=job.status)


@router.get(
    "/routers/{name}/ospf-neighbors",
    response_model=RouterNeighborsResponse,
    responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def read_router_neighbors(name: str, gateway: GatewayDep) -> RouterNeighborsResponse:
    return get_router_neighbors(gateway, name)


@router.get(
    "/routers/{name}/interfaces",
    response_model=RouterInterfacesResponse,
    responses={404: {"model": ErrorResponse}},
)
def read_router_interfaces(name: str, gateway: GatewayDep) -> RouterInterfacesResponse:
    return get_router_interfaces(gateway, name)


@router.get(
    "/routers/{name}/routes",
    response_model=RouterRoutesResponse,
    responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def read_router_routes(name: str, gateway: GatewayDep) -> RouterRoutesResponse:
    return get_router_routes(gateway, name)


@router.get(
    "/switches/{name}/vlans",
    response_model=SwitchVlansResponse,
    responses={404: {"model": ErrorResponse}},
)
def read_switch_vlans(name: str, gateway: GatewayDep) -> SwitchVlansResponse:
    return get_switch_vlans(gateway, name)


@router.get(
    "/switches/{name}/mac-table",
    response_model=SwitchMacTableResponse,
    responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def read_switch_mac_table(name: str, gateway: GatewayDep) -> SwitchMacTableResponse:
    return get_switch_mac_table(gateway, name)


@router.get(
    "/aps/{name}/wireless",
    response_model=ApWirelessResponse,
    responses={404: {"model": ErrorResponse}},
)
def read_ap_wireless(name: str, gateway: GatewayDep) -> ApWirelessResponse:
    return get_ap_wireless(gateway, name)


@router.post(
    "/links/{link_id}/down",
    response_model=LinkActionResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
async def bring_link_down(
    link_id: str,
    gateway: GatewayDep,
    jobs: JobsDep,
    notifier: StateNotifierDep,
) -> LinkActionResponse:
    with jobs.lab_lock("link_down"):
        res = await asyncio.to_thread(set_link_action, gateway, link_id, up=False)
        notifier.notify()
        return res


@router.post(
    "/links/{link_id}/up",
    response_model=LinkActionResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
async def bring_link_up(
    link_id: str,
    gateway: GatewayDep,
    jobs: JobsDep,
    notifier: StateNotifierDep,
) -> LinkActionResponse:
    with jobs.lab_lock("link_up"):
        res = await asyncio.to_thread(set_link_action, gateway, link_id, up=True)
        notifier.notify()
        return res
