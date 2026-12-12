"""RealityCheck 1.0 • local acceptance tests for Claude Code and Codex."""

import argparse
import asyncio
import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from mcp.server.fastmcp import FastMCP
from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import sync_playwright
from pydantic import BaseModel, ConfigDict, Field, model_validator

from dashboard import compare, report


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


A11Y = """() => {
 const missing = document.querySelectorAll('img:not([alt])').length
 const controls = [...document.querySelectorAll('button,input:not([type=hidden])')]
 const unnamed = controls.filter(el => el.getClientRects().length &&
   !(el.innerText?.trim() || el.getAttribute('aria-label')?.trim() ||
     el.getAttribute('aria-labelledby') || el.labels?.length ||
     (['submit','button','reset'].includes(el.type) && el.value))).length
 return missing + unnamed
}"""


def exercise(page, steps, metrics, response):
    for i, step in enumerate(steps, 1):
        target = (
            page.locator(step.selector)
            if step.selector and step.action != "json"
            else None
        )
        try:
            match step.action:
                case "click":
                    target.click()
                case "fill":
                    target.fill(step.value)
                case "visible":
                    target.wait_for(state="visible")
                case "text":
                    target.wait_for(state="visible")
                    until = time.monotonic() + 2
                    while target.inner_text().strip() != step.value:
                        if time.monotonic() >= until:
                            return "FAIL", f"Step {i}: visible text did not match"
                        page.wait_for_timeout(80)
                case "json":
                    if "json" not in response.headers.get("content-type", "").lower():
                        return "FAIL", "Expected a JSON response"
                    obj = response.json()
                    expected = json.loads(step.value)
                    if (
                        not isinstance(obj, dict)
                        or step.selector not in obj
                        or type(obj[step.selector]) is not type(expected)
                        or obj[step.selector] != expected
                    ):
                        return "FAIL", "Missing field or unexpected JSON value or type"
                case "no_errors":
                    if metrics["errors"]:
                        return "FAIL", "Console or uncaught errors observed"
                case "a11y":
                    count = page.evaluate(A11Y)
                    if count:
                        return (
                            "FAIL",
                            f"{count} potential missing labels or image alternatives",
                        )
                case "load_ms":
                    if metrics["load_ms"] > int(step.value):
                        return "FAIL", f"Load exceeded {step.value} ms"
                case "fits":
                    page.evaluate("() => document.fonts.ready.then(() => true)")
                    excess = page.evaluate(
                        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                    )
                    if excess > 0:
                        return "FAIL", f"Step {i}: horizontal overflow by {excess}px"
        except BrowserTimeout:
            return "FAIL", f"Step {i}: {step.action} timed out"
    return "PASS", f"{len(steps)} steps completed"


def single(browser, url, check, shot, metrics):
    if not check.steps or check.steps[-1].action in ("click", "fill"):
        return "UNVERIFIED", "Missing final assertion"
    origin = urlsplit(url).netloc
    ctx = browser.new_context(
        viewport={"width": check.width, "height": 800},
        service_workers="block",
        accept_downloads=False,
    )
    try:

        def route(r):
            u = urlsplit(r.request.url)
            if u.scheme == "http" and u.netloc == origin:
                r.continue_()
            else:
                metrics["blocked"] += 1
                r.abort()

        ctx.route("**/*", route)
        ctx.route_web_socket("**/*", lambda ws: ws.close())
        page = ctx.new_page()
        page.set_default_timeout(3000)

        def error(*args):
            metrics["errors"] += 1

        page.on("console", lambda msg: error() if msg.type == "error" else None)
        page.on("pageerror", error)
        start = time.monotonic()
        response = page.goto(url, timeout=8000)
        if not response or not response.ok:
            return "UNVERIFIED", "Page unavailable"
        metrics["load_ms"] = round((time.monotonic() - start) * 1000, 1)
        result = exercise(page, check.steps, metrics, response)
        page.screenshot(path=str(shot), animations="disabled")
        if result[0] == "PASS" and metrics["blocked"]:
            return "UNVERIFIED", "Blocked cross-origin resources may affect the result"
        return result
    finally:
        ctx.close()


RUNS = {}
LOCK = Lock()


def remember(data):
    with LOCK:
        if len(RUNS) >= 50:
            RUNS.pop(next(iter(RUNS)))
        RUNS[data["run_id"]] = data
    return data


def get_verification_status(run_id: str) -> dict:
    """Fetch the recorded result for one of the last 50 runs in this process."""
    with LOCK:
        if run_id not in RUNS:
            raise ValueError("Run unavailable. Check the MCP session or rerun.")
        return RUNS[run_id]


def verify_requirements(plan: Plan) -> dict:
    """Validate a checklist without executing the page. Identify missing assertions."""
    gaps = [
        i
        for i, c in enumerate(plan.checks, 1)
        if not c.steps or c.steps[-1].action in ("click", "fill")
    ]
    return dict(
        plan_sha256=hashlib.sha256(plan.model_dump_json().encode()).hexdigest(),
        requirements=[c.requirement for c in plan.checks],
        unverified=gaps,
    )


def verify(plan: Plan):
    """Run a reviewed plan on a trusted local test app. Returns fresh evidence paths."""
    folder = Path(tempfile.mkdtemp(prefix="realitycheck-"))
    digest = verify_requirements(plan)["plan_sha256"]
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("RC_CHROMIUM"))
            for i, c in enumerate(plan.checks):
                metrics = dict(load_ms=None, errors=0, blocked=0)
                shot = folder / f"{i + 1}.png"
                try:
                    status, detail = single(browser, plan.url, c, shot, metrics)
                except Exception as exc:
                    status, detail = (
                        "UNVERIFIED",
                        f"{type(exc).__name__}: check URL, selector and browser",
                    )
                rows.append(
                    dict(
                        requirement=c.requirement,
                        width=c.width,
                        status=status,
                        detail=detail,
                        metrics=metrics,
                        image=shot.name if shot.exists() else None,
                    )
                )
            browser.close()
    except Exception as exc:
        for c in plan.checks[len(rows) :]:
            rows.append(
                dict(
                    requirement=c.requirement,
                    width=c.width,
                    status="UNVERIFIED",
                    detail=f"{type(exc).__name__}: check Chromium installation",
                    metrics={},
                    image=None,
                )
            )
    return remember(report(folder, rows, digest, uuid4().hex, started))


def capture_screenshot(run_id: str, check_number: int) -> dict:
    """Locate the screenshot captured by a run, indexed from one. Never reshoot."""
    data = get_verification_status(run_id)
    if not 1 <= check_number <= data["total"]:
        raise ValueError("Invalid check number")
    name = data["results"][check_number - 1]["image"]
    path = Path(data["report"]).with_name(name) if name else None
    if not path or not path.is_file():
        raise ValueError("No screenshot available")
    return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def compare_runs(before: str, after: str) -> dict:
    """Compare identical plans and generate a visual HTML review."""
    return compare(get_verification_status(before), get_verification_status(after))


def collect_console_errors(run_id: str) -> dict:
    """Get error counts without exposing private console text."""
    return {
        "counts": [
            r["metrics"].get("errors")
            for r in get_verification_status(run_id)["results"]
        ]
    }


def generate_report(run_id: str) -> dict:
    """Regenerate the local report for an existing observation."""
    d = get_verification_status(run_id)
    folder = Path(d["report"]).parent
    if not folder.is_dir() or any(
        r["image"] and not (folder / r["image"]).is_file() for r in d["results"]
    ):
        raise ValueError("Evidence expired; run the plan again")
    return report(folder, d["results"], d["plan_sha256"], run_id, d["started"])


def dependency_status() -> dict:
    """Check the local runtime and test a Chromium launch."""
    import platform

    state = dict(
        python=platform.python_version(),
        packages={n: version(n) for n in ("mcp", "playwright", "pillow")},
    )
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=os.getenv("RC_CHROMIUM"))
            state["chromium"] = b.version
            b.close()
    except Exception:
        state["chromium"] = "unavailable"
    return state


def check_responsive(url: str, widths: list[int] | None = None) -> dict:
    """Check document overflow across up to twelve viewport widths."""
    if widths is None:
        widths = [390, 768, 1280]
    if not 1 <= len(widths) <= 12:
        raise ValueError("Use 1–12 widths")
    return verify(
        Plan(
            url=url,
            checks=[
                Check(
                    requirement="Horizontal fit", width=w, steps=[Step(action="fits")]
                )
                for w in widths
            ],
        )
    )


def measure_performance(url: str) -> dict:
    """Return three local navigation samples and a median when all are available."""
    from statistics import median

    data = verify(
        Plan(
            url=url,
            checks=[
                Check(
                    requirement=f"Navigation {i}",
                    steps=[Step(action="visible", selector="body")],
                )
                for i in range(1, 4)
            ],
        )
    )
    samples = [r["metrics"].get("load_ms") for r in data["results"]]
    return dict(
        run_id=data["run_id"],
        samples_ms=samples,
        median_ms=median(samples) if data["verified"] else None,
        blocked=[r["metrics"].get("blocked") for r in data["results"]],
    )


def serve():
    import functools

    server = FastMCP("realitycheck")

    def register(fn):
        @functools.wraps(fn)
        async def run(*args, **kwargs):
            return await asyncio.to_thread(fn, *args, **kwargs)

        server.tool()(run)

    for fn in (
        verify,
        verify_requirements,
        check_responsive,
        measure_performance,
        dependency_status,
        capture_screenshot,
        compare_runs,
        collect_console_errors,
        generate_report,
        get_verification_status,
    ):
        register(fn)
    server.run(transport="stdio")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", nargs="?", type=Path)
    args = parser.parse_args()
    if args.plan:
        result = verify(Plan.model_validate_json(args.plan.read_bytes()))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        raise SystemExit(0 if result["verified"] else 1)
    serve()
