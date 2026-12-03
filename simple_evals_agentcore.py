"""Run prompt-only trials against an existing Amazon Bedrock AgentCore Harness."""

from contextlib import closing
from dataclasses import dataclass
import json
import os
import re
from uuid import uuid4


def validate_source(config, kind):
    if kind not in ("skill", "tool") or not isinstance(config, dict) or set(config) != {kind}:
        raise ValueError("agentcore must specify one remote source matching target.skill or target.tool")
    source = config[kind]
    if not isinstance(source, dict):
        raise ValueError(f"agentcore.{kind} must be an object")
    if kind == "skill":
        if len(source) != 1 or not source.keys() <= {"git", "s3", "awsSkills"}:
            raise ValueError("agentcore.skill needs one Harness skill source (git, s3, or awsSkills)")
        provider, location = next(iter(source.items()))
        if not isinstance(location, dict):
            raise ValueError(f"agentcore.skill.{provider} must be an object")
        if provider == "git" and not str(location.get("url", "")).startswith("https://"):
            raise ValueError("agentcore.skill.git requires an HTTPS url")
        if provider == "s3" and not str(location.get("uri", "")).startswith("s3://"):
            raise ValueError("agentcore.skill.s3 requires an S3 uri")
    else:
        tool_config = source.get("config")
        remote = tool_config.get("remoteMcp") if isinstance(tool_config, dict) else None
        if (source.get("type") != "remote_mcp" or not source.get("name")
                or not isinstance(remote, dict) or not str(remote.get("url", "")).startswith("https://")):
            raise ValueError("agentcore.tool needs a named remote_mcp tool with an HTTPS config.remoteMcp.url")


def validate_fixture(workspace, cases):
    if any(next(iter(check)) not in ("output_json", "output_contains")
           for case in cases for check in case.checks):
        raise ValueError("AgentCore grades final replies with output_json or output_contains. See demo/portable.json")
    if any(item.name != ".gitkeep" or not item.is_file() or item.is_symlink() or item.stat().st_size
           for item in workspace.iterdir()):
        raise ValueError("AgentCore needs an empty workspace and self-contained case prompts. See demo/portable.json")


def read_turn(stream, trace):
    """Keep only the assistant's last, completed message after any tool interactions."""
    chunks = []
    role = None
    stop = None
    usage = None
    for event in stream:
        trace.write(json.dumps(event, default=str) + "\n")
        for key in ("validationException", "internalServerException", "runtimeClientError"):
            if key in event:
                raise ValueError(f"AgentCore {key}: {event[key].get('message', 'see trace.jsonl')}")
        if "messageStart" in event:
            role = event["messageStart"]["role"]
            chunks = []
            stop = None
        elif "contentBlockDelta" in event and role == "assistant":
            delta = event["contentBlockDelta"]["delta"]
            if "text" in delta:
                chunks.append(delta["text"])
        elif "messageStop" in event:
            stop = event["messageStop"]["stopReason"]
        elif "metadata" in event:
            usage = event["metadata"].get("usage")
    if role != "assistant" or stop not in ("end_turn", "stop_sequence"):
        raise ValueError(f"AgentCore did not complete an assistant reply ({stop or 'incomplete stream'})")
    return "".join(chunks), usage


@dataclass
class Harness:
    client: object
    arn: str
    source: dict
    model: str | None
    model_override: str | None
    timeout: int
    aws_errors: tuple
    backend = "agentcore"

    def invoke(self, prompt, enabled, logs):
        session_id = str(uuid4())
        kind, source = next(iter(self.source.items()))
        request = {
            "harnessArn": self.arn,
            "runtimeSessionId": session_id,
            "actorId": session_id,
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
            "timeoutSeconds": self.timeout,
            "skills" if kind == "skill" else "tools": [source] if enabled else [],
        }
        if self.model_override:
            request["model"] = {"bedrockModelConfig": {"modelId": self.model_override}}
        try:
            with (logs / "trace.jsonl").open("w", encoding="utf-8") as trace:
                response = self.client.invoke_harness(**request)
                with closing(response["stream"]) as stream:
                    answer, usage = read_turn(stream, trace)
        except self.aws_errors as error:
            raise ValueError(f"AgentCore invocation failed: {error}") from error
        (logs / "answer.txt").write_text(answer, encoding="utf-8")
        return answer, usage


def check_defaults(harness, source):
    if harness["status"] != "READY":
        raise ValueError(f"Harness status is {harness['status']}. Wait for READY before running the suite")
    if "skill" in source and harness["skills"]:
        # AWS appends invoke-time skills to the ones installed at creation.
        raise ValueError("Use an eval Harness with no default skills so the baseline cannot load the skill")
    if "tool" in source:
        target = source["tool"]
        for tool in harness["tools"]:
            remote = tool.get("config", {}).get("remoteMcp", {})
            if tool.get("name") == target["name"] or remote.get("url") == target["config"]["remoteMcp"]["url"]:
                raise ValueError("Remove the target tool from Harness defaults so it is exclusive to the enabled arm")


def connect(source, model, timeout):
    arn = os.environ.get("AGENTCORE_HARNESS_ARN", "")
    match = re.fullmatch(r"arn:[^:]+:bedrock-agentcore:([a-z0-9-]+):[0-9]{12}:harness/([A-Za-z0-9_-]+)", arn)
    if not match:
        raise ValueError("Set AGENTCORE_HARNESS_ARN to an existing SigV4 Harness ARN")
    try:
        import boto3
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError as error:
        raise ValueError("Install the AgentCore adapter with pip install '.[agentcore]'") from error
    aws_errors = (BotoCoreError, ClientError)
    # Do not replay a potentially billable invocation after a connection failure.
    config = Config(connect_timeout=min(timeout, 10), read_timeout=timeout,
                    retries={"mode": "standard", "total_max_attempts": 1})
    try:
        session = boto3.Session(region_name=match[1])
        with closing(session.client("bedrock-agentcore-control", config=config)) as control:
            harness = control.get_harness(harnessId=match[2])["harness"]
        check_defaults(harness, source)
        client = session.client("bedrock-agentcore", config=config)
    except aws_errors as error:
        raise ValueError(f"Cannot connect to AgentCore Harness: {error}") from error
    model_config = next(iter(harness.get("model", {}).values()), {})
    return Harness(client, arn, source, model or model_config.get("modelId"), model, timeout, aws_errors)
