"""Local evidence index. Verify stored images before reusing them."""

import hashlib
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from threading import Lock

from .dashboard import compare, report
from .history import SQLiteHistory
from .stages import summarize


class RunStore:
    def __init__(self, limit=50):
        if limit < 1:
            raise ValueError("limit must be positive")
        self.limit = limit
        self._runs = {}
        self._lock = Lock()

    def put(self, data):
        with self._lock:
            if len(self._runs) >= self.limit:
                self._runs.pop(next(iter(self._runs)))
            self._runs[data["run_id"]] = deepcopy(data)

    def get(self, run_id):
        with self._lock:
            if run_id not in self._runs:
                raise ValueError("Run unavailable. Check the MCP session or rerun.")
            return deepcopy(self._runs[run_id])

    def recent(self, limit):
        with self._lock:
            return list(reversed(self._runs))[:limit]


def configured_store():
    root = os.getenv("RC_HISTORY_DIR")
    return SQLiteHistory(root) if root else RunStore()


_store = configured_store()


def new_folder(run_id):
    if isinstance(_store, SQLiteHistory):
        folder = _store.folder(run_id)
        folder.mkdir(mode=0o700)
        return folder
    return Path(tempfile.mkdtemp(prefix="realitycheck-"))


def list_runs(limit: int = 10) -> dict:
    """List newest recorded snapshots. Use get_verification_status to recheck evidence."""
    if not 1 <= limit <= 50:
        raise ValueError("Choose a limit from 1 to 50")
    rows = []
    for key in _store.recent(limit):
        data = _store.get(key)
        rows.append(
            {
                k: data[k]
                for k in ("run_id", "started", "plan_sha256", "total", "report")
            }
        )
    return {
        "storage": "sqlite" if isinstance(_store, SQLiteHistory) else "memory",
        "runs": rows,
    }


def checksum(path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def record(folder, rows, digest, run_id, started):
    for row in rows:
        name = row["image"]
        row["image_sha256"] = checksum(folder / name) if name else None
        if row.get("receipt"):
            row["receipt_sha256"] = checksum(folder / row["receipt"])
        if row["status"] == "PASS" and not (
            row["image_sha256"] or row.get("receipt_sha256")
        ):
            row.update(status="UNVERIFIED", detail="No evidence recorded")
    data = report(folder, rows, digest, run_id, started)
    _store.put(data)
    return data


def get_verification_status(run_id: str) -> dict:
    """Return a fresh integrity check of a recorded run, without retesting the app."""
    data = _store.get(run_id)
    folder = Path(data["report"]).parent
    invalid = []
    for index, row in enumerate(data["results"], 1):
        name = row.get("receipt") or row["image"]
        expected = row.get("receipt_sha256") or row["image_sha256"]
        if name and (not expected or checksum(folder / name) != expected):
            invalid.append(index)
            row.update(
                status="UNVERIFIED",
                detail="Evidence missing or changed. Rerun this plan.",
            )
    data["invalid_evidence"] = invalid
    data["passed"] = sum(row["status"] == "PASS" for row in data["results"])
    data["verified"] = data["passed"] == data["total"]
    return summarize(data)


def _intact(run_id):
    data = get_verification_status(run_id)
    if data["invalid_evidence"] or not Path(data["report"]).parent.is_dir():
        raise ValueError("Evidence missing or changed. Rerun this plan.")
    return data


def capture_screenshot(run_id: str, check_number: int) -> dict:
    """Locate a recorded screenshot and verify its original checksum. One-based."""
    data = get_verification_status(run_id)
    if not 1 <= check_number <= data["total"]:
        raise ValueError("Invalid check number")
    row = data["results"][check_number - 1]
    if check_number in data["invalid_evidence"] or not row["image"]:
        raise ValueError("No intact screenshot available")
    return dict(
        path=str(Path(data["report"]).with_name(row["image"])),
        sha256=row["image_sha256"],
    )


def compare_runs(before: str, after: str) -> dict:
    """Compare distinct intact runs of the same plan."""
    if before == after:
        raise ValueError("Select two distinct runs")
    return compare(_intact(before), _intact(after))


def collect_console_errors(run_id: str) -> dict:
    """Return recorded counts without exposing private console text."""
    return {
        "counts": [r["metrics"].get("errors") for r in _store.get(run_id)["results"]]
    }


def generate_report(run_id: str) -> dict:
    """Regenerate a report only if the original images are intact."""
    d = _intact(run_id)
    return report(
        Path(d["report"]).parent, d["results"], d["plan_sha256"], run_id, d["started"]
    )
