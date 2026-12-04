from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from netlab.dashboard.deps import JobsDep
from netlab.dashboard.errors import ApiError
from netlab.dashboard.jobs import JobManager
from netlab.dashboard.schemas import ErrorResponse, JobDetailResponse

router = APIRouter(tags=["jobs"])


@router.get(
    "/api/jobs/{job_id}",
    response_model=JobDetailResponse,
    responses={404: {"model": ErrorResponse}},
)
def read_job(job_id: str, jobs: JobsDep) -> JobDetailResponse:
    return jobs.get_job(job_id).to_detail()


@router.websocket("/ws/jobs/{job_id}")
async def stream_job(websocket: WebSocket, job_id: str) -> None:
    jobs: JobManager = websocket.app.state.jobs
    try:
        lines, job_status, exit_code, queue = jobs.subscribe(job_id)
    except ApiError:
        await websocket.close(code=4404, reason="Job not found")
        return

    await websocket.accept()
    try:
        for line in lines:
            await websocket.send_json({"type": "line", "line": line})
        if queue is None:
            finished_job = jobs.get_job(job_id)
            await websocket.send_json(
                {
                    "type": "status",
                    "status": job_status,
                    "exit_code": exit_code,
                    "error": finished_job.error,
                    "result": finished_job.result,
                }
            )
            await websocket.close()
            return

        while True:
            event = await queue.get()
            if event is None:
                await websocket.close()
                break
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    finally:
        if queue is not None:
            jobs.unsubscribe(job_id, queue)
