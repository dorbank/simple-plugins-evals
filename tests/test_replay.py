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
    def test_published_example_rows_match_the_three_replays(self):
        readme = (demo.DEMO.parent / "README.md").read_text()
        examples = {"routing": "Routing skill", "pickup": "Dispatch MCP tool", "release": "Release Desk plugin"}
        with tempfile.TemporaryDirectory() as temporary, redirect_stdout(io.StringIO()):
            for example, label in examples.items():
                out = Path(temporary) / example
                self.assertEqual(demo.replay(example, out, require_trigger_match=True), 0)
                for backend, run in read_json(out / "summary.json")["backends"].items():
                    agent = {"codex": "Codex", "claude": "Claude Code"}[backend]
                    stats = run["triggers"]
                    passes = [f'{row["passed"]}/{row["total"]}' for row in
                              (run["overall"]["without"], run["overall"]["with"])]
                    cells = [label, agent, *passes, str(stats["calls"]), f'{stats["triggered"]}/{stats["observed"]}',
                             *(str(stats[key]) for key in ("tp", "fp", "fn", "tn"))]
                    self.assertIn("| " + " | ".join(cells) + " |", readme)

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
                self.assertEqual(demo.replay("pickup", out), 0)
            self.assertEqual((out / "report.html").read_bytes(),
                             (demo.DEMO.parent / "docs" / "sample-report.html").read_bytes())

    def test_pickup_recording_separates_correct_skips_from_broken_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "reports"
            with redirect_stdout(io.StringIO()):
                code = demo.replay("pickup", out, min_with=1, min_delta=0, require_trigger_match=True)
            self.assertEqual(code, 1)
            xml = ElementTree.parse(out / "junit.xml")
            failed = [(c.get("classname"), c.get("name")) for c in xml.findall(".//testcase[failure]")]
            self.assertEqual(failed, [("claude", "format-ticket")])
            runs = read_json(out / "summary.json")["backends"]
            for backend, run in runs.items():
                self.assertEqual(run["triggers"], dict(calls=4, triggered=4, observed=6, unknown=0,
                                                       tp=4, fp=0, fn=0, tn=2))
                self.assertEqual(run["cases"]["format-ticket"]["with"]["passed"], 2 if backend == "codex" else 0)
