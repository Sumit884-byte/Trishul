from __future__ import annotations

from pathlib import Path
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from .schemas import FixSession


class SessionStore:
    def __init__(self, path: Path | None = None):
        if path is not None:
            self.path = path
        elif os.environ.get("VERCEL"):
            self.path = Path(tempfile.gettempdir()) / "trishul" / "sessions.db"
        else:
            self.path = Path(".trishul") / "sessions.db"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self.path) as db:
                db.execute("CREATE TABLE IF NOT EXISTS fix_sessions (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        except OSError:
            self.path = Path(tempfile.gettempdir()) / "trishul" / "sessions.db"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self.path) as db:
                db.execute("CREATE TABLE IF NOT EXISTS fix_sessions (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")

    def save(self, session: FixSession) -> FixSession:
        session.updated_at = _now()
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO fix_sessions(id, payload) VALUES (?, ?)", (session.session_id, session.model_dump_json()))
        return session

    def get(self, session_id: str) -> FixSession | None:
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT payload FROM fix_sessions WHERE id = ?", (session_id,)).fetchone()
        return FixSession.model_validate_json(row[0]) if row else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
