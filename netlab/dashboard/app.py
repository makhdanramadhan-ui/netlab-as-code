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
from netlab.dashboard.routers import chaos, jobs, lab, policy, tests, ws
from netlab.dashboard.topology import LabGateway, LiveLabGateway

DEFAULT_STATIC_DIR = Path(__file__).resolve().parent.parent.parent / "web" / "dist"


def create_app(
    gateway: LabGateway | None = None,
    db_path: Path | None = None,
    runner: ProcessRunner | None = None,
    state_poll_interval: float = ws.STATE_POLL_INTERVAL_SECONDS,
    static_dir: Path | None = DEFAULT_STATIC_DIR,
) -> FastAPI:
    resolved_db_path = db_path or Path(os.environ.get("NETLAB_DB_PATH", str(DEFAULT_DB_PATH)))

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.gateway = gateway or LiveLabGateway()
        application.state.db = DashboardDB(resolved_db_path)
        application.state.jobs = JobManager(runner=runner)
        application.state.state_poll_interval = state_poll_interval
        application.state.state_notifier = ws.StateNotifier()
        try:
            yield
        finally:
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
