"""Execute plans and record runs independently of the calling client."""

import os
from datetime import datetime, timezone
from importlib.metadata import version
from uuid import uuid4

from playwright.sync_api import sync_playwright

from .browser import single
from .evidence import new_folder, record
from .models import Check, Plan, Step


def verify(plan: Plan, expected_sha256: str | None = None):
    """Run a reviewed plan on a trusted local test app. Returns fresh evidence paths."""
    digest = plan.digest()
    if expected_sha256 is not None and expected_sha256 != digest:
        raise ValueError("Plan changed since preview. Review all requirements again.")
    return run_checks(plan)


def run_checks(plan, metadata=None):
    checklist = plan.checklist()
    digest = plan.digest()
    run_id = uuid4().hex
    folder = new_folder(run_id)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("RC_CHROMIUM"))
            for i, (c, missing) in enumerate(checklist):
                metrics = dict(load_ms=None, errors=0, blocked=0)
                shot = folder / f"{i + 1}.png"
                try:
                    if missing:
                        status, detail = (
                            "UNVERIFIED",
                            "No check supplied for this requirement and width",
                        )
                        metrics = {}
                    else:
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
        for c, missing in checklist[len(rows) :]:
            rows.append(
                dict(
                    requirement=c.requirement,
                    width=c.width,
                    status="UNVERIFIED",
                    detail="No check supplied for this requirement and width"
                    if missing
                    else f"{type(exc).__name__}: check Chromium installation",
                    metrics={},
                    image=None,
                )
            )
    if metadata:
        for row, meta in zip(rows, metadata, strict=True):
            row.update(meta)
            if meta["omitted"]:
                row.update(status="UNVERIFIED", detail="No check submitted")
    return record(folder, rows, digest, run_id, started)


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
