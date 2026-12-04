import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

import simple_plugins_evals


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo" / "suite.json"


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        fake = shlex.quote(str(ROOT / "tests" / "fake_agent.py"))
        for backend in ("codex", "claude"):
            executable = self.bin / backend
            executable.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {fake} {backend} \"$@\"\n")
            executable.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ.get('PATH', os.defpath)}",
                        OPENAI_API_KEY="fake-openai-key", ANTHROPIC_API_KEY="fake-anthropic-key",
                        CODEX_HOME=str(self.root / "no-real-auth"))
        self.env.pop("CODEX_SANDBOX_NETWORK_DISABLED", None)  # Offline CLI test doubles.
        self.out = self.root / "results"

    def run_suite(self, suite=DEMO, *extra):
        result = subprocess.run(
            [sys.executable, str(ROOT / "simple_plugins_evals.py"), str(suite),
             "--out", str(self.out), "--backend", "both", "--case", "duplicate-charge",
             "--runs", "1", *extra],
            env=self.env, capture_output=True, text=True, timeout=30,
        )
        summary = simple_plugins_evals.read_json(self.out / "summary.json")
        return result, summary

    def test_demo_both_backends_use_identical_acceptance_checks(self):
        result, summary = self.run_suite(DEMO, "--min-with", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        for backend in ("codex", "claude"):
            comparison = summary["backends"][backend]
            self.assertEqual(comparison["overall"]["delta"], 1)
            trials = {trial["arm"]: trial for trial in comparison["trials"]}
            self.assertEqual(trials["with"]["status"], "pass")
            self.assertEqual(trials["without"]["status"], "fail")
            self.assertEqual(trials["with"]["usage"]["output_tokens"], 30)
            artifacts = self.out / trials["with"]["artifacts"]
            self.assertTrue((artifacts / "trace.jsonl").is_file())
            self.assertEqual((artifacts / "answer.txt").read_text(), "Routed ticket")

    def test_native_plugin_bundles_are_prepared_per_backend(self):
        demo = simple_plugins_evals.read_json(DEMO)
        demo["workspace"] = str(DEMO.parent / "project")
        folders = {}
        for backend in ("codex", "claude"):
            folder = self.root / backend
            manifest = folder / f".{backend}-plugin" / "plugin.json"
            manifest.parent.mkdir(parents=True)
            simple_plugins_evals.write_json(manifest, {"name": "support-policy"})
            folders[backend] = str(folder)
        demo["target"] = {"plugins": folders}
        suite = self.root / "suite.json"
        simple_plugins_evals.write_json(suite, demo)
        result, summary = self.run_suite(suite)
        self.assertEqual(result.returncode, 0, result.stderr)
        for comparison in summary["backends"].values():
            self.assertEqual(comparison["overall"]["delta"], 1)

    def test_runtime_errors_are_excluded_from_quality_delta(self):
        demo = simple_plugins_evals.read_json(DEMO)
        demo["workspace"] = str(DEMO.parent / "project")
        demo["target"] = {"skill": str(DEMO.parent / "skill" / "support-policy")}
        demo["cases"][0]["prompt"] = "SIMULATE_AUTH_ERROR"
        suite = self.root / "error.json"
        simple_plugins_evals.write_json(suite, demo)
        result, summary = self.run_suite(suite)
        self.assertEqual(result.returncode, 2, result.stderr)
        for comparison in summary["backends"].values():
            self.assertIsNone(comparison["overall"]["delta"])
            self.assertEqual(comparison["overall"]["with"]["errors"], 1)
            self.assertIn("logged out", comparison["trials"][0]["error"])

    def test_checks_cannot_read_outside_workspace(self):
        outside = self.root / "outside.txt"
        outside.write_text("private")
        workspace = self.root / "workspace"
        workspace.mkdir()
        (workspace / "link").symlink_to(outside)
        result = simple_plugins_evals.grade({"file_exists": "link"}, 1, workspace, "", self.root, {}, 10)
        self.assertFalse(result["passed"])
        with self.assertRaisesRegex(ValueError, "inside the workspace"):
            simple_plugins_evals.validate_check({"file_exists": "../outside.txt"})

    def test_json_check_preserves_types(self):
        path = self.root / "result.json"
        path.write_text(json.dumps({"ok": 1}))
        check = {"json_file": {"path": path.name, "equals": {"ok": True}}}
        self.assertFalse(simple_plugins_evals.grade(check, 1, self.root, "", self.root, {}, 10)["passed"])


if __name__ == "__main__":
    unittest.main()
