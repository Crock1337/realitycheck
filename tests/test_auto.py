import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from rc_core import guard, tasks
from rc_core.models import Check


class Automatic(TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        for ctx in [
            patch.object(guard, "ROOT", self.root / "guard"),
            patch.dict(os.environ, RC_HISTORY_DIR=d.name),
            patch.object(tasks, "_tasks", {}),
        ]:
            ctx.start()
            self.addCleanup(ctx.stop)

    def submit(self, prompt):
        return guard.handle(
            dict(
                session_id="example", hook_event_name="UserPromptSubmit", prompt=prompt
            )
        )

    def test_russian(self):
        result = self.submit(
            "Сделай интернет-магазин с регистрацией, корзиной, оплатой, админкой, красивым дизайном и мобильной адаптацией."
        )
        msg = result["hookSpecificOutput"]["additionalContext"]
        self.assertIn("6. мобильной адаптацией", msg)

    def test_questions(self):
        for prompt in (
            "Как сделать сайт?",
            "Explain the cart and checkout",
            "Не меняй сайт",
            "Что дальше делаем?",
            "hello",
        ):
            self.assertEqual(self.submit(prompt), {})

    def test_resume(self):
        msg = self.submit("Build a website with login, cart and checkout")[
            "hookSpecificOutput"
        ]["additionalContext"]
        ticket = msg.split("guard_id=")[1].split(",")[0]
        outline = msg.split("OUTLINE\n")[1]
        task = tasks.begin_task("http://localhost:3000/", outline, ticket)
        key = task["task_id"]
        self.assertEqual(len(task["criteria"]), 3)
        with patch.object(
            tasks,
            "run_checks",
            return_value={
                "verified": False,
                "pending": ["2.1", "3.1"],
                "run_id": "sample",
            },
        ):
            tasks.verify_task(
                key,
                [
                    Check(
                        requirement="1.1",
                        steps=[
                            dict(action="fill", selector="input", value="demo-private"),
                            dict(action="visible", selector="#ok"),
                        ],
                    )
                ],
            )
        tasks._tasks.clear()
        self.assertIn(
            key, self.submit("продолжай")["hookSpecificOutput"]["additionalContext"]
        )
        info = tasks.task_status(key)
        self.assertEqual(info["pending"], ["2.1", "3.1"])
        self.assertEqual(info["resubmit"], ["1.1"])
        self.assertNotIn(b"demo-private", (self.root / "tasks.sqlite3").read_bytes())
        with self.assertRaises(ValueError):
            tasks.verify_task(
                key, [Check(requirement="1.1", steps=[dict(action="fits")])]
            )

    def test_review_changed_lines(self):
        import subprocess

        from rc_core.review import review

        def git(*args):
            subprocess.run(
                ["git", "-C", str(self.root), *args], check=True, capture_output=True
            )

        git("init")
        file = self.root / "app.py"
        file.write_text("# TODO existing\n")
        git("add", "app.py")
        git(
            "-c",
            "user.name=Tests",
            "-c",
            "user.email=tests@example.org",
            "commit",
            "-m",
            "base",
        )
        file.write_text(
            "# TODO existing\ndef run():\n    pass\n# FIXME later\ntodo!()\n"
        )
        (self.root / "package.json").write_text("{}")
        result = review(self.root)
        self.assertEqual([r["line"] for r in result["review"]], [3, 4, 5])
        self.assertFalse(result["tests_executed"])
        self.assertTrue(result["suggested_checks"])
