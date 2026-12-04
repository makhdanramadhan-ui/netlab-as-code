from pathlib import Path
from typing import Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection

from netlab.dashboard.db import DashboardDB
from netlab.dashboard.jobs import JobManager
from netlab.dashboard.routers.ws import StateNotifier
from netlab.dashboard.topology import LabGateway
from netlab.lab import LABS_DIR


def get_gateway(conn: HTTPConnection) -> LabGateway:
    return conn.app.state.gateway


def get_db(conn: HTTPConnection) -> DashboardDB:
    return conn.app.state.db


def get_jobs(conn: HTTPConnection) -> JobManager:
    return conn.app.state.jobs


def get_state_notifier(conn: HTTPConnection) -> StateNotifier:
    return conn.app.state.state_notifier


def get_labs_dir(conn: HTTPConnection) -> Path:
    return getattr(conn.app.state, "labs_dir", LABS_DIR)


def get_upload_dir(conn: HTTPConnection) -> Path:
    return conn.app.state.upload_dir


GatewayDep = Annotated[LabGateway, Depends(get_gateway)]
DbDep = Annotated[DashboardDB, Depends(get_db)]
JobsDep = Annotated[JobManager, Depends(get_jobs)]
StateNotifierDep = Annotated[StateNotifier, Depends(get_state_notifier)]
LabsDirDep = Annotated[Path, Depends(get_labs_dir)]
UploadDirDep = Annotated[Path, Depends(get_upload_dir)]
