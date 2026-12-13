"""An omitted requirement must survive validation, execution and reporting."""

import hashlib
from unittest import TestCase
from unittest.mock import patch

from rc_core.models import Plan, verify_requirements
from rc_core.runner import verify


class ChecklistTests(TestCase):
    def setUp(self):
        self.raw = dict(
            url="http://localhost:3000/",
            checks=[dict(requirement="Cart", steps=[dict(action="fits")])],
        )
        self.expected = [
            dict(requirement="Cart"),
            dict(requirement="Cart", width=390),
            dict(requirement="Export"),
        ]

    def test_legacy_hash(self):
        plan = Plan(**self.raw)
        old = plan.model_dump_json(include={"url", "checks"})
        self.assertEqual(
            verify_requirements(plan)["plan_sha256"],
            hashlib.sha256(old.encode()).hexdigest(),
        )

    def test_width_gap_and_omission(self):
        plan = Plan(**self.raw, expected=self.expected)
        preview = verify_requirements(plan)
        self.assertEqual(preview["missing"], [2, 3])
        self.assertEqual(preview["unverified"], [2, 3])
        self.assertEqual(preview["requirements"], ["Cart", "Cart", "Export"])
        self.assertEqual(len(plan.checks), 1)

    def test_reject_duplicate_or_unlisted_targets(self):
        for expected in ([], self.expected[1:], self.expected * 2):
            with self.assertRaises(ValueError):
                Plan(**self.raw, expected=expected)

    def test_changed_plan_rejected_before_browser(self):
        plan = Plan(**self.raw)
        digest = verify_requirements(plan)["plan_sha256"]
        with patch("rc_core.runner.sync_playwright") as launch:
            with self.assertRaisesRegex(ValueError, "changed"):
                verify(Plan(**self.raw, expected=self.expected), expected_sha256=digest)
            launch.assert_not_called()

    def test_preview_order_and_manual_rows(self):
        self.raw["checks"].append(dict(requirement="Export", steps=[]))
        result = verify_requirements(
            Plan(**self.raw, expected=list(reversed(self.expected)))
        )
        self.assertEqual(result["missing"], [2])
        self.assertEqual(result["unverified"], [1, 2])
        self.assertEqual(result["widths"], [1280, 390, 1280])

    def test_cli_example_and_mismatch(self):
        import json
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        cmd = [
            sys.executable,
            str(root / "realitycheck.py"),
            str(root / "examples/cart-review.json"),
        ]
        result = subprocess.run(cmd + ["--validate"], text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["missing"], [1, 3])
        result = subprocess.run(
            cmd + ["--expect-sha256", "0" * 64], text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Plan changed", result.stderr)
