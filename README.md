# Simple Plugins Evals

What changes when you give an agent one skill, plugin, or tool? Run the same task twice, grade both answers with the same checks, and open them side by side. Use the HTML report for a demo and the same results as a CI gate.

## Example output

Does a dispatch tool help an agent find a replacement without getting in the way of a simpler task? We gave Codex and Claude Code two pickup tickets and one label to format. Each agent tried every task twice with the tool disabled (baseline) and twice with it enabled. These are the results from all **24 recorded trials**.

| Task | Acceptance checks on the final answer | Codex baseline | Codex enabled | Claude Code baseline | Claude Code enabled |
| --- | --- | ---: | ---: | ---: | ---: |
| Find pickup for RMA-2047 | Contains both `Alder Quay` and `KITE-6031` | 0/2 | 2/2 | 0/2 | 2/2 |
| Find pickup for RMA-8192 | Contains both `Fennel Yard` and `TERN-8104` | 0/2 | 2/2 | 0/2 | 2/2 |
| Format a ticket label | Entire reply parses as JSON equal to `{"ticket":"RMA-2047"}` | 2/2 | 2/2 | 2/2 | **0/2** |
| **Trials passing every check** | | **2/6** | **6/6** | **2/6** | **4/6** |

Codex gained **66.7 percentage points** in overall pass rate. Claude Code gained **33.3 points**, with a regression on the label. Both enabled Claude replies wrapped the right JSON in a Markdown code fence. Both failed the raw-JSON check for the label printer. [Recorded replies and target calls](demo/recordings/pickup.json)

**Did the tool trigger when it should?** Each agent had four enabled trials that needed a lookup and two that only needed formatting. The runner counted requests to the dispatch server in each CLI trace. Multiple requests in one trial count as one trigger decision.

| Backend | Tool calls | Enabled trials with a call | Correct calls (TP) | Unneeded calls (FP) | Missed calls (FN) | Correct skips (TN) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Codex | 4 | 4/6 | 4 | 0 | 0 | 2 |
| Claude Code | 4 | 4/6 | 4 | 0 | 0 | 2 |

Both agents skipped dispatch on the label task every time. This is why the report checks the tool decision and the final answer independently. The zero false positives and false negatives describe these six enabled trials per agent. [Download the standalone report](https://github.com/dorbank/simple-plugins-evals/releases/download/v0.5.0/sample-report.html)

## Try it in 30 seconds

From a fresh clone, run the demo with Python 3.10+ on macOS or Linux. It regrades the recorded answers and tool calls offline.

```sh
git clone https://github.com/dorbank/simple-plugins-evals.git
cd simple-plugins-evals
python3 demo.py --open
```

Expand **format-ticket** to see the expected JSON, both agents’ replies and the observed calls. Omit `--open` on a headless machine. For the shared routing skill, run `python3 demo.py routing`. For the Release Desk plugin, run `python3 demo.py release`.

[![Dispatch report showing task pass rates, observed tool use and acceptance checks](docs/comparison.png)](https://github.com/dorbank/simple-plugins-evals/releases/download/v0.5.0/sample-report.html)

## Install the evaluator as a plugin

Install from the project's GitHub marketplace. The plugin bundles the Python runner, recorded demos, and a shared `evaluate-plugin` skill. You can start in another project's directory with Python 3.10+ and your usual CLI.

**Codex**

```sh
codex plugin marketplace add dorbank/simple-plugins-evals
codex plugin add simple-plugins-evals@plugin-evals
```

**Claude Code**

```sh
claude plugin marketplace add dorbank/simple-plugins-evals
claude plugin install simple-plugins-evals@plugin-evals
```

Start a new session and ask **“Use the evaluate-plugin skill to replay the Release Desk demo and show me the failed baseline check.”** In Claude Code you can also use `/simple-plugins-evals:evaluate-plugin`. For your own plugin, try **“Turn this publishing failure into a regression case and check the suite for Codex and Claude Code.”** The skill uses the same runner and report formats as CI. AgentCore remains a remote evaluation target.

The suite check is also available directly from a checkout. It validates the selected cases, fixture, and target configuration, including relative MCP script paths, and prints the trial count. It runs offline without starting an agent or a verifier.

```sh
python3 simple_plugins_evals.py demo/plugins/suite.json --backend all --runs 1 --check
```

The installable workflow and separate static check draw on [PluginEval](https://github.com/wshobson/agents/blob/main/docs/plugin-eval.md). For grading, start from a failure you saw in a trace and encode the observable requirement. The pass-rate change in this project comes from applying that check to both arms. [Trace-based evals](https://github.com/wshobson/agents/blob/main/evals/README.md#trace-based-evals)

## Run it live

```sh
python3 simple_plugins_evals.py demo/portable.json --backend both --case duplicate-charge --runs 1
```

This makes four calls, one per arm on each local CLI. Select `codex` or `claude` to make just two. With a configured Amazon Bedrock AgentCore Harness, `--backend agentcore` runs the same pair remotely and `--backend all` puts all three in one report.

| Backend | What to configure |
| --- | --- |
| Codex | Install Codex CLI and sign in with file-backed credentials, or set `CODEX_API_KEY` for CI. |
| Claude Code | Sign in on a current CLI with restricted mode, or set `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`. |
| AgentCore | Install `python -m pip install '.[agentcore]'` in a virtual environment. Set `AGENTCORE_HARNESS_ARN` and configure AWS credentials for a ready SigV4 Harness. [Setup and permissions](docs/agentcore.md) |

The shared routing and pickup examples were exercised live on Codex and Claude Code. AgentCore integration tests exercise the real AWS SDK request path and streamed response handling with a local transport. A live managed run requires your Harness.

## Choose a starting point

| What you want to measure | Example | What gets graded |
| --- | --- | --- |
| A shared skill | [Support routing](demo/portable.json) | The JSON reply matches the team's policy. Runs on all three backends. |
| A native plugin | [Release Desk](demo/plugins/suite.json) | A staged rollout gets the right audience and a machine-readable publication record. The CLIs load the plugin. AgentCore loads its published skill. |
| An MCP tool | [Replacement pickup](demo/tools/suite.json) | The answer includes values obtainable from dispatch. Use stdio for local CLIs and a hosted equivalent for AgentCore. |
| A change on disk | [Dispatcher fixture](demo/suite.json) | The local agent writes the expected JSON and the dispatcher accepts it. |

Copy a suite, point `workspace` at your fixture, and keep the capability and grading data outside it. Paths are relative to the suite. A portable case can be as small as this one.

```json
{
  "workspace": "empty",
  "target": {"skill": "skill/support-policy"},
  "cases": [{
    "id": "duplicate-charge",
    "prompt": "A customer was charged twice. Use the routing policy if available. Return only queue and urgency as JSON.",
    "checks": [{"output_json": {"equals": {"queue": "cedar", "urgency": "next-day"}}}]
  }]
}
```

Use `target.plugins` to map `codex` and `claude` to their native bundles. Use `target.tool` for a directory containing a stdio server manifest. For managed runs, add the corresponding `agentcore.skill` or `agentcore.tool` source. AgentCore evaluates self-contained prompts and final replies. [Tool configuration](docs/tools.md) · [Managed configuration](docs/agentcore.md)

| Check | Condition for a pass |
| --- | --- |
| `output_json` | The entire final reply parses as JSON and equals the expected value. |
| `output_contains` | The final reply contains the specified text. |
| `file_exists` | The requested file exists inside the trial workspace. |
| `json_file` | A workspace file contains the expected JSON. |
| `command` | A trusted command exits zero in the trial workspace. |

Each local trial gets a fresh workspace. Codex and token-authenticated Claude runs also get a fresh config directory. Native Claude sign-in uses restricted mode and a trial-local plugin for the skill. Managed trials use a new session and actor. The target is enabled in one arm, and trial order alternates across repetitions. Pin each backend’s model with the suite’s `models` map, or use `--model` for one backend.

## Use it in CI

To reproduce the label regression offline, run the recorded suite with both gates. The trigger check passes. The command exits **1** because Claude Code missed the label's output requirement. The JUnit report identifies `claude / format-ticket`.

```sh
python3 demo.py pickup --min-with 1 --require-trigger-match --out results/pickup
```

For your own local MCP tool suite, label lookup cases with `"expect_trigger": true` and control cases with `false`. Add `--require-trigger-match` to fail CI on any observed false positive or false negative. Missing required trace evidence exits **2**. Skill, plugin and AgentCore reports show task impact and mark trigger counts as unmeasured. [Trigger measurement](docs/tools.md#measure-tool-use)

For a live pass-rate gate on a skill, run the following.

```sh
python3 simple_plugins_evals.py demo/portable.json --backend codex --runs 3 \
  --min-with 0.66 --min-delta 0 --out results
```

Both thresholds apply **to every case on every selected backend**. Here at least two of three enabled trials must pass on each case, and the enabled pass rate must match or exceed baseline. Exit **0** means the gates passed, **1** means a gate missed, and **2** means a setup or execution error. An errored arm suppresses the affected delta. Choose a fresh directory for `--out` or omit it for a new run under `.eval-results/`.

- `report.html` is a self-contained comparison with expandable evidence.
- `summary.md` goes directly into a GitHub Actions job summary.
- `junit.xml` records missed gates as failures and incomplete comparisons as errors.
- `summary.json` contains per-trial outcomes, checks, and usage when available. Live trial directories hold the full trace and final answer.

Pushes and pull requests run tests and a credential-free replay. To evaluate the current capability against fresh model responses, choose **Actions → Live eval → Run workflow** and select a backend. Configure the repo secret `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` for its CLI. For AgentCore, configure GitHub OIDC and the repository variables `AGENTCORE_ROLE_ARN`, `AGENTCORE_HARNESS_ARN`, and `AWS_REGION`. Both workflows save comparison artifacts. [CI workflow](.github/workflows/tests.yml) · [Live workflow](.github/workflows/live.yml)

Local skills, plugins, MCP servers, and verifier commands should be trusted. For an independent code verifier, keep it outside the writable fixture. Reports include prompts and excerpts of answers. Review them before sharing your own workloads.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Tests run locally without model calls. Install the optional AgentCore extra to include the real SDK transport test. Install the runner with `pip install .` to use `simple-plugins-evals` from another checkout. [MIT license](LICENSE)
