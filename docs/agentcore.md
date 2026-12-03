# Run the same ticket on a managed agent

The portable suite puts the ticket in the prompt and grades the agent’s final JSON reply. Local clients load the policy from the checkout. Amazon Bedrock AgentCore Harness fetches it from the repository for the enabled arm. Use an existing SigV4 Harness with a neutral system prompt, a clean environment and no default skills. The caller needs `bedrock-agentcore:GetHarness`, `bedrock-agentcore:InvokeHarness` and `bedrock-agentcore:InvokeAgentRuntime` scoped to the Harness. [AWS caller permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html#harness-execution-role-policy)

From the repository root, install the optional SDK into a virtual environment. Set the ARN to your own Harness and use your usual AWS credentials. The adapter reads the region from the ARN.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[agentcore]'
export AGENTCORE_HARNESS_ARN='arn:aws:bedrock-agentcore:REGION:ACCOUNT:harness/ID'

simple-plugins-evals demo/portable.json --backend agentcore --case duplicate-charge --runs 1
```

This makes two billable invocations. For one report across all three agents, sign in to the local CLIs and change `--backend agentcore` to `--backend all`. Each arm gets its own session and memory actor. The runner uses the Harness’s configured model. To override it with a Bedrock model, set `models.agentcore` in the suite.

## Trigger counts

```sh
simple-plugins-evals demo/portable.json --backend agentcore --case duplicate-charge --case copy-reference --runs 1 --require-trigger-match
simple-plugins-evals demo/plugins/suite.json --backend agentcore --case staged-rollout --case copy-release-id --runs 1 --require-trigger-match
```

Each command makes four invocations. The runner reconstructs assistant tool requests from `contentBlockStart`, the input fragments in `contentBlockDelta`, and `contentBlockStop`. It deduplicates by `toolUseId` and requires a completed assistant turn. Remote MCP uses match `serverName`. The built-in `skills` request matches its `skill_name` argument to the target. [Harness stream format](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-get-started.html) · [AWS request identity fields](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_HarnessToolUseBlockStart.html) · [Strands skill activation](https://strandsagents.com/docs/api/python/strands.vended_plugins.skills.agent_skills/)

For a standalone skill, the expected name defaults to the local skill directory name. Set `agentcore.skill_name` to override this or identify a plugin’s published skill. If the Harness reads instructions directly, set `agentcore.skill_path` to its exact absolute `SKILL.md` path. Both fields configure the grader locally. The invocation sends only the skill source to AWS. Ambiguous requests and incomplete evidence stay unmeasured.

## Create a demo Harness if needed

Choose a supported region and an execution role that trusts AgentCore and can invoke the model. Scope the role’s trust policy to your account and Harness ARNs. These commands use the current AWS CLI and your configured AWS region. [Execution role setup](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html)

```sh
export HARNESS_EXECUTION_ROLE_ARN='arn:aws:iam::ACCOUNT:role/ROLE'
export AGENTCORE_HARNESS_ARN="$(aws bedrock-agentcore-control create-harness \
  --harness-name SimplePluginsEvals \
  --execution-role-arn "$HARNESS_EXECUTION_ROLE_ARN" \
  --memory '{"disabled":{}}' \
  --max-iterations 8 --max-tokens 2048 --timeout-seconds 120 \
  --query harness.arn --output text)"
aws bedrock-agentcore-control get-harness \
  --harness-id "${AGENTCORE_HARNESS_ARN##*/}" \
  --query 'harness.[status,failureReason]' --output text
```

Repeat the status command until it reports `READY`. If creation fails, inspect `failureReason`. Then run the one-ticket command above. Creating and deleting resources is a separate step from evaluating them. When finished with a Harness you created specifically for this demo, you can remove it with `aws bedrock-agentcore-control delete-harness --harness-id "${AGENTCORE_HARNESS_ARN##*/}"`.

## Configure your own suite

Use an empty local workspace and a self-contained prompt. AgentCore runs in its own filesystem. Shared checks can match reply text with `output_contains` or parse the entire reply with `output_json`. To compare a local skill against its published copy, add a remote skill source alongside the ordinary target.

```json
{
  "target": {"skill": "skill/support-policy"},
  "agentcore": {"skill": {"git": {
    "url": "https://github.com/dorbank/simple-plugins-evals",
    "path": "demo/skill/support-policy"
  }}}
}
```

Git sources fetch from the published repository. Publish local skill edits before comparing them. For reproducible CI, a version-specific S3 directory can hold the exact skill snapshot under test, for example `{"s3":{"uri":"s3://YOUR-BUCKET/skills/COMMIT/support-policy/"}}`. The Harness execution role must be able to read it. AgentCore appends invoked skills to its configured defaults, so the adapter checks that the Harness starts with an empty skill list. [AWS skill sources](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-skills.html)

## Compare a plugin’s portable behavior

```sh
simple-plugins-evals demo/plugins/suite.json --backend all --case staged-rollout --runs 1
```

The Release Desk suite grades the same publication record on all three backends. Codex and Claude Code load their native plugin bundles. The Harness fetches the plugin’s published `prepare-release-note` skill through `agentcore.skill`. Its result measures the policy in that skill. Native manifest loading and plugin hooks are specific to the local clients. [Release Desk suite](../demo/plugins/suite.json)

## Compare a hosted MCP tool

For a local stdio MCP target, configure its hosted HTTPS equivalent under `agentcore.tool`. Use the same implementation and tool data for the local and remote transports. Set the tool’s name to match the local manifest, and keep the tool off the Harness defaults. This snippet assumes you have deployed an MCP server at the specified URL.

```json
{
  "target": {"tool": "tools/lookup"},
  "agentcore": {"tool": {
    "type": "remote_mcp",
    "name": "lookup",
    "config": {"remoteMcp": {"url": "https://YOUR-HOST/mcp"}}
  }}
}
```

Each successful trial saves the final assistant reply and the stream trace alongside the shared check results. An incomplete stream, execution limit or AWS error produces an error and suppresses the affected delta. [InvokeHarness API](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_InvokeHarness.html)
