import asyncio
import contextlib
import os
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from netlab.dashboard.errors import ApiError
from netlab.dashboard.schemas import JobDetailResponse, JobKind, JobStatus

DEFAULT_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class ProcessRunner(Protocol):
    async def run(
        self,
        cmd: list[str],
        cwd: Path,
        on_line: Callable[[str], Awaitable[None]],
    ) -> int: ...


class SubprocessRunner:
    async def run(
        self,
        cmd: list[str],
        cwd: Path,
        on_line: Callable[[str], Awaitable[None]],
        env: dict[str, str] | None = None,
    ) -> int:
        proc_env = (os.environ | env) if env else None
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=proc_env,
        )
        assert proc.stdout is not None
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            await on_line(line)
        return await proc.wait()


@dataclass
class JobRecord:
    id: str
    kind: JobKind
    status: JobStatus
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    error: str | None = None
    output_lines: list[str] = field(default_factory=list)
    subscribers: set[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=set)
    mutating: bool = False
    result: dict[str, Any] | None = None

    def to_detail(self) -> JobDetailResponse:
        return JobDetailResponse(
            id=self.id,
            kind=self.kind,
            status=self.status,
            created_at=self.created_at,
            started_at=self.started_at,
            finished_at=self.finished_at,
            exit_code=self.exit_code,
            error=self.error,
            output_lines=list(self.output_lines),
            result=self.result,
        )


class JobManager:
    def __init__(
        self,
        runner: ProcessRunner | None = None,
        repo_root: Path = DEFAULT_REPO_ROOT,
    ) -> None:
        self._runner: ProcessRunner = runner or SubprocessRunner()
        self._repo_root = repo_root
        self._jobs: dict[str, JobRecord] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._active_lab_op: tuple[str, str] | None = None

    def _check_lab_lock(self) -> None:
        if self._active_lab_op is None:
            return
        op_id, op_kind = self._active_lab_op
        raise ApiError(
            409,
            "job_conflict",
            "Another lab-mutating operation is already running",
            details={"active_job_id": op_id, "active_kind": op_kind},
        )

    @contextlib.contextmanager
    def lab_lock(self, kind: str) -> Iterator[str]:
        self._check_lab_lock()
        op_id = uuid.uuid4().hex[:12]
        self._active_lab_op = (op_id, kind)
        try:
            yield op_id
        finally:
            if self._active_lab_op is not None and self._active_lab_op[0] == op_id:
                self._active_lab_op = None

    def get_job(self, job_id: str) -> JobRecord:
        job = self._jobs.get(job_id)
        if job is None:
            raise ApiError(404, "job_not_found", f"Job '{job_id}' not found")
        return job

    def start_job(
        self,
        kind: JobKind,
        cmd: list[str],
        mutating: bool = False,
        on_complete: Callable[[int, list[str]], Awaitable[None] | None] | None = None,
        env: dict[str, str] | None = None,
    ) -> JobRecord:
        if mutating:
            self._check_lab_lock()

        job_id = uuid.uuid4().hex[:12]
        job = JobRecord(
            id=job_id,
            kind=kind,
            status="queued",
            created_at=utc_now_iso(),
            mutating=mutating,
        )
        self._jobs[job_id] = job
        if mutating:
            self._active_lab_op = (job_id, kind)

        task = asyncio.create_task(self._execute_job(job, cmd, on_complete, env=env))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def start_fn_job(
        self,
        kind: JobKind,
        fn: Callable[[Callable[[str], Awaitable[None]]], Awaitable[dict[str, Any] | None]],
        mutating: bool = True,
        on_complete: Callable[[int, list[str]], Awaitable[None] | None] | None = None,
    ) -> JobRecord:
        if mutating:
            self._check_lab_lock()

        job_id = uuid.uuid4().hex[:12]
        job = JobRecord(
            id=job_id,
            kind=kind,
            status="queued",
            created_at=utc_now_iso(),
            mutating=mutating,
        )
        self._jobs[job_id] = job
        if mutating:
            self._active_lab_op = (job_id, kind)

        task = asyncio.create_task(self._execute_fn_job(job, fn, on_complete))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def shutdown(self) -> None:
        for task in list(self._tasks):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def subscribe(
        self, job_id: str
    ) -> tuple[list[str], JobStatus, int | None, asyncio.Queue[dict[str, Any] | None] | None]:
        job = self.get_job(job_id)
        lines = list(job.output_lines)
        if job.status in ("succeeded", "failed"):
            return lines, job.status, job.exit_code, None
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        job.subscribers.add(queue)
        return lines, job.status, job.exit_code, queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any] | None]) -> None:
        job = self._jobs.get(job_id)
        if job is not None:
            job.subscribers.discard(queue)

    async def _finalize_job(
        self,
        job: JobRecord,
        exit_code: int,
        on_complete: Callable[[int, list[str]], Awaitable[None] | None] | None,
    ) -> None:
        job.finished_at = utc_now_iso()
        if job.mutating and self._active_lab_op is not None and self._active_lab_op[0] == job.id:
            self._active_lab_op = None
        if on_complete is not None:
            try:
                res = on_complete(exit_code, job.output_lines)
                if asyncio.iscoroutine(res):
                    await res
            except Exception as exc:
                job.error = f"{job.error}; post-hook error: {exc}" if job.error else str(exc)
                job.status = "failed"
        status_event = {
            "type": "status",
            "status": job.status,
            "exit_code": job.exit_code,
            "error": job.error,
            "result": job.result,
        }
        for queue in list(job.subscribers):
            await queue.put(status_event)
            await queue.put(None)
        job.subscribers.clear()

    async def _execute_job(
        self,
        job: JobRecord,
        cmd: list[str],
        on_complete: Callable[[int, list[str]], Awaitable[None] | None] | None,
        env: dict[str, str] | None = None,
    ) -> None:
        job.status = "running"
        job.started_at = utc_now_iso()

        async def handle_line(line: str) -> None:
            job.output_lines.append(line)
            event = {"type": "line", "line": line}
            for queue in list(job.subscribers):
                await queue.put(event)

        exit_code = -1
        try:
            if env and isinstance(self._runner, SubprocessRunner):
                exit_code = await self._runner.run(cmd, self._repo_root, handle_line, env=env)
            else:
                exit_code = await self._runner.run(cmd, self._repo_root, handle_line)
            job.exit_code = exit_code
            job.status = "succeeded" if exit_code == 0 else "failed"
            if exit_code != 0 and job.error is None:
                job.error = f"Command exited with code {exit_code}"
        except asyncio.CancelledError:
            job.status = "failed"
            job.error = "Job cancelled"
            raise
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
        finally:
            await self._finalize_job(job, exit_code, on_complete)

    async def _execute_fn_job(
        self,
        job: JobRecord,
        fn: Callable[[Callable[[str], Awaitable[None]]], Awaitable[dict[str, Any] | None]],
        on_complete: Callable[[int, list[str]], Awaitable[None] | None] | None,
    ) -> None:
        job.status = "running"
        job.started_at = utc_now_iso()

        async def handle_line(line: str) -> None:
            job.output_lines.append(line)
            event = {"type": "line", "line": line}
            for queue in list(job.subscribers):
                await queue.put(event)

        exit_code = -1
        try:
            job.result = await fn(handle_line)
            exit_code = 0
            job.exit_code = 0
            job.status = "succeeded"
        except asyncio.CancelledError:
            job.status = "failed"
            job.error = "Job cancelled"
            raise
        except Exception as exc:
            exit_code = 1
            job.exit_code = 1
            job.status = "failed"
            job.error = str(exc)
        finally:
            await self._finalize_job(job, exit_code, on_complete)
