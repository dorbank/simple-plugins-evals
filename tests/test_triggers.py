import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from eval_reports import gate_exit_code, write_reports
from simple_plugins_evals import Case, Runtime, comparison, load_suite, observed_tool_calls, run_trial


class TriggerTests(unittest.TestCase):
    def test_live_grading_keeps_target_calls_independent_from_answer_checks(self):
        root = Path(__file__).resolve().parents[1]
        suite = load_suite(root / "demo/tools/suite.json")
        control = next(case for case in suite.cases if case.expect_trigger is False)

        def agent(runtime, target, trial, workspace, logs, prompt, timeout, *, skill_reader=False):
            self.assertFalse(skill_reader)
            events = [{"type": "item.completed", "item": {"type": "mcp_tool_call", "id": "1",
                       "server": target.name, "tool": "lookup_dispatch"}}, {"type": "turn.completed"}]
            (logs / "trace.jsonl").write_text("\n".join(json.dumps(event) for event in events))
            return '{"ticket":"RMA-2047"}', None

        with patch("simple_plugins_evals.run_local_agent", side_effect=agent), tempfile.TemporaryDirectory() as tmp:
            trial = run_trial(suite, control, 1, "with", Runtime("codex", "codex", None, None), Path(tmp))
        self.assertEqual(trial["status"], "pass")
        self.assertEqual(trial["tool_calls"], ["lookup_dispatch"])
        run = comparison("dispatch", None, [control], [trial])
        self.assertEqual(run["triggers"]["fp"], 1)

    def test_completed_traces_count_distinct_requests_to_the_target(self):
        item = {"type": "mcp_tool_call", "id": "request-1", "server": "dispatch", "tool": "lookup"}
        codex = [{"type": "item.started", "item": item}, {"type": "item.completed", "item": item},
                 {"type": "item.completed", "item": {**item, "id": "request-2"}},
                 {"type": "item.completed", "item": {**item, "server": "elsewhere", "id": "request-3"}}]
        block = {"type": "tool_use", "id": "request-1", "name": "mcp__dispatch__lookup"}
        claude = [{"type": "assistant", "message": {"content": [block, {**block, "id": "request-2"}]}},
                  {"type": "assistant", "message": {"content": [block, {**block, "name": "mcp__dispatch2__lookup"}]}}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.jsonl"
            for backend, stream, terminal in [
                ("codex", codex, {"type": "turn.completed"}),
                ("claude", claude, {"type": "result", "subtype": "success"}),
            ]:
                with self.subTest(backend=backend):
                    path.write_text("\n".join(json.dumps(event) for event in stream))
                    self.assertIsNone(observed_tool_calls(path, backend, "dispatch"))
                    path.write_text(path.read_text() + "\n" + json.dumps(terminal))
                    self.assertEqual(observed_tool_calls(path, backend, "dispatch"), ["lookup", "lookup"])
                    self.assertEqual(observed_tool_calls(path, backend, "unused"), [])
                    path.write_text("truncated line\n" + path.read_text())
                    self.assertIsNone(observed_tool_calls(path, backend, "dispatch"))

    def test_false_positives_and_negatives_fail_ci_and_missing_evidence_is_an_error(self):
        cases = [Case("needs-tool", "lookup", [{"output_contains": "ok"}], True),
                 Case("control", "format only", [{"output_contains": "ok"}], False)]
        trials = []
        for case in cases:
            for attempt, calls in enumerate((["lookup", "lookup"], []), 1):
                for arm in ("with", "without"):
                    trial = dict(case=case.id, attempt=attempt, arm=arm, status="pass", checks=[{"type": "output_contains", "passed": True}])
                    if arm == "with":
                        trial["tool_calls"] = calls
                    trials.append(trial)

        def summary():
            return {"runs_per_arm": 2, "backends": {"codex": comparison("dispatch", None, cases, trials)}}

        run = summary()
        self.assertEqual(run["backends"]["codex"]["triggers"],
                         dict(calls=4, triggered=2, observed=4, unknown=0, tp=1, fp=1, fn=1, tn=1))
        self.assertEqual(gate_exit_code(run, min_with=1), 0)
        self.assertEqual(gate_exit_code(run, require_trigger_match=True), 1)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_reports(out, run, require_trigger_match=True)
            self.assertEqual(ElementTree.parse(out / "junit.xml").getroot().get("failures"), "2")
            self.assertIn("| Codex | 4 | 2/4 | 1 | 1 | 1 | 1 | 0 |", (out / "summary.md").read_text())
            del trials[0]["tool_calls"]
            missing = summary()
            self.assertEqual(gate_exit_code(missing, require_trigger_match=True), 2)
            self.assertEqual(missing["backends"]["codex"]["triggers"]["unknown"], 1)
            self.assertEqual(missing["backends"]["codex"]["triggers"]["fn"], 1)
            write_reports(out, missing, require_trigger_match=True)
            self.assertEqual(ElementTree.parse(out / "junit.xml").getroot().get("errors"), "1")
