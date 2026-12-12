"""Regression tests for the boundaries between runtime, evidence and packaging."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import install
from rc_core.evidence import (
    RunStore,
    capture_screenshot,
    compare_runs,
    generate_report,
    get_verification_status,
    record,
)

ROOT = Path(__file__).resolve().parents[1]


class EvidenceTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.image = self.folder / "1.png"
        self.image.write_bytes(b"original")
        self.store = RunStore()
        ctx = patch("rc_core.evidence._store", self.store)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.data = self.seed("baseline")

    def seed(self, key):
        row = dict(
            status="PASS",
            detail="Test",
            requirement="Test",
            image="1.png",
            width=390,
            metrics={},
        )
        return record(self.folder, [row], "digest", key, "now")

    def test_missing_image_revokes_verification(self):
        self.image.unlink()
        d = get_verification_status("baseline")
        self.assertFalse(d["verified"])
        self.assertEqual(d["invalid_evidence"], [1])
        self.assertEqual(d["results"][0]["status"], "UNVERIFIED")
        self.assertEqual(d["passed"], 0)

    def test_altered_image_rejected(self):
        self.seed("second")
        self.image.write_bytes(b"edited")
        for func, args in [
            (capture_screenshot, ("baseline", 1)),
            (generate_report, ("baseline",)),
            (compare_runs, ("baseline", "second")),
        ]:
            with self.subTest(tool=func.__name__), self.assertRaises(ValueError):
                func(*args)

    def test_same_run_rejected(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            compare_runs("baseline", "baseline")

    def test_return_value_cannot_mutate_run(self):
        self.data["results"].clear()
        self.store.get("baseline")["results"].clear()
        self.assertEqual(len(self.store.get("baseline")["results"]), 1)

    def test_eviction(self):
        store = RunStore(1)
        store.put({"run_id": "first"})
        store.put({"run_id": "second"})
        with self.assertRaises(ValueError):
            store.get("first")
        self.assertEqual(store.get("second")["run_id"], "second")


class BuildTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.market = Path(tmp.name) / "market"
        self.plugin = self.market / "plugins/realitycheck"
        ctx = patch.multiple(install, MARKET=self.market, PLUGIN=self.plugin)
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_manifest_and_skill_parity(self):
        install.build()
        files = list((ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual(len(files), 12)
        for file in files:
            self.assertIn("name: " + file.parent.name, file.read_text())
            self.assertEqual(
                file.read_bytes(), (self.plugin / file.relative_to(ROOT)).read_bytes()
            )
        versions = set()
        for host in ("claude", "codex"):
            meta = json.loads((self.plugin / f".{host}-plugin/plugin.json").read_text())
            versions.add(meta["version"])
            self.assertEqual(meta["name"], "realitycheck")
        self.assertEqual(len(versions), 1)
        self.assertTrue((self.plugin / ".mcp.json").is_file())

    def test_rebuild_removes_obsolete_skill(self):
        install.build()
        old = self.plugin / "skills/obsolete/SKILL.md"
        install.write(old, "deleted upstream")
        install.build()
        self.assertFalse(old.exists())

    def test_failed_render_preserves_plugin(self):
        install.build()
        original = (self.plugin / ".mcp.json").read_bytes()
        with (
            patch.object(install, "write", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            install.build()
        self.assertEqual((self.plugin / ".mcp.json").read_bytes(), original)

    def test_swap_failure_restores_both_catalogs_and_plugin(self):
        install.build()
        marker = self.plugin / "old"
        marker.write_text("previous")
        original = Path.rename

        def fail_last(src, dst):
            if (
                dst == self.market / ".agents/plugins/marketplace.json"
                and "new" in src.parts
            ):
                raise OSError("interrupted swap")
            return original(src, dst)

        with patch.object(Path, "rename", fail_last), self.assertRaises(OSError):
            install.build()
        self.assertEqual(marker.read_text(), "previous")
        for name in (
            ".agents/plugins/marketplace.json",
            ".claude-plugin/marketplace.json",
        ):
            self.assertEqual(
                json.loads((self.market / name).read_text())["name"],
                "realitycheck-local",
            )

    def test_cli_plan_validation(self):
        plan = self.market.parent / "plan.json"
        for steps, code in [
            ([], 1),
            ([{"action": "fits"}], 0),
            ([{"action": "invalid"}], 2),
        ]:
            plan.write_text(
                json.dumps(
                    dict(
                        url="http://localhost:9000/",
                        checks=[dict(requirement="Check", steps=steps)],
                    )
                )
            )
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "realitycheck.py"),
                    "--validate",
                    str(plan),
                ],
                capture_output=True,
                text=True,
                env=dict(os.environ, RC_CHROMIUM="/missing"),
            )
            self.assertEqual(result.returncode, code, result.stderr)
            if code == 2:
                self.assertNotIn("Traceback", result.stderr)
            else:
                self.assertIn("plan_sha256", json.loads(result.stdout))
