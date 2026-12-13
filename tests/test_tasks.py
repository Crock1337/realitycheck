import unittest
from pathlib import Path

from rc_core.evidence import get_verification_status
from rc_core.models import Check
from rc_core.tasks import begin_task, verify_task


class Tasks(unittest.TestCase):
    def test_gaps_in_source(self):
        for outline in ("1. One\n3. Three", "1. A | ", "1. A\nmore", "1. A\n1. B"):
            with self.assertRaises(ValueError):
                begin_task("http://localhost:3000/", outline)

    def test_empty_submission(self):
        task = begin_task("http://localhost:3000/", "1. A\n2. B")
        data = verify_task(task["task_id"], [])
        self.assertFalse(data["verified"])
        self.assertEqual([s["status"] for s in data["stages"]], ["SKIPPED"] * 2)
        self.assertEqual(
            get_verification_status(data["run_id"])["stages"], data["stages"]
        )
        self.assertIn("SKIPPED", Path(data["report"]).read_text())

    def test_unknown_criterion(self):
        task = begin_task("http://localhost:3000/", "1. A")
        with self.assertRaises(ValueError):
            verify_task(task["task_id"], [Check(requirement="2.1")])

    def test_unknown_task(self):
        with self.assertRaises(ValueError):
            verify_task("unknown", [])


class GuardTests(unittest.TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from rc_core import guard

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ctx = patch.object(guard, "ROOT", Path(temp.name))
        ctx.start()
        self.addCleanup(ctx.stop)
        self.handle = guard.handle
        self.outline = "1. First\n2. Second"
        self.event = dict(
            session_id="test",
            hook_event_name="UserPromptSubmit",
            prompt="RC!\n" + self.outline,
        )
        self.stop = dict(session_id="test", hook_event_name="Stop")
        context = self.handle(self.event)["hookSpecificOutput"]["additionalContext"]
        self.ticket = context.split("guard_id=")[1].split(",")[0]

    def test_no_truncation(self):
        with self.assertRaises(ValueError):
            begin_task("http://localhost:3000/", "1. First", self.ticket)
        task = begin_task("http://localhost:3000/", self.outline, self.ticket)
        verify_task(task["task_id"], [])
        self.assertIn("1.1, 2.1", self.handle(self.stop)["reason"])

    def test_one_prompt_and_session_only(self):
        self.assertEqual(self.handle(dict(self.stop, session_id="elsewhere")), {})
        self.assertEqual(self.handle(dict(self.event, prompt="hello")), {})
        self.assertEqual(self.handle(self.stop), {})

    def test_cap(self):
        for _ in range(3):
            self.assertEqual(self.handle(self.stop)["decision"], "block")
        self.assertEqual(self.handle(self.stop), {})

    def test_image_integrity(self):
        from rc_core import guard

        image = guard.ROOT / "shot.png"
        image.write_bytes(b"hello")
        result = dict(
            verified=True,
            run_id="run",
            pending=[],
            report=str(guard.ROOT / "index.html"),
            results=[dict(image="shot.png", image_sha256=guard.digest("hello"))],
        )
        guard.update(self.ticket, self.outline, "a", result)
        self.assertFalse(guard.finalize(self.ticket, "a", "stale", True))
        self.assertEqual(self.handle(self.stop)["decision"], "block")
        self.assertTrue(guard.finalize(self.ticket, "a", "run", True))
        self.assertEqual(self.handle(self.stop), {})
        image.unlink()
        self.assertEqual(self.handle(self.stop)["decision"], "block")

    def test_auto_numbered_local_app(self):
        prompt = "1. Check http://localhost:3000/\n2. Check the footer"
        result = self.handle(dict(self.event, prompt=prompt))
        self.assertIn("guard_id=", result["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.handle(dict(self.event, prompt=self.outline)), {})

    def test_duplicate_evidence(self):
        key = begin_task("http://localhost:3000/", self.outline)["task_id"]
        checks = [
            Check(requirement=k, steps=[{"action": "fits"}]) for k in ("1.1", "2.1")
        ]
        with self.assertRaisesRegex(ValueError, "Identical evidence"):
            verify_task(key, checks)
