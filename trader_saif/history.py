"""SQLite duplicate guard. No signal history is stored or shown to users."""
import sqlite3
from datetime import datetime, timezone

from .config import settings

_ready: set[str] = set()


def init_db(db_path: str | None = None) -> str:
    path = db_path or settings.db_path
    if path not in _ready:
        with sqlite3.connect(path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS dispatched_events (
                event_key TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            )""")
            # keep the guard table small
            db.execute("DELETE FROM dispatched_events WHERE created_at < datetime('now', '-3 days')")
        _ready.add(path)
    return path


def claim_event(event_key: str, db_path: str | None = None) -> bool:
    """Atomically claim a signal/result event. True only the first time a key is seen."""
    path = init_db(db_path)
    with sqlite3.connect(path) as db:
        cur = db.execute(
            "INSERT OR IGNORE INTO dispatched_events(event_key, created_at) VALUES(?, ?)",
            (event_key, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
        )
        return cur.rowcount > 0
