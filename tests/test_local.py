import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from rc_core import evidence, guard
from rc_core.history import SQLiteHistory
from rc_core.models import Check, Plan
from rc_core.runner import verify
from rc_core.tasks import audit_task, begin_task, verify_task
from tests.test_integration import App, ThreadingHTTPServer


class LocalChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        db = self.root / "test.db"
        with sqlite3.connect(db) as conn:
            conn.execute("create table orders(id integer)")
            conn.execute("insert into orders values(1)")
        conn.close()
        config = dict(
            databases={"shop": str(db)},
            commands={"demo": [sys.executable, "-c", "print('sample-private')"]},
        )
        self.enterContext(patch.dict(os.environ, RC_FIXTURES=json.dumps(config)))
        self.enterContext(patch.object(guard, "ROOT", self.root / "guards"))
        self.enterContext(
            patch.object(evidence, "_store", SQLiteHistory(str(self.root / "history")))
        )
        self.db = dict(kind="sqlite", fixture="shop", table="orders", count=1)
        self.cli = dict(
            kind="cli", fixture="demo", exit_code=0, stdout="sample-private"
        )
        self.api = dict(kind="api", path="/api", status=200, fields={"count": 0})

    def test_restart_evidence_and_guard(self):
        def event(kind, **kw):
            return guard.handle(dict(session_id="local", hook_event_name=kind, **kw))

        outline = "1. Orders | Print summary\n2. Empty table"
        msg = event("UserPromptSubmit", prompt="RC!\n" + outline)["hookSpecificOutput"][
            "additionalContext"
        ]
        key = begin_task("local", outline, msg.split("guard_id=")[1].split(",")[0])[
            "task_id"
        ]
        with patch(
            "rc_core.runner.sync_playwright", side_effect=AssertionError
        ) as browser:
            partial = verify_task(key, [Check(requirement="1.1", local=self.db)])
            self.assertEqual(
                [s["status"] for s in partial["stages"]], ["PARTIAL", "SKIPPED"]
            )
            self.assertEqual(event("Stop")["decision"], "block")
            result = verify_task(
                key,
                [
                    Check(requirement="1.2", local=self.cli),
                    Check(
                        requirement="2.1", local=dict(self.db, count=0, where={"id": 2})
                    ),
                ],
            )
            browser.assert_not_called()
        self.assertTrue(result["checks_passed"], result)
        self.assertFalse(result["verified"])
        self.assertIn("audit_task", event("Stop")["reason"])
        self.assertTrue(audit_task(key, "RC!\n" + outline)["verified"])
        self.assertEqual(event("Stop"), {})
        folder = Path(result["report"]).parent
        self.assertNotIn(
            b"sample-private", b"".join(p.read_bytes() for p in folder.iterdir())
        )
        self.assertTrue(evidence.get_verification_status(result["run_id"])["verified"])
        (folder / "2.json").write_text("{}")
        self.assertEqual(
            evidence.get_verification_status(result["run_id"])["pending"], ["1.2"]
        )
        self.assertEqual(event("Stop")["decision"], "block")

    def test_failed_and_unavailable(self):
        rows = [
            dict(self.db, count=0),
            dict(self.cli, exit_code=1),
            dict(self.cli, stdout="wrong"),
            dict(self.cli, fixture="unknown"),
        ]
        result = verify(
            Plan(
                url="local",
                checks=[Check(requirement=str(i), local=x) for i, x in enumerate(rows)],
            )
        )
        self.assertEqual(
            [r["status"] for r in result["results"]], ["FAIL"] * 3 + ["UNVERIFIED"]
        )

    def test_api_and_browser(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), App) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/"
                rows = [
                    self.api,
                    dict(self.api, fields={"count": False}),
                    dict(self.api, status=404),
                    self.db,
                    self.cli,
                ]
                checks = [
                    Check(requirement=str(i), local=x) for i, x in enumerate(rows)
                ]
                checks.append(
                    Check(
                        requirement="heading",
                        steps=[dict(action="visible", selector="h1")],
                    )
                )
                result = verify(Plan(url=url, checks=checks))
                self.assertEqual(
                    [r["status"] for r in result["results"]],
                    ["PASS", "FAIL", "FAIL", "PASS", "PASS", "PASS"],
                )
            finally:
                server.shutdown()

    def test_changed_fixture_and_duplicate_checks(self):
        key = begin_task("local", "1. Demo")["task_id"]
        check = Check(requirement="1.1", local=self.cli)
        self.assertTrue(verify_task(key, [check])["verified"])
        with patch.dict(os.environ, RC_FIXTURES="{}"):
            with self.assertRaisesRegex(ValueError, "Fixture"):
                verify_task(key, [])
        key = begin_task("http://127.0.0.1:3000", "1. A | B")["task_id"]
        with self.assertRaisesRegex(ValueError, "Identical"):
            verify_task(
                key,
                [
                    Check(
                        requirement="1.1", local=dict(self.api, fields={"a": 1, "b": 2})
                    ),
                    Check(
                        requirement="1.2", local=dict(self.api, fields={"b": 2, "a": 1})
                    ),
                ],
            )

    def test_invalid_specs(self):
        for x in [
            dict(self.cli, argv=["extra"]),
            dict(self.db, table="not a table"),
            dict(self.api, path="//other"),
            dict(self.api, path="http://other"),
            dict(self.db, width=390),
        ]:
            with self.assertRaises(ValueError):
                Check(requirement="x", local=x)
        with self.assertRaises(ValueError):
            Plan(url="local", checks=[Check(requirement="x", local=self.api)])
        with self.assertRaises(ValueError):
            Check(requirement="x", steps=[dict(action="fits")], local=self.cli)
