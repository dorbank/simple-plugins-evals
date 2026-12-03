import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import simple_plugins_evals as ev


SUITE = Path(__file__).resolve().parents[1] / "demo/tools/suite.json"


class MCPTests(unittest.TestCase):
    def test_clients_launch_a_working_server_only_in_the_enabled_arm(self):
        suite = ev.load_suite(SUITE)
        requests = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call",
             "params": {"name": "lookup_dispatch", "arguments": {"ticket": "RMA-2047"}}},
            {"id": 4, "method": "tools/call",
             "params": {"name": "lookup_dispatch", "arguments": {"ticket": "RMA-0000"}}},
        ]
        messages = "".join(json.dumps({"jsonrpc": "2.0", **req}) + "\n" for req in requests)
        for backend in ("codex", "claude"):
            for enabled in (True, False):
                with self.subTest(backend=backend, enabled=enabled), tempfile.TemporaryDirectory() as tmp:
                    trial = Path(tmp).resolve()
                    runtime = ev.Runtime(backend, backend, None, None)
                    target = suite.targets[backend] if enabled else None
                    command, env = ev.prepare_command(runtime, target, trial, trial, 15)
                    if backend == "claude":
                        self.assertIn("--strict-mcp-config", command)
                        self.assertEqual(env["ENABLE_CLAUDEAI_MCP_SERVERS"], "false")
                        servers = json.loads(command[command.index("--mcp-config") + 1])["mcpServers"]
                        if enabled:
                            self.assertEqual(set(servers), {"dispatch"})
                            self.assertIn("mcp__dispatch__*", command[command.index("--allowedTools") + 1])
                            self.assertNotIn("--disallowedTools", command)
                            config = servers["dispatch"]
                        else:
                            self.assertEqual(servers, {})
                            self.assertIn("mcp__*", command)
                    else:
                        prefix = "mcp_servers.dispatch."
                        config = {}
                        for option in command:
                            if option.startswith(prefix):
                                key, value = option[len(prefix):].split("=", 1)
                                config[key] = json.loads(value)
                        if enabled:
                            self.assertTrue(config["required"])
                        else:
                            self.assertEqual(config, {})
                    if not enabled:
                        self.assertFalse((trial / "tool").exists())
                        continue
                    self.assertEqual(config["args"], [str(trial / "tool/server.py")])
                    proc = subprocess.run(
                        [config["command"], *config["args"]], cwd=trial, env=env,
                        input=messages, text=True, capture_output=True, timeout=10, check=True,
                    )
                    responses = [json.loads(line) for line in proc.stdout.splitlines()]
                    self.assertEqual([item["id"] for item in responses], [1, 2, 3, 4])
                    init, listed, called, missing = [item["result"] for item in responses]
                    self.assertEqual(init["protocolVersion"], "2025-06-18")
                    self.assertEqual(listed["tools"][0]["name"], "lookup_dispatch")
                    self.assertEqual(json.loads(called["content"][0]["text"]),
                                     {"depot": "Alder Quay", "pickup_code": "KITE-6031"})
                    self.assertTrue(missing["isError"])

    def test_unavailable_server_is_a_setup_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "trace.jsonl"
            init = {"type": "system", "subtype": "init", "mcp_servers": [{"name": "dispatch", "status": "failed"}]}
            result = {"type": "result", "subtype": "success", "result": "No details available"}
            trace.write_text("\n".join(json.dumps(item) for item in (init, result)), encoding="utf-8")
            self.assertEqual(ev.terminal_event(trace, "claude"), result)
            with self.assertRaisesRegex(ValueError, "dispatch reported failed"):
                ev.terminal_event(trace, "claude", "dispatch")

    def test_manifest_validates_name_and_args(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = root / "tool"
            tool.mkdir()
            for field, value in [("name", "*"), ("command", ["python3"]), ("args", "./server.py")]:
                with self.subTest(field=field):
                    manifest = {"name": "dispatch", "command": "python3", field: value}
                    ev.write_json(tool / "tool.json", manifest)
                    with self.assertRaises(ValueError):
                        ev.load_target(root, root / "fixture", "tool", "tool", None)
