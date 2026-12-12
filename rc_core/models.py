"""Plan validation and canonical identity. No browser or transport dependencies."""

import hashlib
import json
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Step(Strict):
    action: Literal[
        "click",
        "fill",
        "visible",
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
            self.action in {"click", "fill", "text", "visible", "json"}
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


class Check(Strict):
    requirement: str = Field(min_length=1, max_length=500)
    width: int = Field(default=1280, ge=320, le=2400)
    steps: list[Step] = Field(default_factory=list, max_length=20)

    @property
    def has_assertion(self):
        return bool(self.steps) and self.steps[-1].action not in ("click", "fill")


class Plan(Strict):
    url: str
    checks: list[Check] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def local(self):
        u = urlsplit(self.url)
        if (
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
        return self


def verify_requirements(plan: Plan) -> dict:
    """Validate a checklist without executing the page. Identify missing assertions."""
    gaps = [i for i, c in enumerate(plan.checks, 1) if not c.has_assertion]
    return dict(
        plan_sha256=hashlib.sha256(plan.model_dump_json().encode()).hexdigest(),
        requirements=[c.requirement for c in plan.checks],
        unverified=gaps,
    )
