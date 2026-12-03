import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

import demo
from simple_plugins_evals import read_json, write_json


class ReplayTests(unittest.TestCase):
    def test_replay_fails_a_changed_acceptance_check_and_writes_reports(self):
        suite_path, title = demo.EXAMPLES["routing"]
        suite = read_json(suite_path)
        suite["workspace"] = str(suite_path.parent / suite["workspace"])
        suite["target"]["skill"] = str(suite_path.parent / suite["target"]["skill"])
        suite["cases"][0]["checks"] = [{"output_json": {"equals": {"queue": "revised"}}}]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            changed = directory / "suite.json"
            write_json(changed, suite)
            out = directory / "reports"
            with patch.dict(demo.EXAMPLES, routing=(changed, title)), redirect_stdout(io.StringIO()):
                code = demo.replay("routing", out, "duplicate-charge", min_with=1)
            self.assertEqual(code, 1)
            self.assertEqual(ElementTree.parse(out / "junit.xml").getroot().get("failures"), "2")
            self.assertIn("Gate failed", (out / "summary.md").read_text())
            self.assertIn("Recorded replay", (out / "report.html").read_text())

    def test_bundled_recording_reproduces_public_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "report"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(demo.replay("routing", out), 0)
            self.assertEqual((out / "report.html").read_bytes(),
                             (demo.DEMO.parent / "docs" / "sample-report.html").read_bytes())
