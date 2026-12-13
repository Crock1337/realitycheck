"""Regression cases from the six-step cart exercise."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from rc_core.models import Check, Plan, verify_requirements
from rc_core.quality import gap
from rc_core.runner import verify
from rc_core.tasks import audit_task, begin_prompt, verify_task

PRICE = "При двух добавлениях сумма 1000 ₸"
FIT = "Страница помещается на экране 390 px"
ADD = dict(action="click", selector="#add")
VISIBLE = dict(action="visible", selector="#total")
FITS = dict(action="fits")


def amount(value):
    return dict(action="text", selector="#total", value=value)


class Cart(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        width, formula = ("100%", "qty*500") if self.server.fixed else ("560px", "500")
        self.wfile.write(
            f"""<!doctype html><style>body{{margin:0}}main{{width:{width}}}</style>
        <main><output id="total">0 ₸</output><button id="add">Add</button></main>
        <script>let qty=0;document.querySelector('#add').onclick=()=>{{
        qty++;document.querySelector('#total').value=({formula})+' ₸';}};</script>""".encode()
        )


class Matching(unittest.TestCase):
    def test_mobile_width_and_fit(self):
        for width, steps in [
            (1280, [FITS]),
            (390, [VISIBLE]),
            (390, [FITS, ADD, VISIBLE]),
        ]:
            with self.subTest(width=width, steps=steps):
                self.assertTrue(
                    gap(FIT, Check(requirement="1.1", width=width, steps=steps))
                )
        self.assertIsNone(gap(FIT, Check(requirement="1.1", width=390, steps=[FITS])))
        self.assertTrue(
            gap("Cart fits on mobile", Check(requirement="1.1", steps=[FITS]))
        )
        self.assertIsNone(
            gap("Logo width 390 px", Check(requirement="1.1", steps=[VISIBLE]))
        )
        self.assertIsNone(
            gap(
                "Show heading at 390px",
                Check(requirement="1.1", width=390, steps=[VISIBLE]),
            )
        )

    def test_amount_and_action_count(self):
        for steps in [
            [VISIBLE],
            [ADD, ADD, VISIBLE],
            [ADD, amount("1000 ₸")],
            [ADD, ADD, ADD, amount("1000 ₸")],
            [amount("1000 ₸"), ADD, ADD, VISIBLE],
            [ADD, ADD, amount("11000 ₸")],
            [ADD, ADD, amount("-1000 ₸")],
            [ADD, ADD, amount("1000 $")],
            [ADD, ADD, amount("1000 ₸"), amount("500 ₸")],
        ]:
            with self.subTest(steps=steps):
                self.assertTrue(gap(PRICE, Check(requirement="1.1", steps=steps)))
        for value in ["1000 ₸", "1 000 ₸", "Итого 1000 KZT"]:
            self.assertIsNone(
                gap(PRICE, Check(requirement="1.1", steps=[ADD, ADD, amount(value)]))
            )
        self.assertIsNone(
            gap(
                "Total $12.50 after two additions",
                Check(requirement="1.1", steps=[ADD, ADD, amount("$12.50")]),
            )
        )
        self.assertTrue(
            gap("Total $12.50", Check(requirement="1.1", steps=[amount("$12.05")]))
        )
        self.assertIsNone(
            gap("Starting price 0 ₸", Check(requirement="1.1", steps=[amount("0 ₸")]))
        )

    def test_plain_preview_and_execution_agree(self):
        plan = Plan(
            url="http://localhost:3000/",
            checks=[
                Check(requirement=PRICE, steps=[VISIBLE]),
                Check(requirement=FIT, steps=[FITS]),
            ],
        )
        preview = verify_requirements(plan)
        self.assertEqual(preview["unverified"], [1, 2])
        with patch("rc_core.runner.sync_playwright") as browser:
            data = verify(plan)
            browser.assert_not_called()
        self.assertEqual([r["status"] for r in data["results"]], ["UNVERIFIED"] * 2)

    def test_upgrade_weak_checks_in_place(self):
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Cart))
        server.fixed = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        prompt = f"1. {PRICE}\n2. {FIT}"
        key = begin_prompt(f"http://127.0.0.1:{server.server_port}/", prompt)["task_id"]
        weak = verify_task(
            key,
            [
                Check(requirement="1.1", steps=[VISIBLE]),
                Check(requirement="2.1", steps=[FITS]),
            ],
        )
        self.assertEqual(set(weak["quality_gaps"]), {"1.1", "2.1"})
        self.assertFalse(audit_task(key, prompt)["verified"])
        strict = verify_task(
            key,
            [
                Check(requirement="1.1", steps=[ADD, ADD, amount("1000 ₸")]),
                Check(requirement="2.1", width=390, steps=[FITS]),
            ],
        )
        self.assertEqual([r["status"] for r in strict["results"]], ["FAIL", "FAIL"])
        self.assertIn("170px", strict["results"][1]["detail"])
        server.fixed = True
        self.assertTrue(verify_task(key, [])["audit_required"])
        self.assertTrue(audit_task(key, prompt)["verified"])
