import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import simple_plugins_evals as ev
from trigger_evidence import local_skill_uses


class NestedSkillReaderTests(unittest.TestCase):
    def test_same_tool_in_both_arms_only_serves_enabled_instructions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "policy"
            source.mkdir()
            (source / "SKILL.md").write_text("policy body")
            (source / "private.txt").write_text("unrelated")
            target = ev.Target(source, "skill", "policy")
            runtime = ev.Runtime("codex", "codex", None, None)
            for arm in ("with", "without"):
                trial = root / arm
                cmd, _ = ev.prepare_command(runtime, target if arm == "with" else None, trial, trial,
                                            10, skill_reader=True)
                settings = {key.rsplit(".", 1)[1]: json.loads(value) for arg in cmd
                            if arg.startswith("mcp_servers.eval_files.")
                            for key, value in [arg.split("=", 1)]}
                path = trial / "home/.codex/skills/policy/SKILL.md"
                requests = [{"id": 1, "method": "tools/list"}]
                for i, name in enumerate((path, source / "private.txt", path.parent / "../policy/SKILL.md"), 2):
                    requests.append({"id": i, "method": "tools/call",
                                     "params": {"name": "read_file", "arguments": {"path": str(name)}}})
                stream = "".join(json.dumps({"jsonrpc": "2.0", **r}) + "\n" for r in requests)
                run = subprocess.run([settings["command"], *settings["args"]], input=stream, text=True,
                                     capture_output=True, check=True, timeout=5)
                listed, read, unrelated, traversal = [json.loads(line)["result"] for line in run.stdout.splitlines()]
                self.assertEqual([t["name"] for t in listed["tools"]], ["read_file"])
                self.assertEqual(read["isError"], arm == "without")
                if arm == "with":
                    self.assertEqual(read["content"][0]["text"], "policy body")
                self.assertTrue(unrelated["isError"])
                self.assertTrue(traversal["isError"])

    def test_evidence_requires_successful_read_of_exact_installed_file(self):
        path = Path("/trial/home/.codex/skills/policy/SKILL.md")
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "trace.jsonl"
            def evidence(server="eval_files", requested=path, error=False):
                item = {"type": "mcp_tool_call", "id": "read", "server": server, "tool": "read_file",
                        "arguments": {"path": str(requested)}, "status": "completed",
                        "result": {"isError": error, "content": [{"type": "text", "text": "result"}]}}
                events = [{"type": "item.completed", "item": item}, {"type": "turn.completed"}]
                trace.write_text("".join(json.dumps(e) + "\n" for e in events))
                return local_skill_uses(trace, "codex", {path: "policy"}, {"policy"}, skill_reader=True)
            self.assertEqual(evidence(), ["read policy/SKILL.md"])
            self.assertEqual(evidence(server="another"), [])
            self.assertEqual(evidence(requested=Path("/other/SKILL.md")), [])
            self.assertIsNone(evidence(error=True))
