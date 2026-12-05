"""Translation jobs: a SQLite table plus one folder of files per job (<data>/jobs/<id>/).

The store sits behind a small interface (create, get, claim_next, update, requeue_running, expired, delete,
purge_orphans) so a Redis or Postgres store can replace it when the service goes online.
"""

from __future__ import annotations

import json
import secrets
import shutil
import sqlite3
import threading
import time
from dataclasses import dataclass, fields
from pathlib import Path

_COLUMNS = """
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    phase TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL,
    target TEXT NOT NULL,
    profile TEXT NOT NULL,
    filename TEXT NOT NULL,
    ext TEXT NOT NULL,
    error TEXT,
    qa TEXT,
    created REAL NOT NULL,
    started REAL,
    finished REAL
"""


@dataclass
class Job:
    id: str
    status: str  # queued | running | done | failed
    phase: str
    done: int
    total: int
    source: str
    target: str
    profile: str
    filename: str  # the uploaded name, for display only; never used in a path
    ext: str  # .docx | .pdf
    error: str | None
    qa: dict | None
    created: float
    started: float | None
    finished: float | None


_NAMES = [f.name for f in fields(Job)]


class JobStore:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        (self.data_dir / "jobs").mkdir(parents=True, exist_ok=True)
        self._db = self.data_dir / "jobs.sqlite"
        self._lock = threading.Lock()
        with self._connect() as c:
            c.execute(f"CREATE TABLE IF NOT EXISTS jobs ({_COLUMNS})")

    def _connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self._db, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def _job(self, row: sqlite3.Row) -> Job:
        d = dict(row)
        d["qa"] = json.loads(d["qa"]) if d["qa"] else None
        return Job(**{k: d[k] for k in _NAMES})

    def job_dir(self, job_id: str) -> Path:
        return self.data_dir / "jobs" / job_id

    def create(self, filename: str, ext: str, source: str, target: str, profile: str, data: bytes,
               glossary: bytes | None = None) -> Job:
        job_id = secrets.token_urlsafe(16)
        folder = self.job_dir(job_id)
        folder.mkdir(parents=True)
        (folder / f"input{ext}").write_bytes(data)
        if glossary is not None:
            (folder / "glossary.csv").write_bytes(glossary)
        with self._lock, self._connect() as c:
            c.execute(
                "INSERT INTO jobs (id, status, source, target, profile, filename, ext, created) "
                "VALUES (?, 'queued', ?, ?, ?, ?, ?, ?)",
                (job_id, source, target, profile, filename, ext, time.time()),
            )
        return self.get(job_id)

    def get(self, job_id: str) -> Job | None:
        with self._connect() as c:
            row = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job(row) if row else None

    def claim_next(self) -> Job | None:
        with self._lock, self._connect() as c:
            row = c.execute("SELECT id FROM jobs WHERE status = 'queued' ORDER BY created, rowid LIMIT 1").fetchone()
            if row is None:
                return None
            c.execute("UPDATE jobs SET status = 'running', started = ?, phase = '', done = 0, total = 0 WHERE id = ?",
                      (time.time(), row["id"]))
        return self.get(row["id"])

    def update(self, job_id: str, **values) -> None:
        bad = set(values) - set(_NAMES) or ({"id"} & set(values))
        if bad:
            raise ValueError(f"unknown job fields: {sorted(bad)}")
        if "qa" in values and values["qa"] is not None:
            values["qa"] = json.dumps(values["qa"], ensure_ascii=False)
        cols = ", ".join(f"{k} = ?" for k in values)
        with self._lock, self._connect() as c:
            c.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*values.values(), job_id))

    def requeue_running(self) -> int:
        """Jobs a stopped server left running start again from the beginning."""
        with self._lock, self._connect() as c:
            return c.execute("UPDATE jobs SET status = 'queued', phase = '', done = 0, total = 0 "
                             "WHERE status = 'running'").rowcount

    def expired(self, now: float, retention_hours: float) -> list[str]:
        cutoff = now - retention_hours * 3600
        with self._connect() as c:
            rows = c.execute("SELECT id FROM jobs WHERE finished IS NOT NULL AND finished < ? ORDER BY finished",
                             (cutoff,)).fetchall()
        return [r["id"] for r in rows]

    @staticmethod
    def expires_at(job: Job, retention_hours: float) -> float | None:
        return job.finished + retention_hours * 3600 if job.finished is not None else None

    def delete(self, job_id: str) -> None:
        with self._lock, self._connect() as c:
            c.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        shutil.rmtree(self.job_dir(job_id), ignore_errors=True)

    def purge_orphans(self) -> int:
        with self._connect() as c:
            known = {r["id"] for r in c.execute("SELECT id FROM jobs").fetchall()}
        n = 0
        for folder in (self.data_dir / "jobs").iterdir():
            if folder.is_dir() and folder.name not in known:
                shutil.rmtree(folder, ignore_errors=True)
                n += 1
        return n
