import json
import sqlite3
import threading
from pathlib import Path

from netlab.dashboard.schemas import (
    ChaosRunSummary,
    PathSnapshot,
    TestCaseResult,
    TestRunDetail,
    TestRunSummary,
)

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent.parent / ".build" / "dashboard.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS test_runs (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    total INTEGER NOT NULL DEFAULT 0,
    passed INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    duration_ms REAL
);

CREATE TABLE IF NOT EXISTS test_cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    nodeid TEXT NOT NULL,
    name TEXT NOT NULL,
    classname TEXT NOT NULL,
    outcome TEXT NOT NULL,
    duration_ms REAL NOT NULL,
    message TEXT,
    FOREIGN KEY (run_id) REFERENCES test_runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_test_cases_run_id ON test_cases(run_id);

CREATE TABLE IF NOT EXISTS chaos_runs (
    id TEXT PRIMARY KEY,
    link_id TEXT NOT NULL,
    status TEXT NOT NULL,
    convergence_ms REAL,
    old_path_json TEXT NOT NULL,
    new_path_json TEXT,
    restored INTEGER NOT NULL,
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class DashboardDB:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_setting(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key = ?",
                (key,),
            ).fetchone()
        return str(row["value"]) if row is not None else None

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )
            self._conn.commit()

    def create_test_run(self, run_id: str, job_id: str, started_at: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO test_runs (id, job_id, status, started_at)
                VALUES (?, ?, ?, ?)
                """,
                (run_id, job_id, "running", started_at),
            )
            self._conn.commit()

    def complete_test_run(
        self,
        run_id: str,
        status: str,
        finished_at: str,
        total: int,
        passed: int,
        failed: int,
        skipped: int,
        duration_ms: float | None,
        cases: list[TestCaseResult],
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE test_runs
                SET status = ?, finished_at = ?, total = ?, passed = ?,
                    failed = ?, skipped = ?, duration_ms = ?
                WHERE id = ?
                """,
                (status, finished_at, total, passed, failed, skipped, duration_ms, run_id),
            )
            self._conn.executemany(
                """
                INSERT INTO test_cases (
                    run_id, nodeid, name, classname, outcome, duration_ms, message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run_id,
                        case.nodeid,
                        case.name,
                        case.classname,
                        case.outcome,
                        case.duration_ms,
                        case.message,
                    )
                    for case in cases
                ],
            )
            self._conn.commit()

    def list_test_runs(self, limit: int = 50) -> list[TestRunSummary]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, job_id, status, started_at, finished_at,
                       total, passed, failed, skipped, duration_ms
                FROM test_runs
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [TestRunSummary(**dict(row)) for row in rows]

    def get_test_run(self, run_id: str) -> TestRunDetail | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, job_id, status, started_at, finished_at,
                       total, passed, failed, skipped, duration_ms
                FROM test_runs
                WHERE id = ?
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                return None
            case_rows = self._conn.execute(
                """
                SELECT nodeid, name, classname, outcome, duration_ms, message
                FROM test_cases
                WHERE run_id = ?
                ORDER BY id ASC
                """,
                (run_id,),
            ).fetchall()
        cases = [TestCaseResult(**dict(case)) for case in case_rows]
        return TestRunDetail(**dict(row), tests=cases)

    def save_chaos_run(self, run: ChaosRunSummary) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO chaos_runs (
                    id, link_id, status, convergence_ms, old_path_json,
                    new_path_json, restored, error, created_at, finished_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.id,
                    run.link_id,
                    run.status,
                    run.convergence_ms,
                    run.old_path.model_dump_json(),
                    run.new_path.model_dump_json() if run.new_path is not None else None,
                    1 if run.restored else 0,
                    run.error,
                    run.created_at,
                    run.finished_at,
                ),
            )
            self._conn.commit()

    def list_chaos_runs(self, limit: int = 50) -> list[ChaosRunSummary]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, link_id, status, convergence_ms, old_path_json,
                       new_path_json, restored, error, created_at, finished_at
                FROM chaos_runs
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        runs: list[ChaosRunSummary] = []
        for row in rows:
            old_path = PathSnapshot.model_validate(json.loads(row["old_path_json"]))
            new_path = (
                PathSnapshot.model_validate(json.loads(row["new_path_json"]))
                if row["new_path_json"] is not None
                else None
            )
            runs.append(
                ChaosRunSummary(
                    id=row["id"],
                    link_id=row["link_id"],
                    status=row["status"],
                    convergence_ms=row["convergence_ms"],
                    old_path=old_path,
                    new_path=new_path,
                    restored=bool(row["restored"]),
                    error=row["error"],
                    created_at=row["created_at"],
                    finished_at=row["finished_at"],
                )
            )
        return runs
