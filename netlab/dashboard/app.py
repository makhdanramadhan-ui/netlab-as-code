import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from netlab.dashboard.db import DEFAULT_DB_PATH, DashboardDB
from netlab.dashboard.errors import register_error_handlers
from netlab.dashboard.jobs import JobManager, ProcessRunner
from netlab.dashboard.routers import chaos, jobs, lab, labs, policy, tests, ws
from netlab.dashboard.topology import LabGateway, LiveLabGateway
from netlab.lab import LABS_DIR, get_lab_name, set_active_lab

DEFAULT_STATIC_DIR = Path(__file__).resolve().parent.parent.parent / "web" / "dist"


def create_app(
    gateway: LabGateway | None = None,
    db_path: Path | None = None,
    runner: ProcessRunner | None = None,
    state_poll_interval: float = ws.STATE_POLL_INTERVAL_SECONDS,
    static_dir: Path | None = DEFAULT_STATIC_DIR,
    labs_dir: Path | None = None,
) -> FastAPI:
    resolved_db_path = db_path or Path(os.environ.get("NETLAB_DB_PATH", str(DEFAULT_DB_PATH)))
    resolved_labs_dir = labs_dir or LABS_DIR

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.labs_dir = resolved_labs_dir
        application.state.upload_dir = resolved_db_path.parent / "uploads"
        application.state.gateway = gateway or LiveLabGateway(labs_dir=labs_dir)
        application.state.db = DashboardDB(resolved_db_path)
        saved_active = application.state.db.get_setting("active_lab")
        if saved_active and (resolved_labs_dir / saved_active / "topology.clab.yml").is_file():
            set_active_lab(saved_active)
        else:
            initial = get_lab_name()
            if (
                resolved_labs_dir.is_dir()
                and not (resolved_labs_dir / initial / "topology.clab.yml").is_file()
            ):
                fallback = next(
                    (
                        p.name
                        for p in sorted(resolved_labs_dir.iterdir())
                        if p.is_dir() and (p / "topology.clab.yml").is_file()
                    ),
                    initial,
                )
                set_active_lab(fallback)
            else:
                set_active_lab(initial)
        application.state.jobs = JobManager(runner=runner)
        application.state.state_poll_interval = state_poll_interval
        application.state.state_notifier = ws.StateNotifier()
        try:
            yield
        finally:
            set_active_lab(None)
            await application.state.jobs.shutdown()
            application.state.db.close()

    application = FastAPI(
        title="netlab-as-code Dashboard API",
        version="0.1.0",
        description="Localhost-only backend API for controlling and inspecting netlab-as-code.",
        lifespan=lifespan,
    )
    register_error_handlers(application)
    application.include_router(lab.router)
    application.include_router(labs.router)
    application.include_router(policy.router)
    application.include_router(tests.router)
    application.include_router(jobs.router)
    application.include_router(chaos.router)
    application.include_router(ws.router)

    if static_dir is not None and (static_dir / "index.html").is_file():
        resolved_static = static_dir.resolve()
        assets_dir = resolved_static / "assets"
        if assets_dir.is_dir():
            application.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "ws/")) or full_path in ("api", "ws"):
                raise HTTPException(status_code=404, detail="Not found")
            if full_path:
                candidate = (resolved_static / full_path).resolve()
                if candidate.is_relative_to(resolved_static) and candidate.is_file():
                    return FileResponse(candidate)
            return FileResponse(resolved_static / "index.html")

    return application


app = create_app()
