# Simple Evals

Run the same task **with and without a skill or plugin** in Claude Code or Codex. Use one suite, the same acceptance checks, and a side-by-side report. Simple Evals runs the real CLIs and needs only Python’s standard library.

## Try the demo

Install Python 3.10+ and the CLI you want to test on macOS or Linux.

- **Codex:** Sign in with file-backed Codex credentials, or provide `OPENAI_API_KEY` or `CODEX_API_KEY` in your environment.
- **Claude Code:** Provide `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` in your environment. The runner starts with an isolated config directory, so a regular interactive login alone is insufficient.

```sh
git clone https://github.com/dorbank/simple-evals.git
cd simple-evals
python3 simple_evals.py demo/suite.json --backend codex --case duplicate-charge --runs 1
```

Change `--backend` to `claude` to repeat the experiment there, or use `both` for one report covering both tools. Each backend makes two live calls for this command. The full demo makes 30 calls per backend with the default of three trials per arm. The [demo project](demo/) is a small fictional support-ticket dispatcher.

To install the CLI locally, run `pip install .` from the checkout. You can then replace `python3 simple_evals.py` with `simple-evals`.

## Bring your own skill or plugin

Copy [the demo suite](demo/suite.json). Point `workspace` at a clean fixture and keep the target and expected answers outside it. Paths in the suite are relative to the suite file.

```json
{
  "workspace": "fixture",
  "target": {"skill": "skills/my-skill"},
  "runs": 3,
  "timeout_seconds": 120,
  "cases": [
    {
      "id": "weekly-report",
      "prompt": "Write the weekly report and save it as report.md.",
      "checks": [{"file_exists": "report.md"}]
    }
  ]
}
```

Use `"target": {"plugins": {"codex": "plugins/codex", "claude": "plugins/claude"}}` for native plugin bundles. Each directory uses its own runtime’s manifest. Include just one entry if you’re testing one backend. Use an optional `models` map to pin a model for each backend. For a single backend, `--model` overrides the suite.

| Check | What passes |
| --- | --- |
| `{"file_exists": "report.md"}` | The file exists inside the workspace. |
| `{"json_file": {"path": "result.json", "equals": {"ok": true}}}` | The output contains exactly that JSON value. |
| `{"output_contains": "Migration complete"}` | The agent’s final reply contains the given text. |
| `{"command": ["python3", "triage.py", "routing.json"]}` | The command exits zero from the trial workspace. |

Use the same prompt for the enabled run and baseline. Prefer a check that verifies the deliverable’s behavior. To check generated code independently, keep the verifier outside the writable trial workspace and invoke it by absolute path.

## How runs stay comparable

Every trial starts with a fresh copy of the fixture and a fresh CLI config directory. Within each backend, Simple Evals uses the same model, prompt, and checks for both arms. It installs the target only in the enabled arm and alternates which arm runs first. A backend’s delta is the change in its own pass rate with the target enabled.

The runner is designed for trusted, local fixtures and plugins. Codex runs with workspace write access, shell networking disabled, and account connectors disabled. Claude Code exposes file and skill tools, with Bash, MCP, and synced skills disabled. Use a shared file-based task if you want comparable tool access across backends. Verifier commands run locally with your user’s permissions. Use only commands you trust.

## Results and CI

The terminal report shows pass counts and deltas in percentage points. `.eval-results/` contains a JSON summary and per-trial traces, answers, and verifier logs. Setup failures and timeouts appear as errors and suppress the affected delta. Logs are ignored by Git because prompts and tool output can contain private data.

```sh
simple-evals path/to/suite.json --backend codex --min-with 0.67
```

The exit code is **0** for a completed suite that meets any requested threshold, **1** for a missed threshold, and **2** for an input or runtime error. Use `--out` to save a run to a new directory.

## Development

```sh
python3 -m unittest discover -s tests -v
```

The automated tests simulate CLI responses and make zero model calls. Simple Evals is an independent project released under the [MIT License](LICENSE).
