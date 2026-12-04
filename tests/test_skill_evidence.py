import json
from pathlib import Path
import tempfile
import unittest

from trigger_evidence import local_skill_uses, managed_uses


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.trace = Path(tmp.name) / "trace.jsonl"
        self.file = Path("/installed/support-policy/SKILL.md")

    def write(self, events):
        self.trace.write_text("".join(json.dumps(event) + "\n" for event in events))
        return self.trace

    def test_codex_attributes_only_reads_of_installed_skill(self):
        def run(command, end=True):
            item = {"id": "a", "type": "command_execution", "command": command, "exit_code": 0}
            events = [{"type": "item.started", "item": item}]
            if end:
                events.extend([{"type": "item.completed", "item": item}] * 2)
            events.append({"type": "turn.completed"})
            return local_skill_uses(self.write(events), "codex", {self.file: "support-policy"}, set())
        self.assertEqual(run(f"/bin/sh -lc 'cat {self.file}'"), ["read support-policy/SKILL.md"])
        self.assertEqual(run("rg --files --hidden -g '!.git'"), [])
        self.assertEqual(run(f"echo {self.file}"), [])
        self.assertEqual(run("cat /another/support-policy/SKILL.md"), [])
        self.assertIsNone(run("python3 go.py"))
        self.assertIsNone(run(f"cat {self.file}", end=False))

    def test_opaque_commands_do_not_hide_a_confirmed_read_in_either_order(self):
        def command(key, cmd, code=0):
            return {"type": "item.completed", "item": {"id": key, "type": "command_execution",
                                                       "command": cmd, "exit_code": code}}

        files = {self.file: "support-policy"}
        read = command("read", f"cat {self.file}")
        opaque = command("opaque", "python3 check.py")
        done = {"type": "turn.completed"}
        for events in ([opaque, read, done], [read, opaque, done], [read, read, opaque, done]):
            self.assertEqual(local_skill_uses(self.write(events), "codex", files, set()),
                             ["read support-policy/SKILL.md"])
        self.assertIsNone(local_skill_uses(self.write([opaque, done]), "codex", files, set()))
        failed = command("failed", f"cat {self.file}", 1)
        self.assertIsNone(local_skill_uses(self.write([failed, done]), "codex", files, set()))

    def test_claude_tool_blocks_preserve_positive_evidence_next_to_opaque_commands(self):
        opaque = {"type": "tool_use", "name": "Bash", "input": {"command": "python3 check.py"}, "id": "a"}
        read = {"type": "tool_use", "name": "Read", "input": {"file_path": str(self.file)}, "id": "b"}
        for blocks, expected in [([opaque], None), ([opaque, read], ["read support-policy/SKILL.md"]),
                                 ([read, opaque], ["read support-policy/SKILL.md"])]:
            events = [{"type": "assistant", "message": {"content": blocks}}, {"type": "result", "subtype": "success"}]
            self.assertEqual(local_skill_uses(self.write(events), "claude", {self.file: "support-policy"}, set()), expected)

    def test_claude_plugin_namespace_and_distinct_request_ids(self):
        def call(name, skill, request):
            return {"type": "tool_use", "name": name, "input": {"skill": skill}, "id": request}
        ours = call("Skill", "release:publish", "1")
        events = [{"type": "assistant", "message": {"content": [
            ours, ours, call("Skill", "other:publish", "2"),
            {"type": "text", "text": "Skill release:publish"}]}},
            {"type": "result", "subtype": "success"}]
        self.assertEqual(local_skill_uses(self.write(events), "claude", {self.file: "publish"}, {"release:publish"}),
                         ["Skill release:publish"])

    def test_managed_identity_fragments_controls_and_missing_events(self):
        def start(i, name, **extra):
            return {"contentBlockStart": {"contentBlockIndex": i, "start": {
                "toolUse": {"toolUseId": f"req-{i}", "name": name, **extra}}}}
        def delta(i, fragment):
            return {"contentBlockDelta": {"contentBlockIndex": i, "delta": {"toolUse": {"input": fragment}}}}
        def stop(i):
            return {"contentBlockStop": {"contentBlockIndex": i}}
        assistant = {"messageStart": {"role": "assistant"}}
        final = [assistant, {"messageStop": {"stopReason": "end_turn"}}]
        tool_end = {"messageStop": {"stopReason": "tool_use"}}
        calls = [assistant, start(0, "skills", type="server_tool_use"),
                 start(1, "skills", type="mcp_tool_use", serverName="elsewhere"),
                 delta(0, '{"skill_'), delta(1, '{"skill_name":"policy"}'), stop(1),
                 delta(0, 'name":"policy"}'), stop(0), tool_end, *final]
        self.assertEqual(managed_uses(self.write(calls), skill_name="policy"), ["skills policy"])
        self.assertEqual(managed_uses(self.trace, skill_name="other"), [])
        self.assertEqual(managed_uses(self.trace, server="elsewhere"), ["skills"])
        self.assertEqual(managed_uses(self.write(final), skill_name="policy"), [])
        self.assertIsNone(managed_uses(self.write(calls[:-1]), skill_name="policy"))
        self.assertIsNone(managed_uses(self.write([assistant, tool_end, *final]), skill_name="policy"))
        missing = [assistant, start(0, "skills"), delta(0, '{"skill_name":'), stop(0), tool_end, *final]
        self.assertIsNone(managed_uses(self.write(missing), skill_name="policy"))
        read = [assistant, start(0, "read"), delta(0, json.dumps({"path": str(self.file)})), stop(0), tool_end, *final]
        self.assertEqual(managed_uses(self.write(read), skill_name="policy", skill_path=str(self.file)), ["read policy/SKILL.md"])
        self.assertIsNone(managed_uses(self.trace, skill_name="policy"))
