"""Run one requirement in a fresh browser context."""

import json
import time
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as BrowserTimeout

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
                case "visible" | "hidden":
                    target.wait_for(state=step.action)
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
    if not check.has_assertion:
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
