from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PreflightTests(unittest.TestCase):
    def test_no_credential_or_executable_needed_for_any_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run([sys.executable, ROOT / "simple_plugins_evals.py", ROOT / "demo/plugins/suite.json",
                                  "--backend", "all", "--runs", "2", "--check"], cwd=tmp,
                                 env={"HOME": tmp, "PATH": "", "CODEX_SANDBOX_NETWORK_DISABLED": "1"},
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("Planned agent trials: 24", run.stdout)
            self.assertFalse((Path(tmp) / ".eval-results").exists())

    def test_network_restricted_live_codex_stops_before_setup_or_trials(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run([sys.executable, ROOT / "simple_plugins_evals.py", ROOT / "demo/portable.json"],
                                 cwd=tmp, env={"HOME": tmp, "PATH": "", "CODEX_SANDBOX_NETWORK_DISABLED": "1"},
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertIn("Request network permission", run.stderr)
            self.assertFalse((Path(tmp) / ".eval-results").exists())

    def test_missing_relative_tool_script_fails_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "empty").mkdir()
            tool = root / "tool"
            tool.mkdir()
            (tool / "tool.json").write_text(json.dumps({"name": "dispatch", "command": "python3",
                                                        "args": ["./missing.py"]}))
            suite = json.loads((ROOT / "demo/tools/suite.json").read_text())
            suite.update(workspace="empty", target={"tool": "tool"})
            path = root / "suite.json"
            path.write_text(json.dumps(suite))
            run = subprocess.run([sys.executable, ROOT / "simple_plugins_evals.py", path, "--check"], cwd=tmp,
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertIn("missing.py", run.stderr)
