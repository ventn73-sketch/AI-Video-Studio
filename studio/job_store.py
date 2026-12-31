"""Persistent local job queue for AI Video Studio (stdlib only)."""
from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "output" / "jobs" / "studio_jobs.sqlite3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, idea TEXT NOT NULL, profile TEXT NOT NULL,
        status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        command_json TEXT NOT NULL, log_path TEXT NOT NULL, result_path TEXT,
        error TEXT)""")
    db.commit()
    return db


def recover_interrupted():
    """Mark stale jobs once at launcher startup; never rerun them automatically."""
    with closing(connect()) as db, db:
        db.execute("UPDATE jobs SET status='interrupted',updated_at=? WHERE status='running'", (_now(),))


def create(idea: str, profile: str, command: list[str]) -> dict:
    job_id = uuid.uuid4().hex[:12]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log = ROOT / "output" / "jobs" / f"{stamp}_{job_id}.log"
    item = (job_id, idea, profile, "queued", _now(), _now(), json.dumps(command), str(log), None, None)
    with closing(connect()) as db, db:
        db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)", item)
    return get(job_id)


def update(job_id: str, status: str, result_path: str | None = None, error: str | None = None):
    with closing(connect()) as db, db:
        db.execute("UPDATE jobs SET status=?,updated_at=?,result_path=COALESCE(?,result_path),error=? WHERE id=?",
                   (status, _now(), result_path, error, job_id))


def get(job_id: str) -> dict:
    with closing(connect()) as db, db:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else {}


def list_recent(limit: int = 30) -> list[dict]:
    with closing(connect()) as db, db:
        return [dict(r) for r in db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,))]


def next_queued() -> dict | None:
    with closing(connect()) as db, db:
        row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
    return dict(row) if row else None
