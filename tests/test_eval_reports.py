from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET

from eval_reports import gate_exit_code, write_reports
from simple_plugins_evals import arm_scores


class ReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name)
        self.trials = [
            {"case": "route", "arm": "without", "attempt": 1, "status": "fail", "seconds": 1,
             "checks": [{"type": "output_json", "passed": False,
                         "expected": {"queue": "cedar"}, "actual": {"queue": "billing"}}]},
            {"case": "route", "arm": "with", "attempt": 1, "status": "pass", "seconds": 2,
             "checks": [{"type": "output_json", "passed": True}], "artifacts": "trial"},
        ]
        (self.out / "trial").mkdir()
        (self.out / "trial" / "answer.txt").write_text("<script>example</script>" + "X" * 1000)

    def render(self, **gates):
        scores = arm_scores(self.trials)
        run = {"target": "support-policy", "model": None, "trials": self.trials,
               "cases": {"route": scores}, "overall": scores}
        summary = {"mode": "replay", "runs_per_arm": 1, "backends": {"codex": run},
                   "prompts": {"route": "Route <this> ticket."}}
        write_reports(self.out, summary, **gates)
        html = (self.out / "report.html").read_text()
        md = (self.out / "summary.md").read_text()
        xml = ET.parse(self.out / "junit.xml").getroot()
        return html, md, xml

    def test_replay_evidence_and_intentional_baseline_miss(self):
        html, md, xml = self.render(min_with=1, min_delta=1)
        self.assertIn("Recorded replay", html)
        self.assertIn('<details class="case" open>', html)
        self.assertIn("Route &lt;this&gt; ticket.", html)
        self.assertIn("Recorded trials regraded locally", md)
        self.assertIn("One trial per case and arm", html)
        self.assertIn("Gate passed", html)
        self.assertIn("| Codex | 0/1 | 1/1 | +100 pp |", md)
        self.assertIn("&lt;script&gt;example&lt;/script&gt;", html)
        self.assertIn("billing", html)
        self.assertIn("cedar", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("X" * 601, html)
        self.assertNotIn("example", md)
        self.assertEqual(xml.get("tests"), "1")
        self.assertEqual(xml.get("errors"), "0")
        self.assertEqual(xml.get("failures"), "0")

    def test_gate_failures_apply_per_case(self):
        self.trials[1]["status"] = "fail"
        html, md, xml = self.render(min_with=0.75, min_delta=0.25)
        self.assertIn("Gate failed", html)
        self.assertIn("change ≥ +25 pp", md)
        self.assertEqual(xml.get("failures"), "1")
        failure = xml.findtext(".//testcase/failure")
        self.assertIn("Enabled 0% below 75%", failure)
        self.assertIn("Change 0 pp below +25 pp", failure)

    def test_runtime_error_suppresses_delta_and_is_distinct_from_failure(self):
        self.trials[1].update(status="error", error="Tool failure\x00<example>")
        html, md, xml = self.render(min_with=1)
        self.assertIn("Run error", html)
        self.assertIn("| Codex | 0/1 | 1 error | Unavailable |", md)
        self.assertEqual(xml.get("failures"), "0")
        self.assertEqual(xml.get("errors"), "1")
        self.assertEqual(xml.findtext(".//testcase/error"), "Tool failure�<example>")

    def test_answer_symlinks_outside_output_directory_are_ignored(self):
        with tempfile.TemporaryDirectory() as other:
            secret = Path(other) / "private"
            secret.write_text("secret-other-file")
            folder = self.out / "symlink"
            folder.mkdir()
            (folder / "answer.txt").symlink_to(secret)
            self.trials[1]["artifacts"] = "symlink"
            html, _, _ = self.render()
        self.assertNotIn("secret-other-file", html)

    def test_cli_and_junit_accept_exact_decimals_at_delta_boundary(self):
        trials = [
            {"arm": arm, "status": "pass" if number < passed else "fail"}
            for arm, passed in (("without", 6), ("with", 7)) for number in range(10)
        ]
        row = arm_scores(trials)
        # The displayed delta is +10 pp and the raw float is just below 0.1.
        self.assertLess(row["delta"], 0.1)
        summary = {"backends": {"codex": {"cases": {"route": row}}}}
        self.assertEqual(gate_exit_code(summary, min_with=0.7, min_delta=0.1), 0)
        self.assertEqual(gate_exit_code(summary, min_delta=0.11), 1)
        trials[0]["status"] = "error"
        summary["backends"]["codex"]["cases"]["route"] = arm_scores(trials)
        self.assertEqual(gate_exit_code(summary, min_with=1), 2)


if __name__ == "__main__":
    unittest.main()
