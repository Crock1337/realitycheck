"""Run a local demo through the actual MCP stdio transport."""

import asyncio
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.sync_api import sync_playwright

from realitycheck import (
    Plan,
    capture_screenshot,
    compare_runs,
    generate_report,
    get_verification_status,
    verify,
    verify_requirements,
)

ROOT = Path(__file__).resolve().parents[1]


class App(BaseHTTPRequestHandler):
    fixed = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/api":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"count":0}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        page = b"""<!doctype html><style>
        body{font:24px system-ui;margin:10%;background:#151e31;color:white}
        button{font:inherit;padding:10px;background:#70edbf;border:0;border-radius:8px}
        </style><h1>Studio / Cart</h1><p>Items: <output>0</output></p>
        <button id="add" onclick="document.querySelector('output').value=1">Add</button>
        <button id="clear">Clear</button><div style="width:500px;height:20px;background:teal"></div>"""
        if self.fixed:
            page = page.replace(b"width:500px", b"width:80%").replace(
                b'id="clear"',
                b'id="clear" onclick="document.querySelector(&quot;output&quot;).value=0"',
            )
        if self.path == "/bad":
            page += b'<img><input><script>console.error("fixture")</script>'
        self.wfile.write(page)


async def demo(url):
    add = [
        {"action": "text", "selector": "output", "value": "0"},
        {"action": "click", "selector": "#add"},
        {"action": "text", "selector": "output", "value": "1"},
    ]
    checks = [
        dict(requirement="Add one item", steps=add),
        dict(
            requirement="Empty the cart",
            steps=add + [{"action": "click", "selector": "#clear"}, add[0]],
        ),
        dict(requirement="Fit on mobile", width=390, steps=[{"action": "fits"}]),
        dict(requirement="Review typography"),
    ]
    server = StdioServerParameters(
        env={
            k: os.environ[k]
            for k in ("RC_CHROMIUM", "PLAYWRIGHT_BROWSERS_PATH")
            if k in os.environ
        },
        command=sys.executable,
        args=[str(ROOT / "realitycheck.py")],
    )
    async with stdio_client(server) as pipes, ClientSession(*pipes) as client:
        await client.initialize()
        tools = {t.name for t in (await client.list_tools()).tools}
        assert tools == set(
            "audit_task begin_prompt task_status analyze_prompt begin_task verify_task list_runs verify get_verification_status compare_runs capture_screenshot generate_report check_responsive measure_performance verify_requirements dependency_status collect_console_errors".split()
        ), tools

        async def call(name, **kwargs):
            response = await client.call_tool(name, kwargs)
            assert not response.isError, response.content
            return json.loads(response.content[0].text)

        backend = await call(
            "verify",
            plan=dict(
                url=url,
                checks=[
                    dict(
                        requirement="API count",
                        local=dict(
                            kind="api", path="/api", status=200, fields={"count": 0}
                        ),
                    )
                ],
            ),
        )
        assert backend["verified"] and backend["results"][0]["receipt"] == "1.json"
        auto = await call(
            "analyze_prompt", prompt="Build a website with a cart and checkout"
        )
        assert auto["active"]
        source = "Check CLI and SQLite"
        direct = await call("begin_prompt", url="local", prompt=source)
        assert direct["criteria"] == {"1.1": "Check CLI", "2.1": "SQLite"}
        partial_direct = await call("verify_task", task_id=direct["task_id"], checks=[])
        assert partial_direct["pending"] == ["1.1", "2.1"]
        assert not (
            await call(
                "audit_task", task_id=direct["task_id"], original_prompt="Check CLI"
            )
        )["scope_matches"]
        task = await call(
            "begin_task",
            url=url,
            outline="1. Title\n2. Empty\n3. Add | Count\n4. Clear | Layout\n5. Mobile\n6. Errors",
        )

        def test(key, action, selector="", value=""):
            return dict(
                requirement=key,
                steps=[dict(action=action, selector=selector, value=value)],
            )

        checks20 = [
            test("1.1", "visible", "h1"),
            test("2.1", "text", "output", "0"),
            test("3.1", "visible", "#add"),
            test("4.1", "visible", "#clear"),
        ]
        partial = await call("verify_task", task_id=task["task_id"], checks=checks20)
        restored = await call("task_status", task_id=task["task_id"])
        assert restored["pending"] == partial["pending"]
        compact = await call(
            "verify_task", task_id=task["task_id"], checks=[], compact=True
        )
        assert "results" not in compact and compact["pending"] == partial["pending"]
        audit = await call(
            "audit_task",
            task_id=task["task_id"],
            original_prompt="1. Title\n2. Empty\n3. Add | Count\n4. Clear | Layout\n5. Mobile\n6. Errors",
        )
        assert (
            audit["scope_matches"]
            and audit["coverage_percent"] == 50
            and not audit["verified"]
        )
        assert not partial["verified"]
        assert [s["status"] for s in partial["stages"]] == [
            "DONE",
            "DONE",
            "PARTIAL",
            "PARTIAL",
            "SKIPPED",
            "SKIPPED",
        ], partial
        assert partial["pending"] == ["3.2", "4.2", "5.1", "6.1"]
        print("Six-step run", partial["stages"])
        rest = [
            dict(requirement="3.2", steps=add),
            test("4.2", "fits"),
            dict(test("5.1", "fits"), width=390),
            test("6.1", "no_errors"),
        ]
        failed = await call("verify_task", task_id=task["task_id"], checks=rest)
        assert failed["pending"] == ["5.1"], failed["results"]
        assert failed["stages"][4]["status"] == "FAILED"
        weakened = await client.call_tool(
            "verify_task",
            {"task_id": task["task_id"], "checks": [test("5.1", "visible", "body")]},
        )
        assert weakened.isError
        App.fixed = True
        try:
            full = await call("verify_task", task_id=task["task_id"], checks=[])
            assert (
                full["verified"]
                and full["completed_steps"] == 6
                and not full["pending"]
            ), [row for row in full["results"] if row["status"] != "PASS"]
        finally:
            App.fixed = False
        plan = dict(url=url, checks=checks)
        assert (await call("verify_requirements", plan=plan))["unverified"] == [4]
        assert (await call("dependency_status"))["chromium"] != "unavailable"
        result = await client.call_tool(
            "verify", {"plan": dict(url=url, checks=checks)}
        )
        assert not result.isError, result.content
        data = json.loads(result.content[0].text)
        print(data["report"])
        assert [r["status"] for r in data["results"]] == [
            "PASS",
            "FAIL",
            "FAIL",
            "UNVERIFIED",
        ], data
        assert not data["verified"]
        for row in data["results"][:3]:
            assert Path(data["report"]).with_name(row["image"]).stat().st_size > 0
        strict = dict(
            url=url,
            checks=checks[:1],
            expected=[dict(requirement="Add one item"), dict(requirement="Export")],
        )
        preview = await call("verify_requirements", plan=strict)
        assert preview["missing"] == [2]
        guarded = await call(
            "verify", plan=strict, expected_sha256=preview["plan_sha256"]
        )
        assert not guarded["verified"] and guarded["passed"] == 1
        assert guarded["results"][1]["status"] == "UNVERIFIED"
        assert "No check supplied" in Path(guarded["report"]).read_text()
        mismatch = await client.call_tool(
            "verify", {"plan": plan, "expected_sha256": preview["plan_sha256"]}
        )
        assert mismatch.isError
        key = data["run_id"]
        assert (await call("get_verification_status", run_id=key))["passed"] == 1
        assert (await call("generate_report", run_id=key))["report"] == data["report"]
        assert (await call("capture_screenshot", run_id=key, check_number=1))["sha256"]
        assert (await call("collect_console_errors", run_id=key))["counts"][0] == 0
        assert not (await call("check_responsive", url=url, widths=[390]))["verified"]
        assert (await call("measure_performance", url=url))["median_ms"] is not None
        App.fixed = True
        try:
            fixed = await call("verify", plan=plan)
            assert fixed["passed"] == 3, fixed
            comparison = await call("compare_runs", before=key, after=fixed["run_id"])
            assert comparison["changes"][2]["changed_pixels"] > 0
            print(comparison["report"])
            assert (await call("compare_runs", before=fixed["run_id"], after=key))[
                "regressions"
            ] == 2
        finally:
            App.fixed = False
        good = await client.call_tool(
            "verify", {"plan": dict(url=url, checks=checks[:1])}
        )
        assert json.loads(good.content[0].text)["verified"]


class Tests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), App)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def plan(self, *steps, path=""):
        return Plan(
            url=self.url + path,
            checks=[
                dict(requirement=f"Case {i}", steps=[step])
                for i, step in enumerate(steps)
            ],
        )

    def test_json_types(self):
        result = verify(
            self.plan(
                *[
                    dict(action="json", selector="count", value=v)
                    for v in ("0", "false", "1")
                ],
                path="api",
            )
        )
        self.assertEqual(
            [r["status"] for r in result["results"]], ["PASS", "FAIL", "FAIL"]
        )

    def test_diagnostics(self):
        result = verify(
            self.plan(
                dict(action="a11y"),
                dict(action="no_errors"),
                dict(action="load_ms", value="8000"),
                path="bad",
            )
        )
        self.assertEqual(
            [r["status"] for r in result["results"]], ["FAIL", "FAIL", "PASS"]
        )

    def test_no_browser(self):
        with patch.dict(os.environ, RC_CHROMIUM="/missing/chromium"):
            d = verify(self.plan(dict(action="fits")))
        self.assertEqual(d["results"][0]["status"], "UNVERIFIED")
        with self.assertRaises(ValueError):
            capture_screenshot(d["run_id"], 1)

    def test_changed_plan(self):
        a = verify(self.plan(dict(action="click", selector="button")))
        b = verify(self.plan(dict(action="fill", selector="input", value="x")))
        self.assertFalse(a["verified"])
        with self.assertRaises(ValueError):
            compare_runs(a["run_id"], b["run_id"])

    def test_unknown_run(self):
        with self.assertRaises(ValueError):
            get_verification_status("unknown")

    def test_gaps(self):
        p = self.plan(dict(action="click", selector="button"))
        self.assertEqual(verify_requirements(p)["unverified"], [1])

    def test_dashboard(self):
        p = self.plan(
            dict(action="fits"),
            dict(action="a11y"),
            dict(action="click", selector="button"),
        )
        p.checks[0].requirement = "<script>bad()</script>"
        d = verify(p)
        file = Path(d["report"])
        self.assertNotIn("<script>bad()", file.read_text())
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=os.getenv("RC_CHROMIUM"))
            page = b.new_page(viewport={"width": 390, "height": 800})
            page.goto(file.as_uri())
            page.locator('button[data-status="UNVERIFIED"]').click()
            self.assertEqual(page.locator("details:visible").count(), 1)
            page.locator("input").fill("nothing matches")
            self.assertTrue(page.locator("#empty").is_visible())
            self.assertTrue(
                page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            )
            b.close()
        file.with_name("1.png").unlink()
        with self.assertRaises(ValueError):
            generate_report(d["run_id"])

    def test_verify_example(self):
        body = (ROOT / "skills/verify/SKILL.md").read_text()
        plan = json.loads(body.split("```json")[1].split("```")[0])["plan"]
        plan["url"] = self.url
        d = verify(Plan.model_validate(plan))
        self.assertEqual([r["status"] for r in d["results"]], ["PASS", "FAIL"])

    def test_mcp(self):
        asyncio.run(demo(self.url))

    def test_bad_plans(self):
        url = "http://localhost:3000/"
        check = dict(requirement="Demo")
        for target, checks in [
            ("https://example.org", [check]),
            (url, []),
            (url, [check, check]),
            (url, [dict(check, steps=[dict(action="text")])]),
        ]:
            with self.assertRaises(ValueError):
                Plan(url=target, checks=checks)


if __name__ == "__main__":
    unittest.main()
