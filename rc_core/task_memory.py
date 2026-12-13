"""Optional restart checkpoints. Never serialize executable checks or filled values."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path


def checkpoint(key, data=None):
    root = os.getenv("RC_HISTORY_DIR")
    if not root:
        return None
    folder = Path(root).expanduser()
    if not folder.is_absolute():
        raise ValueError("Use an absolute RC_HISTORY_DIR")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "tasks.sqlite3")) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, state TEXT NOT NULL)"
        )
        if data is None:
            row = db.execute("SELECT state FROM tasks WHERE id=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None
        db.execute("INSERT OR REPLACE INTO tasks VALUES (?,?)", (key, json.dumps(data)))
