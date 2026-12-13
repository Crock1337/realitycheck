import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rc_core import evidence, guard, tasks
from rc_core.history import SQLiteHistory
from rc_core.models import Check


class Contract(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(guard, "ROOT", root / "guards"))
        self.enterContext(patch.object(tasks, "_tasks", {}))
        self.enterContext(
            patch.object(evidence, "_store", SQLiteHistory(str(root / "runs")))
        )
        fixtures = {"commands": {"hello": [sys.executable, "-c", "print('OK')"]}}
        self.enterContext(
            patch.dict(
                os.environ, RC_HISTORY_DIR=str(root), RC_FIXTURES=json.dumps(fixtures)
            )
        )
        self.prompt = "Проверь CLI и SQLite"
        self.check = Check(
            requirement="1.1",
            local=dict(kind="cli", fixture="hello", exit_code=0, stdout="OK"),
        )

    def submit(self, prompt):
        output = guard.handle(
            dict(session_id="test", hook_event_name="UserPromptSubmit", prompt=prompt)
        )
        return (
            output["hookSpecificOutput"]["additionalContext"]
            .split("guard_id=")[1]
            .split(",")[0]
        )

    def stop(self):
        return guard.handle(dict(session_id="test", hook_event_name="Stop"))

    def test_numbered_compound(self):
        prompt = "1. Проверь сайт и корзину\n2. Покажи «Цена и доставка»\n3. Проверь API, CLI и SQLite"
        plan = guard.analyze_prompt(prompt)
        self.assertTrue(plan["active"])
        self.assertEqual(
            plan["outline"],
            "1. Проверь сайт | корзину\n2. Покажи «Цена и доставка»\n3. Проверь API | CLI | SQLite",
        )
        self.assertEqual(len(plan["criteria"]), 6)
        ticket = self.submit(prompt)
        with self.assertRaises(ValueError):
            tasks.begin_task("local", prompt, ticket)
        task = tasks.begin_prompt("local", prompt, ticket)
        self.assertEqual(task["criteria"], plan["criteria"])
        partial = tasks.verify_task(task["task_id"], [self.check])
        self.assertEqual(partial["coverage_percent"], 16.67)
        self.assertEqual(partial["pending"], ["1.2", "2.1", "3.1", "3.2", "3.3"])

    def test_verbatim_and_quotes(self):
        prompt = 'Build a website with "Salt and Pepper", a cart (USD, EUR) and `foo and bar`'
        plan = guard.analyze_prompt(prompt)
        self.assertEqual(
            list(plan["criteria"].values()),
            [
                'Build a website with "Salt and Pepper"',
                "a cart (USD, EUR)",
                "`foo and bar`",
            ],
        )
        ticket = self.submit(prompt)
        with self.assertRaises(ValueError):
            tasks.begin_prompt("local", prompt.replace(" and `", ", `"), ticket)
        self.assertEqual(
            tasks.begin_prompt("local", prompt, ticket)["criteria"], plan["criteria"]
        )

    def test_requires_audit_after_each_run(self):
        prompt = "Проверь CLI"
        ticket = self.submit(prompt)
        key = tasks.begin_prompt("local", prompt, ticket)["task_id"]
        run = tasks.verify_task(key, [self.check])
        self.assertTrue(run["audit_required"])
        self.assertTrue(run["checks_passed"])
        self.assertFalse(run["verified"])
        self.assertIn("audit_task", self.stop()["reason"])
        tasks._tasks.clear()
        self.assertFalse(tasks.audit_task(key, "Проверь")["verified"])
        self.assertEqual(self.stop()["decision"], "block")
        self.assertTrue(tasks.audit_task(key, prompt)["verified"])
        self.assertEqual(self.stop(), {})
        tasks.verify_task(key, [self.check])
        self.assertEqual(self.stop()["decision"], "block")
        self.assertTrue(tasks.audit_task(key, prompt)["verified"])
        self.assertEqual(self.stop(), {})

    def test_never_silently_truncate(self):
        for p in [
            "Проверь CLI, " + ", ".join(["test"] * 31),
            "1. Check API\n3. Check CLI",
            'Build a website with "unfinished and footer',
        ]:
            with self.assertRaises(ValueError):
                tasks.begin_prompt("local", p)
        self.assertFalse(guard.analyze_prompt("Что такое API?")["active"])

    def test_explicit_and_bulleted(self):
        explicit = "RC!\n1. Salt and pepper | CLI"
        self.assertEqual(
            guard.analyze_prompt(explicit)["outline"], explicit.split("\n")[1]
        )
        plan = guard.analyze_prompt("- Check API\n- Verify CLI and SQLite")
        self.assertEqual(plan["outline"], "1. Check API\n2. Verify CLI | SQLite")

    def test_list_intro_and_multiple_targets(self):
        prompt = "Сделай сайт:\n1. Заголовок и кнопку\n2. API, CLI, и SQLite"
        self.assertEqual(
            guard.analyze_prompt(prompt)["criteria"],
            {
                "1.1": "Сделай сайт: Заголовок",
                "1.2": "кнопку",
                "2.1": "API",
                "2.2": "CLI",
                "2.3": "SQLite",
            },
        )
        self.assertFalse(guard.analyze_prompt("RC!\n1. A\n3. B")["active"])

    def test_replaced_ticket_cannot_clear_new_task(self):
        prompt = "Проверь CLI"
        key = tasks.begin_prompt("local", prompt, self.submit(prompt))["task_id"]
        tasks.verify_task(key, [self.check])
        self.submit("Проверь SQLite")
        self.assertFalse(tasks.audit_task(key, prompt)["verified"])
        self.assertEqual(self.stop()["decision"], "block")

    def test_cli_audits_original_prompt(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from realitycheck import main

        path = guard.ROOT.parent / "task.json"
        for prompt, code in [("Проверь CLI и SQLite", 1), ("Проверь CLI", 0)]:
            path.write_text(
                json.dumps(
                    dict(url="local", prompt=prompt, checks=[self.check.model_dump()])
                )
            )
            out = StringIO()
            with (
                patch.object(sys, "argv", ["realitycheck.py", "--task", str(path)]),
                redirect_stdout(out),
            ):
                self.assertEqual(main(), code)
            self.assertIn("INCOMPLETE" if code else "COMPLETE", out.getvalue())

    def test_prompt_without_hook_requires_audit(self):
        key = tasks.begin_prompt("local", "Check CLI")["task_id"]
        run = tasks.verify_task(key, [self.check], compact=True)
        self.assertTrue(run["audit_required"])
        self.assertFalse(run["verified"])
        self.assertFalse(tasks.audit_task(key, "1. Check CLI")["verified"])
        self.assertTrue(tasks.audit_task(key, "Check CLI")["verified"])
