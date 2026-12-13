"""Plan validation and canonical identity. No browser or transport dependencies."""

import hashlib
import json
import os
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .local import Api, Command, Database
from .matching import mismatch


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Step(Strict):
    action: Literal[
        "click",
        "fill",
        "visible",
        "hidden",
        "text",
        "fits",
        "json",
        "load_ms",
        "a11y",
        "no_errors",
    ]
    selector: str = ""
    value: str = ""

    @model_validator(mode="after")
    def complete(self):
        if bool(self.selector) != (
            self.action in {"click", "fill", "text", "visible", "hidden", "json"}
        ):
            raise ValueError("Check the selector for this action")
        if bool(self.value) != (self.action in {"fill", "text", "load_ms", "json"}):
            raise ValueError("Check the value for this action")
        if self.action == "load_ms" and not 0 < int(self.value) <= 60000:
            raise ValueError("Supply a 1–60000 ms budget")
        if self.action == "json":
            if isinstance(json.loads(self.value), (list, dict)):
                raise ValueError("Use a scalar JSON value")
        return self


class Target(Strict):
    requirement: str = Field(min_length=1, max_length=500)
    width: int = Field(default=1280, ge=320, le=2400)

    @property
    def key(self):
        return (self.requirement, self.width)


class Check(Target):
    local: Api | Database | Command | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def one_kind(self):
        if self.local and (self.steps or self.width != 1280):
            raise ValueError("Local checks cannot have browser steps or custom widths")
        return self

    steps: list[Step] = Field(default_factory=list, max_length=20)

    def fixture_digest(self):
        if isinstance(self.local, (Database, Command)):
            return hashlib.sha256(os.getenv("RC_FIXTURES", "").encode()).hexdigest()
        return ""

    def assertion_digest(self):
        payload = self.model_dump_json(exclude_none=True) + self.fixture_digest()
        return hashlib.sha256(payload.encode()).hexdigest()

    @property
    def has_assertion(self):
        return (
            self.local is not None
            or bool(self.steps)
            and self.steps[-1].action not in ("click", "fill")
        )


class Plan(Strict):
    url: str
    checks: list[Check] = Field(min_length=1, max_length=30)

    expected: list[Target] | None = Field(default=None, min_length=1, max_length=30)

    @model_validator(mode="after")
    def local(self):
        u = urlsplit(self.url)
        if self.url == "local":
            if any(c.steps or isinstance(c.local, Api) for c in self.checks):
                raise ValueError("Browser and API checks require a local HTTP URL")
        elif (
            u.scheme != "http"
            or u.hostname not in ("localhost", "127.0.0.1")
            or not u.port
            or u.netloc != f"{u.hostname}:{u.port}"
            or "\\" in self.url
            or u.query
            or u.fragment
        ):
            raise ValueError(
                "Use http://127.0.0.1:PORT/path without credentials or query"
            )
        for c in self.checks:
            if any(x.action == "json" for x in c.steps) and len(c.steps) != 1:
                raise ValueError("Use JSON as a standalone check")
        keys = [(c.requirement, c.width) for c in self.checks]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate requirement and width")
        if self.expected:
            required = {t.key for t in self.expected}
            if len(required) != len(self.expected):
                raise ValueError("Duplicate expected requirement and width")
            if set(keys) - required:
                raise ValueError(
                    "Every check must match an expected requirement and width"
                )
        return self

    def checklist(self):
        """Use the reviewed order and distinguish omissions from manual rows."""
        actual = {c.key: c for c in self.checks}
        return [
            (actual.get(t.key) or Check(**t.model_dump()), t.key not in actual)
            for t in self.expected or self.checks
        ]

    def digest(self):
        serialized = self.model_dump_json(exclude_none=True) + "".join(
            c.fixture_digest() for c in self.checks
        )
        return hashlib.sha256(serialized.encode()).hexdigest()


def verify_requirements(plan: Plan) -> dict:
    """Validate a checklist without executing the page. Identify missing assertions."""
    rows = plan.checklist()
    gaps = {
        i: reason
        for i, (c, _) in enumerate(rows, 1)
        if (reason := mismatch(c.requirement, c))
    }
    return dict(
        plan_sha256=plan.digest(),
        requirements=[c.requirement for c, _ in rows],
        widths=[c.width for c, _ in rows],
        missing=[i for i, (_, missing) in enumerate(rows, 1) if missing],
        quality_gaps={str(k): v for k, v in gaps.items()},
        unverified=[
            i for i, (c, _) in enumerate(rows, 1) if not c.has_assertion or i in gaps
        ],
    )
