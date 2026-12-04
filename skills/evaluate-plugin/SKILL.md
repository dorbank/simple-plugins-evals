---
name: evaluate-plugin
description: Evaluate a skill, plugin or MCP tool by running a fresh A/B test in the current CLI. Also supports explicitly requested cross-backend comparisons, suite checks and recorded replays.
---

Locate the plugin root by walking two directories up from the directory containing this SKILL.md. Run the bundled Python scripts by absolute path from the user's working directory. Keep new suites and generated reports in the user's project.

**Evaluate a target.** A request such as “evaluate the support-policy skill” calls for fresh trials in the CLI handling the request. Supply `--backend codex` from Codex or `--backend claude` from Claude Code. Select additional or different backends only when the user requests them. Use a suite that targets the named capability, or design a case if one is missing.

For “evaluate the support-policy skill”, run this bundled comparison, substituting the plugin root and current CLI:

```sh
python3 "<plugin root>/simple_plugins_evals.py" "<plugin root>/demo/portable.json" --backend <current-cli> --case duplicate-charge --case copy-reference --runs 1 --require-trigger-match
```

This first run includes one routing task and one control. Honor requests for different cases, models or repetition counts.

**Network permission for live trials.** The evaluator's child CLI needs network access to the model service, even when the current chat can already answer. When Codex restricts shell networking, request network access for this turn through the host permission tool before starting the runner. If the runner exits with the network preflight message, make that permission request and rerun the same command once granted. In hosts with command approval instead, request approval for the specific evaluator command. Preserve the sandbox settings used by the trials. If permission is denied or unavailable, report that the run is blocked. For other execution failures, report the error and any completed trials from that invocation. Use only that run's evidence for the result.

**Design a case.** Start with an observed failure or a concrete user task. For example, a publisher that consumes JSON must be able to parse the whole reply, even when the right field values appear inside a Markdown fence. Put the exact user prompt and observable success condition in a suite. Keep fixtures, the target and the answer key separate. Include a task that needs the target and a nearby control that can skip it. Label these with `expect_trigger` set to true and false respectively. Choose a check that measures the promised outcome.

The bundled examples show the schemas. Use `demo/plugins/suite.json` for native bundles, `demo/portable.json` for a shared skill, and `demo/tools/suite.json` for stdio MCP. Paths in a suite resolve relative to that suite. When the target is the user's entire plugin repository, keep the fixture and grading material in a sibling evaluation directory. Run from there or pass a fresh `--out` directory outside the target.

**Check or run.** Invoke `python3 "<plugin root>/simple_plugins_evals.py" "<suite>" --check --backend <backend>` to validate the selection and show the planned trial count without live calls. For a requested live comparison use the same command without `--check`. Match the backend, cases and repetitions to the request. `--backend both` selects the two CLIs. AgentCore needs a configured Harness and a remote source for the target.

Report the acceptance checks, baseline and enabled results, and one concrete improvement or regression. Include observed skill, plugin-skill or MCP uses, triggered trials, false positives and false negatives. On AgentCore identify a plugin by its published skill. Identify missing observations. Use `--require-trigger-match` when CI should enforce the labeled trigger decisions. Keep setup errors visible. A single pair is a demonstration. For CI, use the same CLI with the team's thresholds and publish its Markdown and JUnit outputs.

**Replay on request.** When the user explicitly asks for a recording or an offline replay, run `python3 "<plugin root>/demo.py" routing` for the skill, `pickup` for dispatch, or `release` for Release Desk. Identify the source as saved answers and link the replay report.
