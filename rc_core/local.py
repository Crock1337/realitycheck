"""Local assertions. Plans can select a fixture but cannot supply commands or SQL."""

import json
import os
import sqlite3
import subprocess
import time
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryFile
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StrictBool,
    StrictInt,
    StrictStr,
)

Name = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]
Scalar = (
    StrictBool
    | StrictInt
    | StrictStr
    | Annotated[FiniteFloat, Field(strict=True)]
    | None
)


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Api(Spec):
    kind: Literal["api"]
    path: str = Field(
        pattern=r"^/[a-zA-Z0-9._~-]+(/[a-zA-Z0-9._~-]+)*/?$|^/$", max_length=512
    )
    status: StrictInt = Field(ge=100, le=599)
    fields: dict[str, Scalar] = Field(default_factory=dict, max_length=32)


class Database(Spec):
    kind: Literal["sqlite"]
    fixture: Name
    table: Name
    count: StrictInt = Field(ge=0)
    where: dict[Name, Scalar] = Field(default_factory=dict, max_length=16)


class Command(Spec):
    kind: Literal["cli"]
    fixture: Name
    exit_code: StrictInt = Field(ge=0, le=255)
    stdout: str | None = Field(default=None, max_length=65536)


def fixture(group, name):
    return json.loads(os.environ.get("RC_FIXTURES", "{}"))[group][name]


def api(url, spec):
    # Always connect to numeric loopback. No redirects, proxy settings or cookies.
    with closing(HTTPConnection("127.0.0.1", urlsplit(url).port, timeout=4)) as conn:
        conn.request("GET", spec.path)
        with conn.getresponse() as response:
            metrics = dict(http_status=response.status)
            if response.status != spec.status:
                return False, metrics
            if not spec.fields:
                return True, metrics
            body = response.read(1048577)
            if len(body) > 1048576:
                raise ValueError("Response too large")
            try:
                data = json.loads(body)
            except (UnicodeError, ValueError):
                return False, metrics
            for path, want in spec.fields.items():
                value = data
                for key in path.split("."):
                    if not isinstance(value, dict) or key not in value:
                        return False, metrics
                    value = value[key]
                if type(value) is not type(want) or value != want:
                    return False, metrics
            return True, metrics


def database(spec):
    path = Path(fixture("databases", spec.fixture))
    deadline = time.monotonic() + 4
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        columns = {
            r[1]
            for r in db.execute("SELECT * FROM pragma_table_info(?)", (spec.table,))
        }
        if not columns or not set(spec.where) <= columns:
            raise ValueError("Unknown table or column")
        sql = f'SELECT COUNT(*) FROM "{spec.table}"'
        if spec.where:
            sql += " WHERE " + " AND ".join(f'"{key}" IS ?' for key in spec.where)
        count = db.execute(sql, tuple(spec.where.values())).fetchone()[0]
        return count == spec.count, dict(row_count=count)


def command(spec):
    argv = fixture("commands", spec.fixture)
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(x, str) for x in argv)
        or not Path(argv[0]).is_absolute()
    ):
        raise ValueError("Expected fixed argv with absolute executable")
    with TemporaryFile() as output:
        result = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.DEVNULL,
            timeout=10,
            env={
                k: os.environ[k]
                for k in ("PATH", "LANG", "SYSTEMROOT")
                if k in os.environ
            },
        )
        metrics = dict(exit_code=result.returncode)
        if spec.stdout is not None:
            output.seek(0)
            raw = output.read(65537)
            if len(raw) > 65536:
                raise ValueError("Output too large")
            metrics["stdout_matches"] = (
                raw.decode().removesuffix("\n").removesuffix("\r") == spec.stdout
            )
        return result.returncode == spec.exit_code and metrics.get(
            "stdout_matches", True
        ), metrics


def execute(url, spec):
    if isinstance(spec, Api):
        return api(url, spec)
    if isinstance(spec, Database):
        return database(spec)
    return command(spec)
