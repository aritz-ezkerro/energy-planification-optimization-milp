"""Run registry in ``projects/<p>/runs.sqlite`` (docs/ARCHITECTURE.md §3)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

REGISTRY_FILE = "runs.sqlite"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    #: A solution exists but uses slack: not physical (ADR 0006, V-SLACK).
    SUCCEEDED_WITH_SLACK = "succeeded_with_slack"
    #: Valid solution, but the solver stopped (time limit) before reaching solver.mip_gap.
    SUCCEEDED_SUBOPTIMAL = "succeeded_suboptimal"
    INFEASIBLE = "infeasible"
    #: Error, unbounded model, no solution, or a fatal post-solve check failed.
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"

    @property
    def finished(self) -> bool:
        return self not in (RunStatus.QUEUED, RunStatus.RUNNING)


_COLUMNS = (
    "run_id",
    "scenario",
    "variant",
    "status",
    "created_at",
    "started_at",
    "finished_at",
    "objective",
    "mip_gap",
    "message",
    "pid",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    scenario TEXT NOT NULL,
    variant TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    objective REAL,
    mip_gap REAL,
    message TEXT,
    pid INTEGER
)
"""


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    scenario: str
    variant: str | None
    status: RunStatus
    created_at: str
    started_at: str | None
    finished_at: str | None
    objective: float | None
    mip_gap: float | None
    message: str | None
    pid: int | None


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class RunRegistry:
    """Thin SQLite wrapper; one connection per operation (safe across processes)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute(_SCHEMA)

    @classmethod
    def for_project(cls, project_root: Path) -> RunRegistry:
        return cls(project_root / REGISTRY_FILE)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=30)
        try:
            with con:
                yield con
        finally:
            con.close()

    def create(
        self,
        run_id: str,
        scenario: str,
        *,
        status: RunStatus = RunStatus.QUEUED,
        variant: str | None = None,
    ) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO runs (run_id, scenario, variant, status, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (run_id, scenario, variant, str(status), now()),
            )

    def update(self, run_id: str, **fields: Any) -> None:
        unknown = set(fields) - set(_COLUMNS)
        if unknown:
            raise ValueError(f"unknown run fields: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [str(v) if isinstance(v, RunStatus) else v for v in fields.values()]
        with self._connect() as con:
            cur = con.execute(f"UPDATE runs SET {assignments} WHERE run_id = ?", [*values, run_id])
            if cur.rowcount == 0:
                raise KeyError(f"run '{run_id}' not found in {self.path}")

    def get(self, run_id: str) -> RunRecord | None:
        with self._connect() as con:
            row = con.execute(
                f"SELECT {', '.join(_COLUMNS)} FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        return _record(row) if row is not None else None

    def list(self, *, status: RunStatus | None = None, limit: int = 100) -> list[RunRecord]:
        """Most recent first."""
        query = f"SELECT {', '.join(_COLUMNS)} FROM runs"
        params: list[Any] = []
        if status is not None:
            query += " WHERE status = ?"
            params.append(str(status))
        query += " ORDER BY created_at DESC, run_id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as con:
            rows = con.execute(query, params).fetchall()
        return [_record(r) for r in rows]


def _record(row: tuple[Any, ...]) -> RunRecord:
    data = dict(zip(_COLUMNS, row, strict=True))
    data["status"] = RunStatus(data["status"])
    return RunRecord(**data)
