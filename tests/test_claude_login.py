import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import simple_plugins_evals as ev


SUITE = Path(__file__).resolve().parents[1] / "demo/suite.json"


class ClaudeLoginTests(unittest.TestCase):
    @patch("simple_plugins_evals.shutil.which", return_value="/bin/claude")
    @patch("simple_plugins_evals.subprocess.run")
    def test_stored_login_is_checked_by_the_cli(self, run, which):
        run.return_value = subprocess.CompletedProcess([], 0, '{"loggedIn":true}')
        with patch.dict(os.environ, {"HOME": "/test/home", "CLAUDE_CONFIG_DIR": "/test/profile"}, clear=True):
            runtime = ev.find_runtime("claude", None)
        self.assertTrue(runtime.native_claude)
        command = run.call_args.args[0]
        self.assertEqual(command[-3:], ["auth", "status", "--json"])
        self.assertEqual(run.call_args.kwargs["env"]["CLAUDE_CONFIG_DIR"], "/test/profile")
        self.assertIn("--restricted", command)

    @patch("simple_plugins_evals.shutil.which", return_value="/bin/claude")
    @patch("simple_plugins_evals.subprocess.run")
    def test_env_auth_takes_precedence_and_signed_out_has_setup_hint(self, run, which):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}, clear=True):
            self.assertFalse(ev.find_runtime("claude", None).native_claude)
        run.assert_not_called()
        run.return_value = subprocess.CompletedProcess([], 0, '{"loggedIn":false}')
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "claude auth login"):
            ev.find_runtime("claude", None)

    def test_native_login_limits_settings_and_only_exposes_enabled_skill(self):
        suite = ev.load_suite(SUITE)
        runtime = ev.Runtime("claude", "claude", None, None, native_claude=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / "profile"
            profile.mkdir()
            custom_env = {"HOME": str(root), "CLAUDE_CONFIG_DIR": str(profile)}
            with patch.dict(os.environ, custom_env, clear=True):
                for arm, target in (("with", suite.targets["claude"]), ("without", None)):
                    trial = root / arm
                    command, env = ev.prepare_command(runtime, target, trial, trial, 20)
                    self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(profile))
                    self.assertEqual(env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"], "1")
                    self.assertEqual(env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], "1")
                    self.assertEqual(command[command.index("--setting-sources") + 1], "project")
                    self.assertIn("--restricted", command)
                    self.assertIn("--strict-mcp-config", command)
                    self.assertIn("--no-session-persistence", command)
                    if target:
                        plugin = Path(command[command.index("--plugin-dir") + 1])
                        self.assertEqual(json.loads((plugin / ".claude-plugin/plugin.json").read_text())["name"],
                                         "eval-target")
                        self.assertTrue((plugin / "skills/support-policy/SKILL.md").is_file())
                    else:
                        self.assertNotIn("--plugin-dir", command)
                self.assertEqual(list(profile.iterdir()), [])
