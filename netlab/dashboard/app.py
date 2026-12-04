import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from netlab.dashboard.db import DEFAULT_DB_PATH, DashboardDB
from netlab.dashboard.errors import register_error_handlers
from netlab.dashboard.jobs import JobManager, ProcessRunner
from netlab.dashboard.routers import chaos, jobs, lab, tests, ws
from netlab.dashboard.topology import LabGateway, LiveLabGateway


def create_app(
    gateway: LabGateway | None = None,
    db_path: Path | None = None,
    runner: ProcessRunner | None = None,
    state_poll_interval: float = ws.STATE_POLL_INTERVAL_SECONDS,
) -> FastAPI:
    resolved_db_path = db_path or Path(os.environ.get("NETLAB_DB_PATH", str(DEFAULT_DB_PATH)))

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.gateway = gateway or LiveLabGateway()
        application.state.db = DashboardDB(resolved_db_path)
        application.state.jobs = JobManager(runner=runner)
        application.state.state_poll_interval = state_poll_interval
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
    application.include_router(tests.router)
    application.include_router(jobs.router)
    application.include_router(chaos.router)
    application.include_router(ws.router)
    return application


app = create_app()
