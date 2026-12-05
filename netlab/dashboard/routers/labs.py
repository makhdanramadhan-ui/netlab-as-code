import asyncio
import shutil
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Response, UploadFile, status

from netlab.dashboard import lab_store
from netlab.dashboard.deps import (
    DbDep,
    GatewayDep,
    JobsDep,
    LabsDirDep,
    StateNotifierDep,
    UploadDirDep,
)
from netlab.dashboard.errors import ApiError
from netlab.dashboard.jobs import DEFAULT_REPO_ROOT
from netlab.dashboard.lab_store import (
    CONFIG_EXTENSIONS,
    MAX_IMPORT_BYTES,
    has_running_containers,
    is_lab_running,
    list_lab_files,
    list_labs,
    read_lab_metadata,
    require_lab_dir,
    safe_extract_zip,
    validate_lab_name,
    write_imported_lab_metadata,
)
from netlab.dashboard.schemas import (
    ActiveLabResponse,
    CreateLabRequest,
    CreateLabResponse,
    ErrorResponse,
    JobAcceptedResponse,
    LabFileOut,
    LabPositionsResponse,
    LabPositionsUpdateRequest,
    LabReportResponse,
    LabSummaryOut,
    NodePositionOut,
    SwitchActiveLabRequest,
)
from netlab.dashboard.topology import parse_topology
from netlab.expectations import ExpectationsError, PositionHint, delete_positions, save_positions
from netlab.importer import (
    PKT_INSTALL_COMMAND,
    import_config_dir,
    import_pkt,
    pkt_cli_installed,
)
from netlab.lab import DEFAULT_LAB, get_lab_name, resolve_lab_paths, set_active_lab
from scripts.new_lab import scaffold_lab

router = APIRouter(prefix="/api/labs", tags=["labs"])


@router.get("", response_model=list[LabSummaryOut])
def get_labs(labs_dir: LabsDirDep, gateway: GatewayDep) -> list[LabSummaryOut]:
    return list_labs(labs_dir, gateway=gateway)


@router.get("/active", response_model=ActiveLabResponse)
def get_active_lab_status(labs_dir: LabsDirDep, gateway: GatewayDep) -> ActiveLabResponse:
    paths = resolve_lab_paths(labs_dir=labs_dir)
    running = is_lab_running(paths, lab_store.list_running_containers(), gateway=gateway)
    return ActiveLabResponse(name=paths.name, running=running)


@router.put(
    "/active",
    response_model=ActiveLabResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def switch_active_lab(
    req: SwitchActiveLabRequest,
    labs_dir: LabsDirDep,
    db: DbDep,
    jobs: JobsDep,
    gateway: GatewayDep,
    notifier: StateNotifierDep,
) -> ActiveLabResponse:
    with jobs.lab_lock("lab_switch"):
        require_lab_dir(labs_dir, req.name)
        set_active_lab(req.name)
        db.set_setting("active_lab", req.name)
        paths = resolve_lab_paths(req.name, labs_dir=labs_dir)
        running = is_lab_running(paths, lab_store.list_running_containers(), gateway=gateway)
        notifier.notify()
        return ActiveLabResponse(name=paths.name, running=running)


@router.post(
    "",
    response_model=CreateLabResponse,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def create_lab(req: CreateLabRequest, labs_dir: LabsDirDep) -> CreateLabResponse:
    name = validate_lab_name(req.name)
    if (labs_dir / name).exists():
        raise ApiError(409, "lab_exists", f"Lab '{name}' already exists")
    try:
        scaffold_lab(name, labs_dir=labs_dir)
    except ValueError as exc:
        raise ApiError(400, "invalid_name", str(exc)) from exc
    except FileExistsError as exc:
        raise ApiError(409, "lab_exists", f"Lab '{name}' already exists") from exc
    return CreateLabResponse(name=name)


@router.post(
    "/import",
    response_model=JobAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        424: {"model": ErrorResponse},
    },
)
async def import_lab(
    labs_dir: LabsDirDep,
    upload_dir: UploadDirDep,
    jobs: JobsDep,
    name: Annotated[str, Form(...)],
    kind: Annotated[str, Form(...)],
    router_platform: Annotated[str, Form()] = "frr",
    files_bracket: Annotated[list[UploadFile] | None, File(alias="files[]")] = None,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> JobAcceptedResponse:
    cleaned_name = validate_lab_name(name)
    if (labs_dir / cleaned_name).exists():
        raise ApiError(409, "lab_exists", f"Lab '{cleaned_name}' already exists")
    if kind not in ("pkt", "configs"):
        raise ApiError(400, "invalid_input", f"Unsupported import kind '{kind}'")
    if router_platform not in ("frr", "routeros"):
        raise ApiError(400, "invalid_input", f"Unsupported router_platform '{router_platform}'")

    uploaded = files_bracket or files
    if not uploaded:
        raise ApiError(400, "invalid_input", "No files uploaded")

    if kind == "pkt" and not pkt_cli_installed():
        raise ApiError(
            424,
            "pkt_tool_missing",
            f"Packet Tracer CLI 'pkt' is not installed. Install with: {PKT_INSTALL_COMMAND}",
        )

    jobs._check_lab_lock()

    job_upload_dir = (upload_dir / uuid.uuid4().hex[:12]).resolve()
    job_upload_dir.mkdir(parents=True, exist_ok=True)
    try:
        raw_dir = job_upload_dir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        total_bytes = 0
        saved_files: list[Path] = []
        for idx, upload in enumerate(uploaded):
            raw_name = Path(upload.filename or f"file_{idx}").name
            if not raw_name or raw_name in (".", ".."):
                raise ApiError(400, "invalid_input", "Invalid uploaded filename")
            content = await upload.read()
            total_bytes += len(content)
            if total_bytes > MAX_IMPORT_BYTES:
                raise ApiError(413, "too_large", "Uploaded files exceed 20 MB limit")
            target = (raw_dir / raw_name).resolve()
            if not target.is_relative_to(raw_dir.resolve()):
                raise ApiError(400, "invalid_input", "Invalid uploaded filename")
            target.write_bytes(content)
            saved_files.append(target)

        pkt_file: Path | None = None
        configs_dir: Path | None = None

        if len(saved_files) == 1 and saved_files[0].suffix.lower() == ".zip":
            extract_dir = job_upload_dir / "extracted"
            extracted = safe_extract_zip(saved_files[0], extract_dir)
            if kind == "pkt":
                pkt_matches = [p for p in extracted if p.suffix.lower() == ".pkt"]
                if len(pkt_matches) != 1:
                    raise ApiError(
                        400,
                        "invalid_input",
                        "Zip archive must contain exactly one .pkt file",
                    )
                pkt_file = pkt_matches[0]
            else:
                cfg_matches = [p for p in extracted if p.suffix.lower() in CONFIG_EXTENSIONS]
                if not cfg_matches:
                    raise ApiError(
                        400,
                        "invalid_input",
                        "Zip archive contains no .cfg/.txt/.conf files",
                    )
                configs_dir = job_upload_dir / "configs"
                configs_dir.mkdir(parents=True, exist_ok=True)
                for i, cfg_path in enumerate(cfg_matches):
                    dest = configs_dir / cfg_path.name
                    if dest.exists():
                        dest = configs_dir / f"{i}_{cfg_path.name}"
                    shutil.copy2(cfg_path, dest)
        else:
            if kind == "pkt":
                if len(saved_files) != 1 or saved_files[0].suffix.lower() != ".pkt":
                    raise ApiError(
                        400,
                        "invalid_input",
                        "Packet Tracer import requires a single .pkt file or a .zip containing one",
                    )
                pkt_file = saved_files[0]
            else:
                bad = [p.name for p in saved_files if p.suffix.lower() not in CONFIG_EXTENSIONS]
                if bad:
                    raise ApiError(
                        400,
                        "invalid_input",
                        f"Unsupported config file extension: {', '.join(bad)}",
                    )
                configs_dir = raw_dir
    except Exception:
        shutil.rmtree(job_upload_dir, ignore_errors=True)
        raise

    async def run_import(emit: Callable[[str], Awaitable[None]]) -> dict[str, Any]:
        try:
            await emit(
                f"Importing {kind} into lab '{cleaned_name}' (platform={router_platform})..."
            )
            if kind == "pkt":
                assert pkt_file is not None
                res = await asyncio.to_thread(
                    import_pkt,
                    pkt_file,
                    cleaned_name,
                    labs_dir=labs_dir,
                    router_platform=router_platform,
                )
            else:
                assert configs_dir is not None
                res = await asyncio.to_thread(
                    import_config_dir,
                    configs_dir,
                    cleaned_name,
                    labs_dir=labs_dir,
                    router_platform=router_platform,
                )
            write_imported_lab_metadata(res.lab_dir, cleaned_name, kind, router_platform)
            report_markdown = res.report_path.read_text(encoding="utf-8")
            await emit(
                f"Imported '{cleaned_name}': {res.devices_mapped} devices, "
                f"{res.unsupported_count} unsupported entries"
            )
            return {
                "name": res.lab_name,
                "unsupported_count": res.unsupported_count,
                "report_markdown": report_markdown,
            }
        finally:
            shutil.rmtree(job_upload_dir, ignore_errors=True)

    job = jobs.start_fn_job("lab_import", run_import, mutating=True)
    return JobAcceptedResponse(job_id=job.id, kind=job.kind, status=job.status)


@router.get(
    "/{name}/report",
    response_model=LabReportResponse,
    responses={404: {"model": ErrorResponse}},
)
def get_lab_report(name: str, labs_dir: LabsDirDep) -> LabReportResponse:
    lab_dir = require_lab_dir(labs_dir, name)
    report_path = lab_dir / "IMPORT_REPORT.md"
    if not report_path.is_file():
        raise ApiError(404, "no_report", f"Lab '{name}' has no import report")
    return LabReportResponse(markdown=report_path.read_text(encoding="utf-8"))


@router.get(
    "/{name}/files",
    response_model=list[LabFileOut],
    responses={404: {"model": ErrorResponse}},
)
def get_lab_files(name: str, labs_dir: LabsDirDep) -> list[LabFileOut]:
    return list_lab_files(labs_dir, name, DEFAULT_REPO_ROOT)


@router.put(
    "/{name}/positions",
    response_model=LabPositionsResponse,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def update_lab_positions(
    name: str,
    req: LabPositionsUpdateRequest,
    labs_dir: LabsDirDep,
    notifier: StateNotifierDep,
) -> LabPositionsResponse:
    lab_dir = require_lab_dir(labs_dir, name)
    topo_nodes, _ = parse_topology(lab_dir / "topology.clab.yml")
    known_nodes = {node.name for node in topo_nodes}
    unknown_nodes = sorted(k for k in req.positions if k not in known_nodes)
    if unknown_nodes:
        raise ApiError(
            422,
            "unknown_node",
            f"Unknown node(s) in positions: {', '.join(unknown_nodes)}",
            details={"unknown_nodes": unknown_nodes, "known_nodes": sorted(known_nodes)},
        )
    hints = {k: PositionHint(x=v.x, y=v.y) for k, v in req.positions.items()}
    try:
        merged = save_positions(lab_dir / "expectations.yml", hints)
    except ExpectationsError as exc:
        raise ApiError(422, "invalid_positions", str(exc)) from exc
    if get_lab_name() == name:
        notifier.notify()
    return LabPositionsResponse(
        lab=name,
        positions={k: NodePositionOut(x=v.x, y=v.y) for k, v in merged.items()},
    )


@router.delete(
    "/{name}/positions",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorResponse}},
)
def delete_lab_positions(
    name: str,
    labs_dir: LabsDirDep,
    notifier: StateNotifierDep,
) -> Response:
    lab_dir = require_lab_dir(labs_dir, name)
    delete_positions(lab_dir / "expectations.yml")
    if get_lab_name() == name:
        notifier.notify()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def delete_lab(
    name: str,
    labs_dir: LabsDirDep,
    db: DbDep,
    jobs: JobsDep,
    gateway: GatewayDep,
    notifier: StateNotifierDep,
) -> Response:
    with jobs.lab_lock("lab_delete"):
        lab_dir = require_lab_dir(labs_dir, name)
        _, _, example, _ = read_lab_metadata(lab_dir, name)
        if example:
            raise ApiError(403, "example_lab", f"Example lab '{name}' cannot be deleted")
        paths = resolve_lab_paths(name, labs_dir=labs_dir)
        running_containers = lab_store.list_running_containers()
        if has_running_containers(paths, running_containers) or is_lab_running(
            paths, running_containers, gateway=gateway
        ):
            raise ApiError(409, "lab_running", f"Lab '{name}' has running containers")
        shutil.rmtree(lab_dir)
        if get_lab_name() == name:
            fallback = DEFAULT_LAB
            if not (labs_dir / fallback / "topology.clab.yml").is_file():
                fallback = next(
                    (
                        p.name
                        for p in sorted(labs_dir.iterdir())
                        if p.is_dir() and (p / "topology.clab.yml").is_file()
                    ),
                    DEFAULT_LAB,
                )
            set_active_lab(fallback)
            db.set_setting("active_lab", fallback)
            notifier.notify()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
