"""Opt-in local history. Only the operator selects the history directory."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path


class SQLiteHistory:
    def __init__(self, root):
        path = Path(root).expanduser()
        if not path.is_absolute():
            raise ValueError("RC_HISTORY_DIR must be absolute")
        self.root = path.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.database = self.root / "runs.sqlite3"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)"
            )

    def folder(self, key):
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Invalid run ID")
        folder = self.root / key
        if folder.is_symlink():
            raise ValueError("Expected a local run directory")
        return folder

    def put(self, data):
        key = data["run_id"]
        snapshot = {k: v for k, v in data.items() if k != "report"}
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO runs VALUES (?,?)", (key, json.dumps(snapshot)))

    def get(self, run_id):
        folder = self.folder(run_id)
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute(
                "SELECT snapshot FROM runs WHERE id=?", (run_id,)
            ).fetchone()
        if not row:
            raise ValueError("Unknown run in this history directory")
        data = json.loads(row[0])
        data["report"] = str(folder / "index.html")
        if data["run_id"] != run_id or not re.fullmatch(
            "[0-9a-f]{64}", data["plan_sha256"]
        ):
            raise ValueError("Invalid history record")
        rows = data.get("results")
        if (
            not isinstance(rows, list)
            or not 1 <= len(rows) <= 30
            or type(data.get("total")) is not int
            or data["total"] != len(rows)
        ):
            raise ValueError("Invalid history count")
        for i, item in enumerate(rows, 1):
            if not isinstance(item, dict):
                raise ValueError("Invalid history row")
            if item.get("kind") in ("cli", "api", "sqlite"):
                if (
                    item.get("image") is not None
                    or item.get("receipt") not in (None, f"{i}.json")
                    or item.get("status") not in ("PASS", "FAIL", "UNVERIFIED")
                    or (
                        item.get("status") == "PASS"
                        and (
                            not item.get("receipt")
                            or not re.fullmatch(
                                "[0-9a-f]{64}", item.get("receipt_sha256") or ""
                            )
                        )
                    )
                ):
                    raise ValueError("Invalid local receipt")
                continue
            if item.get("receipt") is not None:
                raise ValueError("Unexpected receipt")
            if item.get("status") == "PASS" and (
                item.get("image") != f"{i}.png"
                or not re.fullmatch("[0-9a-f]{64}", item.get("image_sha256") or "")
            ):
                raise ValueError("Pass lacks a recorded screenshot or digest")
            if item["image"] not in (None, f"{i}.png") or item["status"] not in (
                "PASS",
                "FAIL",
                "UNVERIFIED",
            ):
                raise ValueError("Invalid history row")
        return data

    def recent(self, limit):
        with closing(sqlite3.connect(self.database)) as db:
            return [
                row[0]
                for row in db.execute(
                    "SELECT id FROM runs ORDER BY rowid DESC LIMIT ?", (limit,)
                )
            ]
