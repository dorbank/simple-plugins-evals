# Simple Plugins Evals

What changes when you give an agent one skill, plugin, or tool? Run the same task twice, grade both answers with the same checks, and open them side by side. Use the HTML report for a demo and the same results as a CI gate.

A customer was charged twice. Codex routed the ticket to `billing` with `high` urgency. Claude Code chose `billing` with `medium` urgency. The support team's policy calls for `cedar` and `next-day`. With the routing skill enabled, **both agents returned the required pair**.

[![Recorded comparison of Codex and Claude Code on five support tickets](docs/comparison.png)](https://github.com/dorbank/simple-plugins-evals/releases/download/v0.3.0/sample-report.html)

## Try it in 30 seconds

From a fresh clone, run the demo with Python 3.10+ on macOS or Linux. It regrades real, recorded responses. It needs no installation, account, or API key.

```sh
git clone https://github.com/dorbank/simple-plugins-evals.git
cd simple-plugins-evals
python3 demo.py --open
```

Expand **duplicate-charge** in the report to see the prompt, expected JSON, and both agents’ answers. Omit `--open` on a headless machine. In this run, each agent went from **0/5 to 5/5** on five fictional tickets, with one trial per case and arm. The invented queue names make policy access easy to demonstrate. Use repeated trials on your own tasks to estimate the effect in production. [Download the standalone HTML report](https://github.com/dorbank/simple-plugins-evals/releases/download/v0.3.0/sample-report.html)

For a second demo, run `python3 demo.py pickup`. The customer has a ticket number. With the dispatch tool enabled, both agents found the depot **Alder Quay** and the pickup code **KITE-6031**. Without it, both said they couldn't find the record. [Recorded replies](demo/recordings/pickup.json) · [MCP tool and suite](docs/tools.md)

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
python3 simple_evals.py demo/plugins/suite.json --backend all --runs 1 --check
```

The installable workflow and separate static check draw on [PluginEval](https://github.com/wshobson/agents/blob/main/docs/plugin-eval.md). For grading, start from a failure you saw in a trace and encode the observable requirement. The pass-rate change in this project comes from applying that check to both arms. [Trace-based evals](https://github.com/wshobson/agents/blob/main/evals/README.md#trace-based-evals)

## Run it live

```sh
python3 simple_evals.py demo/portable.json --backend both --case duplicate-charge --runs 1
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

```sh
python3 simple_evals.py demo/portable.json --backend codex --runs 3 \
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

Tests run locally without model calls. Install the optional AgentCore extra to include the real SDK transport test. Install the runner with `pip install .` to use `simple-plugins-evals` from another checkout. The original `simple-evals` command remains available. [MIT license](LICENSE)
