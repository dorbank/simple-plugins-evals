# Simple Plugins Evals

Ask `Evaluate the <skill-name> skill` in Codex CLI or Claude Code, then choose how many trials to run. The plugin tests the same tasks with and without the skill and tells you **when the agent used it** and **whether it helped**. You can also evaluate plugins and MCP tools.

## Quickstart

### 1. Install once for your CLI

Start with Python 3.10+ on macOS or Linux. Sign in to the CLI you want to test, then run its two install commands in your terminal.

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

### 2. Ask from your project

Start a fresh `codex` or `claude` session in your project and try the bundled example.

> Evaluate the support-policy skill.

For your own skill, replace `support-policy` with its name. The evaluator reuses a matching suite. If it can’t find one, it reads the skill and repo examples, creates test cases and checks, and saves them in your project for the next run. The plugin creates the evaluation folders for you.

### 3. Choose your trial budget

The evaluator asks **“How many trial agents should I run?”** and recommends a number based on the cases. For the bundled demo, reply **“4”**. That covers routing a duplicate charge (use the skill) and copying a reference number (skip it). Each request runs once with the skill and once without it.

A trial is one fresh agent invocation. Six trials can cover three cases once in both conditions. Twelve can repeat those cases twice. You can also include the budget in your first message. Live trials use the CLI you’re chatting in and need access to its model service. Your CLI may ask permission to launch them.

## What you get

| Question | What the report shows |
| --- | --- |
| Did the agent use the skill at the right time? | Expected uses, correct skips, unnecessary uses, and missed uses. If the trace leaves a decision unknown, it’s marked unmeasured. |
| Did it improve the work? | Pass counts with and without the skill, plus which cases improved, regressed, or stayed the same. Both conditions use the same prompts and checks. |
| Can I see why? | Expand a case in the HTML report to inspect the prompt, acceptance checks, and paired replies. Grading notes identify assumptions or requested work left unscored. |

In the full six-case **recorded** routing example, Codex used the skill on all five routing tasks and skipped it on the copy task. Task passes went from **1/6 to 6/6**. On the duplicate charge, the baseline guessed `billing` with `high` urgency. With the skill, it returned the policy’s required `cedar` and `next-day`. [Recorded routing answers](demo/recordings/routing.json)

The chat gives you a summary and a link to the HTML report. Each run also saves Markdown for CI summaries, JSON results for analysis, and JUnit XML for test dashboards.

To compare the two CLIs, ask **“Evaluate support-policy on Codex and Claude Code.”** To explore the recorded example offline, ask **“Replay the recorded routing demo.”** Claude Code also supports `/simple-plugins-evals:evaluate-plugin`.

## Recorded examples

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

Replays run offline. Omit `--open` in CI.

From a checkout, use the suite check to preview a run. It validates the selected cases, fixture, and target configuration, including relative MCP script paths, and prints the trial count. It runs offline without starting an agent or a verifier.

```sh
python3 simple_plugins_evals.py demo/plugins/suite.json --backend all --runs 1 --check
```

The installable workflow and separate static check draw on [PluginEval](https://github.com/wshobson/agents/blob/main/docs/plugin-eval.md). For grading, start from a failure you saw in a trace and encode the observable requirement. The pass-rate change in this project comes from applying that check to both arms. [Trace-based evals](https://github.com/wshobson/agents/blob/main/evals/README.md#trace-based-evals)

## Run the evaluator from a checkout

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

To author a suite by hand, copy an example, point `workspace` at your fixture, and keep the capability and grading data outside it. Paths are relative to the suite. A portable case can be as small as this one.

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
