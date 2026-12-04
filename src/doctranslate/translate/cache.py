"""Translation memory: a SQLite key-value store of finished translations."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path


def make_key(model: str, src: str, tgt: str, profile: str, glossary_fp: str, text: str) -> str:
    h = hashlib.sha256()
    for part in (model, src, tgt, profile, glossary_fp, text):
        h.update(part.encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()


class TranslationCache:
    """Used from the engine's coordinating thread only."""

    def __init__(self, path: Path | str):
        self._conn = sqlite3.connect(str(path))
        self._conn.execute("CREATE TABLE IF NOT EXISTS tm (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self._conn.commit()

    def get(self, key: str) -> str | None:
        row = self._conn.execute("SELECT value FROM tm WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def put(self, key: str, value: str) -> None:
        self._conn.execute("INSERT OR REPLACE INTO tm (key, value) VALUES (?, ?)", (key, value))
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
