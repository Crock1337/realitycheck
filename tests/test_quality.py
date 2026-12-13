import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from rc_core import guard, tasks
from rc_core.evidence import get_verification_status
from rc_core.models import Check
from tests.test_integration import App, ThreadingHTTPServer


class Quality(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(guard, "ROOT", Path(tmp)))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), App))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"
        self.add = dict(action="click", selector="#add")
        self.zero = dict(action="text", selector="output", value="0")
        self.one = dict(self.zero, value="1")

    def test_button_is_not_behavior(self):
        key = tasks.begin_task(self.url, "1. Clicking Add increments the count")[
            "task_id"
        ]
        weak = Check(requirement="1.1", steps=[dict(action="visible", selector="#add")])
        data = tasks.verify_task(key, [weak])
        self.assertFalse(data["verified"])
        self.assertIn("1.1", data["quality_gaps"])
        for steps in [[self.add, self.one], [self.zero, self.add, self.zero]]:
            self.assertFalse(
                tasks.verify_task(key, [Check(requirement="1.1", steps=steps)])[
                    "verified"
                ]
            )
        strong = Check(requirement="1.1", steps=[self.zero, self.add, self.one])
        self.assertTrue(tasks.verify_task(key, [strong])["verified"])
        with self.assertRaises(ValueError):
            tasks.verify_task(key, [weak])

    def test_regression_and_coverage(self):
        key = tasks.begin_task(
            self.url, "1. Clear resets count | Title visible\n2. Footer"
        )["task_id"]
        clear = Check(
            requirement="1.1",
            steps=[
                self.zero,
                self.add,
                self.one,
                dict(action="click", selector="#clear"),
                self.zero,
            ],
        )
        with patch.object(App, "fixed", True):
            data = tasks.verify_task(key, [clear])
        self.assertEqual(data["coverage_percent"], 33.33)
        self.assertEqual(data["regressions"], [])
        result = tasks.verify_task(key, [], compact=True)
        self.assertEqual(result["regressions"], ["1.1"])
        self.assertEqual(result["coverage_percent"], 0)
        self.assertIn("1.1", Path(result["report"]).read_text())

    def test_prompt_audit(self):
        prompt = "Сделай сайт с заголовком и корзиной"
        evt = dict(session_id="demo", hook_event_name="UserPromptSubmit", prompt=prompt)
        context = guard.handle(evt)["hookSpecificOutput"]["additionalContext"]
        ticket = context.split("guard_id=")[1].split(",")[0]
        key = tasks.begin_task(self.url, context.split("OUTLINE\n")[1], ticket)[
            "task_id"
        ]
        self.assertFalse(tasks.audit_task(key, prompt)["verified"])
        data = tasks.verify_task(
            key,
            [
                Check(requirement="1.1", steps=[dict(action="visible", selector="h1")]),
                Check(requirement="2.1", steps=[self.zero]),
            ],
        )
        self.assertTrue(tasks.audit_task(key, prompt)["verified"])
        self.assertFalse(tasks.audit_task(key, prompt.split(" и")[0])["verified"])
        Path(data["report"]).with_name("1.png").unlink()
        self.assertEqual(tasks.audit_task(key, prompt)["pending"], ["1.1"])
        self.assertEqual(
            get_verification_status(data["run_id"])["coverage_percent"], 50
        )

    def test_transition_rules(self):
        from rc_core.quality import gap

        text = "Нажатие кнопки увеличивает счётчик"

        def check(*steps):
            return Check(requirement="1.1", steps=list(steps))

        self.assertIsNotNone(gap(text, check(self.one, self.add, self.zero)))
        self.assertIsNone(gap(text, check(self.zero, self.add, self.one)))
        self.assertIsNotNone(gap(text, check(self.zero, self.add, self.add, self.one)))
        hidden = dict(action="hidden", selector="#cart")
        visible = dict(hidden, action="visible")
        self.assertIsNone(gap("Click opens cart", check(hidden, self.add, visible)))
        self.assertIsNone(gap("Cart button visible", check(visible)))

    def test_review_stub_markers(self):
        from rc_core.review import MARKERS

        for line in [
            "function save() {}",
            "return Promise.resolve(true)",
            "# заглушка",
            "Coming soon",
        ]:
            self.assertTrue(MARKERS.search(line))
        self.assertFalse(MARKERS.search("function save() { return store.update() }"))
