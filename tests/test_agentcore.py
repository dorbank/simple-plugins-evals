import io
import json
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from zlib import crc32

import simple_plugins_evals as runner
import simple_plugins_evals_agentcore as managed


DEMO = Path(__file__).resolve().parents[1] / "demo" / "portable.json"
HARNESS = "arn:aws:bedrock-agentcore:us-west-2:123456789012:harness/Support-0123456789"


class Stream(list):
    def close(self):
        pass


class Client:
    def __init__(self, stop="end_turn", enabled_answer=None):
        self.requests = []
        self.stop = stop
        self.enabled_answer = enabled_answer or {"queue": "cedar", "urgency": "next-day"}

    def invoke_harness(self, **request):
        self.requests.append(request)
        answer = self.enabled_answer if request.get("skills") else {"queue": "other", "urgency": "next-day"}
        events = []
        if request.get("skills"):
            entry = request["skills"][0]["git"]["path"].split("/")[-1]
            params = json.dumps({"skill_name": entry})
            events.extend([
                {"messageStart": {"role": "assistant"}},
                {"contentBlockStart": {"contentBlockIndex": 0, "start": {"toolUse": {
                    "toolUseId": "call-1", "name": "skills", "type": "server_tool_use"}}}},
                {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"toolUse": {"input": params[:8]}}}},
                {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"toolUse": {"input": params[8:]}}}},
                {"contentBlockStop": {"contentBlockIndex": 0}},
                {"messageStop": {"stopReason": "tool_use"}},
            ])
        events.extend([
            {"messageStart": {"role": "assistant"}},
            {"contentBlockDelta": {"delta": {"text": json.dumps(answer)}}},
            {"messageStop": {"stopReason": self.stop}},
            {"metadata": {"usage": {"outputTokens": 20}}},
        ])
        return {"stream": Stream(events)}


class AgentCoreTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("boto3"), "optional AgentCore SDK")
    def test_sdk_decodes_fragmented_skill_use_from_wire_events(self):
        from botocore.eventstream import EventStream
        from botocore.parsers import EventStreamJSONParser
        from botocore.session import Session

        def frame(event):
            kind, data = next(iter(event.items()))
            headers = bytearray()
            for name, value in [(b":message-type", b"event"), (b":event-type", kind.encode()),
                                (b":content-type", b"application/json")]:
                headers.extend(bytes([len(name)]) + name + b"\x07" + struct.pack(">H", len(value)) + value)
            body = json.dumps(data).encode()
            prelude = struct.pack(">II", 16 + len(headers) + len(body), len(headers))
            message = prelude + struct.pack(">I", crc32(prelude)) + headers + body
            return message + struct.pack(">I", crc32(message))

        events = Client().invoke_harness(skills=[{"git": {"path": "skills/support-policy"}}])["stream"]
        shape = Session().get_service_model("bedrock-agentcore").operation_model("InvokeHarness").output_shape
        class Transport:
            def stream(self):
                for event in events:
                    message = frame(event)
                    yield message[:12]
                    yield message[12:]

        stream = EventStream(Transport(), shape.members["stream"], EventStreamJSONParser(), "InvokeHarness")
        with tempfile.TemporaryDirectory() as directory:
            trace = Path(directory) / "trace.jsonl"
            with trace.open("w") as log:
                answer, _ = managed.read_turn(stream, log)
            self.assertEqual(json.loads(answer)["queue"], "cedar")
            self.assertEqual(runner.managed_uses(trace, skill_name="support-policy"), ["skills support-policy"])

    def harness(self, client, source=None):
        return managed.Harness(client, HARNESS, source or runner.load_suite(DEMO).agentcore,
                               "test-model", "test-model", 120, ())

    def run_cli(self, stop, path=DEMO, enabled_answer=None):
        client = Client(stop, enabled_answer)
        suite = runner.load_suite(path)
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "report"
            args = ["simple-plugins-evals", str(path), "--backend", "agentcore", "--case", suite.cases[0].id,
                    "--runs", "1", "--min-with", "1", "--require-trigger-match", "--out", str(out)]
            harness = self.harness(client, suite.agentcore)
            with patch.object(sys, "argv", args), patch.object(managed, "connect", return_value=harness), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = runner.main()
            comparison = runner.read_json(out / "summary.json")["backends"]["agentcore"]
        return code, comparison, client.requests

    def test_managed_pair_shares_grader_and_isolates_policy(self):
        code, comparison, requests = self.run_cli("end_turn")
        self.assertEqual(code, 0)
        self.assertEqual(comparison["overall"]["delta"], 1)
        self.assertEqual(comparison["triggers"]["tp"], 1)
        self.assertEqual(comparison["triggers"]["unknown"], 0)
        self.assertEqual(requests[0]["skills"], [])
        self.assertEqual(requests[1]["skills"], [runner.load_suite(DEMO).agentcore["skill"]])
        self.assertEqual(requests[0]["messages"], requests[1]["messages"])
        self.assertEqual(requests[0]["model"], {"bedrockModelConfig": {"modelId": "test-model"}})
        self.assertNotEqual(requests[0]["runtimeSessionId"], requests[1]["runtimeSessionId"])
        self.assertNotEqual(requests[0]["actorId"], requests[1]["actorId"])

    def test_plugin_suite_maps_only_the_published_skill_to_agentcore(self):
        path = DEMO.parent / "plugins" / "suite.json"
        suite = runner.load_suite(path)
        for local in ("codex", "claude"):
            self.assertEqual(suite.targets[local].kind, "plugin")
            self.assertTrue((suite.targets[local].path / f".{local}-plugin/plugin.json").is_file())
        skill_path = "demo/plugins/release-desk/skills/prepare-release-note"
        self.assertTrue((DEMO.parents[1] / skill_path / "SKILL.md").is_file())
        answer = {"channel": "cohort-bulletin", "visibility": "preview-members", "change_id": "EXP-1842"}
        code, comparison, requests = self.run_cli("end_turn", path, answer)
        self.assertEqual(code, 0)
        self.assertEqual(comparison["overall"]["delta"], 1)
        self.assertEqual(comparison["triggers"]["tp"], 1)
        self.assertEqual(comparison["triggers"]["unknown"], 0)
        self.assertEqual(comparison["target"], "release-desk (published plugin skill)")
        self.assertEqual(requests[0]["skills"], [])
        self.assertEqual(requests[1]["skills"][0]["git"]["path"], skill_path)

    def test_truncated_stream_suppresses_delta(self):
        code, comparison, _ = self.run_cli("max_iterations_exceeded")
        self.assertEqual(code, 2)
        self.assertIsNone(comparison["overall"]["delta"])
        self.assertEqual(comparison["trials"][0]["status"], "error")

    def test_disconnect_after_tool_call_or_final_text_is_an_error(self):
        for events in (
            [{"validationException": {"message": "invalid skill"}}],
            [{"messageStart": {"role": "assistant"}}, {"messageStop": {"stopReason": "tool_use"}}],
            [{"messageStart": {"role": "assistant"}}, {"contentBlockDelta": {"delta": {"text": "half"}}}],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                managed.read_turn(events, io.StringIO())

    def test_rejects_preinstalled_skill_and_tool_alias(self):
        skill = runner.load_suite(DEMO).agentcore
        with self.assertRaisesRegex(ValueError, "no default skills"):
            managed.check_defaults({"status": "READY", "skills": [skill["skill"]]}, skill)
        tool = {"type": "remote_mcp", "name": "policy", "config": {"remoteMcp": {"url": "https://example.com/mcp"}}}
        with self.assertRaisesRegex(ValueError, "exclusive"):
            managed.check_defaults({"status": "READY", "tools": [dict(tool, name="alias")]}, {"tool": tool})
        managed.check_defaults({"status": "READY", "tools": []}, {"tool": tool})

    def test_managed_tools_attach_only_to_enabled_arm(self):
        source = {"tool": {"type": "remote_mcp", "name": "lookup",
                           "config": {"remoteMcp": {"url": "https://example.com/mcp"}}}}
        client = Client()
        harness = self.harness(client, source)
        with tempfile.TemporaryDirectory() as directory:
            for enabled in (False, True):
                harness.invoke("Look it up", enabled, Path(directory))
        self.assertEqual(client.requests[0]["tools"], [])
        self.assertEqual(client.requests[1]["tools"], [source["tool"]])

    def test_local_files_are_never_silently_graded_for_cloud_trials(self):
        suite = runner.load_suite(DEMO)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            with self.assertRaisesRegex(ValueError, "final replies"):
                managed.validate_fixture(workspace, [runner.Case("file", "read", [{"file_exists": "x"}])])
            (workspace / "data.txt").touch()
            with self.assertRaisesRegex(ValueError, "empty workspace"):
                managed.validate_fixture(workspace, suite.cases)

    @unittest.skipUnless(find_spec("boto3"), "optional AgentCore SDK")
    def test_real_sdk_serializes_preflight_and_invocation(self):
        import boto3
        from botocore.awsrequest import AWSResponse

        session = boto3.Session(region_name="us-west-2", aws_access_key_id="test", aws_secret_access_key="test")
        requests = []

        def respond(model, params, **kwargs):
            requests.append(model.name)
            if model.name == "GetHarness":
                reply = {"harness": {"status": "READY", "skills": [], "tools": [],
                                     "model": {"bedrockModelConfig": {"modelId": "configured-model"}}}}
            else:
                reply = Client().invoke_harness(**json.loads(params["body"]))
            return AWSResponse(None, 200, {}, None), reply

        # Keep botocore validation and serialization; replace only the HTTP call.
        session.events.register("before-call.*.*", respond)
        with patch.object(boto3, "Session", return_value=session), \
                patch.dict("os.environ", AGENTCORE_HARNESS_ARN=HARNESS), tempfile.TemporaryDirectory() as folder:
            harness = managed.connect(runner.load_suite(DEMO).agentcore, None, 120)
            self.assertEqual(harness.model, "configured-model")
            for enabled in (False, True):
                answer, _ = harness.invoke("ticket", enabled, Path(folder))
                self.assertEqual(json.loads(answer)["queue"], "cedar" if enabled else "other")
        self.assertEqual(requests, ["GetHarness", "InvokeHarness", "InvokeHarness"])
