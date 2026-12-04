# Simple Plugins Evals

Compare task pass rates with a skill, plugin, or MCP tool disabled and enabled. Get observed trigger counts, false positives, false negatives, an HTML comparison, and Markdown, JSON and JUnit output for CI.

## Example output

| Capability | Agent | Baseline passes | Enabled passes | Uses | Triggered trials | TP | FP | FN | TN |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Routing skill | Codex | 1/6 | 6/6 | 5 | 5/6 | 5 | 0 | 0 | 1 |
| Routing skill | Claude Code | 1/6 | 6/6 | 5 | 5/6 | 5 | 0 | 0 | 1 |
| Dispatch MCP tool | Codex | 2/6 | 6/6 | 4 | 4/6 | 4 | 0 | 0 | 2 |
| Dispatch MCP tool | Claude Code | 2/6 | 4/6 | 4 | 4/6 | 4 | 0 | 0 | 2 |
| Release Desk plugin | Codex | 1/2 | 2/2 | 1 | 1/2 | 1 | 0 | 0 | 1 |
| Release Desk plugin | Claude Code | 1/2 | 2/2 | 1 | 1/2 | 1 | 0 | 0 | 1 |

These are **56 recorded trials** across both arms. Trigger decisions use the enabled arm. TP is a required use, FP an unnecessary use, FN a missed use, and TN a correct skip. Each trial gets one decision regardless of how many times the target ran.

| Acceptance check | What the agents did |
| --- | --- |
| **Skill** · Route a duplicate charge to `cedar` with `next-day` urgency. | Both baseline replies chose `billing`. Codex read the policy’s `SKILL.md` and Claude Code invoked `support-policy`. Both then returned the required JSON. Both skipped the skill when asked to copy `OAK-104`. |
| **MCP** · Return depot `Alder Quay` and code `KITE-6031` for ticket RMA-2047. | Both agents found the values with dispatch enabled. On the formatting control, both correctly skipped dispatch, but Claude Code wrapped its JSON in Markdown and failed both enabled trials. |
| **Plugin** · Produce a publication record for a 10% rollout. | Both used the plugin’s `prepare-release-note` skill and returned `cohort-bulletin` and `preview-members`. Both skipped it when asked to copy a release ID. |

[Routing report](https://github.com/dorbank/simple-plugins-evals/releases/download/v0.6.0/routing.html) · [Dispatch report](https://github.com/dorbank/simple-plugins-evals/releases/download/v0.6.0/sample-report.html) · [Release Desk report](https://github.com/dorbank/simple-plugins-evals/releases/download/v0.6.0/release-desk.html) · [Recorded answers and observations](demo/recordings/)

## Replay locally

```sh
git clone https://github.com/dorbank/simple-plugins-evals.git
cd simple-plugins-evals
python3 demo.py routing --open
python3 demo.py pickup --open
python3 demo.py release --open
```

Requires Python 3.10+ on macOS or Linux. Replays run offline. Omit `--open` in CI. On AgentCore, the runner reads Harness stream events and measures a plugin through its published skill. The table above contains live Codex and Claude Code recordings. [AgentCore setup and evidence](docs/agentcore.md#trigger-counts)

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

Start a new session and ask **“Evaluate the support-policy skill.”** The evaluator recommends four trial agents and asks how many to run on the current CLI. Each agent is one fresh invocation. Each CLI handles a duplicate charge and a reference-copy control with the skill disabled and enabled. The report shows the answers, which checks passed, and when the skill was used. If Codex restricts shell networking, the evaluator requests permission to reach the model service before starting the trials.

When the named skill has no suite, the evaluator reads its instructions and relevant repo examples, creates a minimal fixture and saves a reusable suite under `evals/<skill-name>/`. It proposes ordinary tasks, boundary cases and near-miss controls, with expected trigger decisions and outcome checks for both arms. It explains the recommended budget and waits for your choice before live trials. Six agents can cover three cases once on one backend. Twelve can repeat those cases twice. You can give a budget in the first prompt.

To compare both agents, ask **“Evaluate support-policy on Codex and Claude Code.”** To inspect saved answers offline, ask **“Replay the recorded routing demo.”** In Claude Code you can also invoke `/simple-plugins-evals:evaluate-plugin`.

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

AgentCore integration tests cover the SDK request and streamed activation evidence using a local transport. Live managed trials use your configured Harness.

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

For generated suites, challenge each grader with a valid alternative and record any remaining assumption or unscored deliverable in the case's optional `grading_note`. Offline preflight and reports surface the note alongside the checks. Reports give separate verdicts for activation and task pass rates. A confirmed use establishes activation even when other local tool activity is opaque. An ambiguous trace with no confirmed use leaves activation unmeasured.

Each local trial gets a fresh workspace. Codex and token-authenticated Claude runs also get a fresh config directory. Native Claude sign-in uses restricted mode and a trial-local plugin for the skill. Managed trials use a new session and actor. The target is enabled in one arm, and trial order alternates across repetitions. Pin each backend’s model with the suite’s `models` map, or use `--model` for one backend.

## Use it in CI

To reproduce the label regression offline, run the recorded suite with both gates. The trigger check passes. The command exits **1** because Claude Code missed the label's output requirement. The JUnit report identifies `claude / format-ticket`.

```sh
python3 demo.py pickup --min-with 1 --require-trigger-match --out results/pickup
```

Label a case that needs the target with `"expect_trigger": true` and a control with `false`. Add `--require-trigger-match` to fail CI on an unnecessary or missed activation. An inconclusive required observation exits **2**. [What counts as a trigger](docs/tools.md#measure-target-use)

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

Pushes and pull requests run tests and a credential-free replay. To evaluate the current capability against fresh model responses, choose **Actions → Live eval → Run workflow** and select a backend and committed suite. Live CI defaults to one repetition per arm with a ceiling of 12 total agents. The six-case bundled suite uses all 12. Adjust the workflow inputs for a different suite or sampling depth. The runner rejects an over-budget plan before any model calls. This smoke test gates trigger matches, enabled outcomes and regressions; inspect per-case deltas to judge improvement. Configure the repo secret `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` for its CLI. For AgentCore, configure GitHub OIDC and the repository variables `AGENTCORE_ROLE_ARN`, `AGENTCORE_HARNESS_ARN`, and `AWS_REGION`. Both workflows save comparison artifacts. [CI workflow](.github/workflows/tests.yml) · [Live workflow](.github/workflows/live.yml)

Local skills, plugins, MCP servers, and verifier commands should be trusted. For an independent code verifier, keep it outside the writable fixture. Reports include prompts and excerpts of answers. Review them before sharing your own workloads.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Tests run locally without model calls. Install the optional AgentCore extra to include the real SDK transport test. Install the runner with `pip install .` to use `simple-plugins-evals` from another checkout. [MIT license](LICENSE)
