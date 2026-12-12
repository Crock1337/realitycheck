"""Exercise the same installed interface across two independent MCP processes."""

import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from rc_core.dashboard import compare
from rc_core.models import Plan

ROOT = Path(__file__).resolve().parents[1]


class HistoryTests(TestCase):
    def test_incomplete_is_not_success(self):
        with TemporaryDirectory() as tmp:
            run = dict(
                plan_sha256="1",
                report=str(Path(tmp) / "index.html"),
                results=[
                    dict(
                        status="UNVERIFIED", requirement="Review", width=390, image=None
                    )
                ],
            )
            diff = compare(dict(run, run_id="a"), dict(run, run_id="b"))
            self.assertFalse(diff["after_verified"])
            self.assertEqual(diff["unverified"], 1)
            self.assertEqual(diff["regressions"], 0)

    def test_restart(self):
        with TemporaryDirectory() as tmp:
            asyncio.run(self.roundtrip(tmp))

    async def roundtrip(self, tmp):
        async def request(tool, args, history):
            env = {
                k: os.environ[k]
                for k in ("RC_CHROMIUM", "PLAYWRIGHT_BROWSERS_PATH")
                if k in os.environ
            }
            if history:
                env["RC_HISTORY_DIR"] = tmp
            server = StdioServerParameters(
                command=sys.executable, args=[str(ROOT / "realitycheck.py")], env=env
            )
            async with stdio_client(server) as pipes, ClientSession(*pipes) as client:
                await client.initialize()
                result = await client.call_tool(tool, args)
                self.assertFalse(result.isError, result.content)
                return json.loads(result.content[0].text)

        plan = {
            "url": "http://localhost:3000/",
            "checks": [{"requirement": "Review typography"}],
        }
        first = await request("verify", {"plan": plan}, True)
        self.assertEqual(Path(first["report"]).parent.parent, Path(tmp))
        listing = await request("list_runs", {}, True)
        self.assertEqual(listing["runs"][0]["run_id"], first["run_id"])
        self.assertEqual((await request("list_runs", {}, False))["runs"], [])
        old = await request(
            "get_verification_status", {"run_id": first["run_id"]}, True
        )
        self.assertFalse(old["verified"])
        self.assertEqual(old["results"][0]["status"], "UNVERIFIED")

    def test_skill_examples(self):
        for skill in (ROOT / "skills").glob("*/SKILL.md"):
            with self.subTest(skill=skill.parent.name):
                body = skill.read_text()
                self.assertIn("## When to stop", body)
                self.assertIn("## Example", body)
                for code in body.split("```json\n")[1:]:
                    args = json.loads(code.split("```")[0])
                    if "plan" in args:
                        Plan.model_validate(args["plan"])

    def test_malformed_history(self):
        from rc_core.history import SQLiteHistory

        with TemporaryDirectory() as tmp:
            store = SQLiteHistory(tmp)
            row = {"status": "PASS", "image": None, "image_sha256": None}
            for i, (results, total) in enumerate(
                [([], 0), ([row], 1), ([row, row], 1)]
            ):
                run_id = f"{i:032x}"
                store.put(
                    dict(
                        run_id=run_id,
                        plan_sha256="a" * 64,
                        results=results,
                        total=total,
                    )
                )
                with self.subTest(i=i), self.assertRaises(ValueError):
                    store.get(run_id)

    def test_image_changed_after_restart(self):
        from unittest.mock import patch

        from PIL import Image

        from rc_core.evidence import get_verification_status, record
        from rc_core.history import SQLiteHistory

        with TemporaryDirectory() as tmp:
            key = "d" * 32
            store = SQLiteHistory(tmp)
            folder = store.folder(key)
            folder.mkdir()
            path = folder / "1.png"
            Image.new("RGB", (8, 8), "red").save(path)
            row = dict(
                status="PASS",
                detail="OK",
                requirement="Red",
                width=390,
                image="1.png",
                metrics={},
            )
            with patch("rc_core.evidence._store", store):
                record(folder, [row], "a" * 64, key, "now")
            with patch("rc_core.evidence._store", SQLiteHistory(tmp)):
                self.assertTrue(get_verification_status(key)["verified"])
                Image.new("RGB", (8, 8), "blue").save(path)
                status = get_verification_status(key)
                self.assertFalse(status["verified"])
                self.assertEqual(status["invalid_evidence"], [1])
