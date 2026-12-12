"""Run a local demo through the actual MCP stdio transport."""
import asyncio
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from realitycheck import Plan

ROOT = Path(__file__).resolve().parent


class App(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<!doctype html><style>
        body{font:24px system-ui;margin:10%;background:#151e31;color:white}
        button{font:inherit;padding:10px;background:#70edbf;border:0;border-radius:8px}
        </style><h1>Studio / Cart</h1><p>Items: <output>0</output></p>
        <button onclick="document.querySelector('output').value=1">Add</button>
        <button id="clear">Clear</button><div style="width:500px;height:20px;background:teal"></div>""")


async def demo(url):
    add = [{"action":"text","selector":"output","value":"0"},
           {"action":"click","selector":"button:first-of-type"},
           {"action":"text","selector":"output","value":"1"}]
    checks = [
        dict(requirement="Add one item", steps=add),
        dict(requirement="Empty the cart", steps=add + [
            {"action":"click","selector":"#clear"}, add[0]]),
        dict(requirement="Fit on mobile", width=390, steps=[{"action":"fits"}]),
        dict(requirement="Review typography")]
    server = StdioServerParameters(env={k:os.environ[k] for k in ("RC_CHROMIUM","PLAYWRIGHT_BROWSERS_PATH") if k in os.environ}, command=sys.executable, args=[str(ROOT / "realitycheck.py")])
    async with stdio_client(server) as pipes, ClientSession(*pipes) as client:
        await client.initialize()
        assert [t.name for t in (await client.list_tools()).tools] == ["verify"]
        result = await client.call_tool("verify", {"plan": dict(url=url, checks=checks)})
        assert not result.isError, result.content
        data = json.loads(result.content[0].text)
        print(data["report"])
        assert [r["status"] for r in data["results"]] == ["PASS","FAIL","FAIL","UNVERIFIED"], data
        assert not data["verified"]
        for row in data["results"][:3]:
            assert Path(data["report"]).with_name(row["image"]).stat().st_size > 0
        good = await client.call_tool("verify", {"plan": dict(url=url, checks=checks[:1])})
        assert json.loads(good.content[0].text)["verified"]


class Tests(unittest.TestCase):
    def test_mcp(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), App) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                asyncio.run(demo(f"http://127.0.0.1:{server.server_port}/"))
            finally:
                server.shutdown()

    def test_bad_plans(self):
        url = "http://localhost:3000/"
        check = dict(requirement="Demo")
        for target, checks in [("https://example.org", [check]), (url, []),
                               (url, [check, check]), (url, [dict(check, steps=[dict(action="text")])])]:
            with self.assertRaises(ValueError):
                Plan(url=target, checks=checks)


if __name__ == "__main__":
    unittest.main()
