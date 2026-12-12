"""RealityCheck 0.1 • local acceptance tests for Claude Code and Codex."""
import argparse
import hashlib
import html
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from playwright.sync_api import sync_playwright, TimeoutError as BrowserTimeout
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Step(Strict):
    action: Literal["click", "fill", "visible", "text", "fits"]
    selector: str = ""
    value: str = ""

    @model_validator(mode="after")
    def complete(self):
        if self.action != "fits" and not self.selector:
            raise ValueError("Missing selector")
        if self.action in ("fill", "text") and not self.value:
            raise ValueError("Missing value")
        if self.action == "fits" and self.selector:
            raise ValueError("fits checks the whole page")
        if self.action not in ("fill", "text") and self.value:
            raise ValueError("Unexpected value")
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
        if (u.scheme != "http" or u.hostname not in ("localhost", "127.0.0.1")
                or not u.port or u.netloc != f"{u.hostname}:{u.port}"
                or "\\" in self.url or u.query or u.fragment):
            raise ValueError("Use http://127.0.0.1:PORT/path without credentials or query")
        keys = [(c.requirement, c.width) for c in self.checks]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate requirement and width")
        return self


def exercise(page, steps):
    for i, step in enumerate(steps, 1):
        target = page.locator(step.selector) if step.selector else None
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
                case "fits":
                    page.evaluate("() => document.fonts.ready.then(() => true)")
                    excess = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    if excess > 0:
                        return "FAIL", f"Step {i}: horizontal overflow by {excess}px"
        except BrowserTimeout:
            return "FAIL", f"Step {i}: {step.action} timed out"
    return "PASS", f"{len(steps)} steps completed"


def single(browser, url, check, shot):
    if not check.steps or check.steps[-1].action in ("click", "fill"):
        return "UNVERIFIED", "Missing final assertion"
    origin = urlsplit(url).netloc
    ctx = browser.new_context(viewport={"width": check.width, "height": 800},
                              service_workers="block", accept_downloads=False)
    try:
        def route(r):
            u = urlsplit(r.request.url)
            if u.scheme == "http" and u.netloc == origin:
                r.continue_()
            else:
                r.abort()
        ctx.route("**/*", route)
        ctx.route_web_socket("**/*", lambda ws: ws.close())
        page = ctx.new_page()
        page.set_default_timeout(3000)
        response = page.goto(url, timeout=8000)
        if not response or not response.ok:
            return "UNVERIFIED", "Page unavailable"
        result = exercise(page, check.steps)
        page.screenshot(path=str(shot), animations="disabled")
        return result
    finally:
        ctx.close()


def report(folder, rows, digest):
    passed = sum(r["status"] == "PASS" for r in rows)
    data = dict(verified=passed == len(rows), passed=passed, total=len(rows),
                plan_sha256=digest, results=rows, report=str(folder / "index.html"))
    (folder / "results.json").write_text(json.dumps(data, indent=2), encoding="utf8")
    body = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>RealityCheck • Evidence</title><style>
body{background:#10151f;color:#f3f6ff;font:16px system-ui;margin:6% auto;width:min(92%,880px)}
small,p{color:#acbbd3}section{background:#192233;border-radius:16px;padding:22px;margin:14px 0}
b{font: bold 14px monospace;color:#ffd27e}.PASS{color:#5be6ad}.FAIL{color:#ff858e}
img{max-width:100%;margin-top:18px}summary{cursor:pointer}h1{font-size:40px}small{overflow-wrap:anywhere}
</style><small>REALITYCHECK / LOCAL EVIDENCE</small>"""
    body += f"<h1>{passed} of {len(rows)} verified</h1>"
    for row in rows:
        status = row["status"]
        body += f'<section><b class="{status}">{status}</b> · {row["width"]} px'
        body += f'<h3>{html.escape(row["requirement"])}</h3><p>{html.escape(row["detail"])}</p>'
        if row["image"]:
            body += f'<details><summary>View screenshot</summary><img alt="Observed page" src="{row["image"]}"></details>'
        body += "</section>"
    (folder / "index.html").write_text(body + f"<small>Plan SHA256 · {digest}</small>", encoding="utf8")
    return data


def verify(plan: Plan):
    """Run a reviewed plan on a trusted local test app. Returns fresh evidence paths."""
    folder = Path(tempfile.mkdtemp(prefix="realitycheck-"))
    digest = hashlib.sha256(plan.model_dump_json().encode()).hexdigest()
    rows = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("RC_CHROMIUM"))
            for i, c in enumerate(plan.checks):
                shot = folder / f"{i+1}.png"
                try:
                    status, detail = single(browser, plan.url, c, shot)
                except Exception as exc:
                    status, detail = "UNVERIFIED", f"{type(exc).__name__}: check URL, selector and browser"
                rows.append(dict(requirement=c.requirement, width=c.width, status=status,
                                 detail=detail, image=shot.name if shot.exists() else None))
            browser.close()
    except Exception as exc:
        for c in plan.checks[len(rows):]:
            rows.append(dict(requirement=c.requirement, width=c.width, status="UNVERIFIED",
                             detail=f"{type(exc).__name__}: check Chromium installation", image=None))
    return report(folder, rows, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", nargs="?", type=Path)
    args = parser.parse_args()
    if args.plan:
        result = verify(Plan.model_validate_json(args.plan.read_bytes()))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        raise SystemExit(0 if result["verified"] else 1)
    server = FastMCP("realitycheck")
    import asyncio

    @server.tool(name="verify")
    async def run_plan(plan: Plan) -> dict:
        """Check a trusted local test app and return evidence per requirement."""
        return await asyncio.to_thread(verify, plan)

    server.run(transport="stdio")
