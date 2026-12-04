from typing import Annotated

from fastapi import Depends
from starlette.requests import HTTPConnection

from netlab.dashboard.db import DashboardDB
from netlab.dashboard.jobs import JobManager
from netlab.dashboard.routers.ws import StateNotifier
from netlab.dashboard.topology import LabGateway


def get_gateway(conn: HTTPConnection) -> LabGateway:
    return conn.app.state.gateway


def get_db(conn: HTTPConnection) -> DashboardDB:
    return conn.app.state.db


def get_jobs(conn: HTTPConnection) -> JobManager:
    return conn.app.state.jobs


def get_state_notifier(conn: HTTPConnection) -> StateNotifier:
    return conn.app.state.state_notifier


GatewayDep = Annotated[LabGateway, Depends(get_gateway)]
DbDep = Annotated[DashboardDB, Depends(get_db)]
JobsDep = Annotated[JobManager, Depends(get_jobs)]
StateNotifierDep = Annotated[StateNotifier, Depends(get_state_notifier)]
