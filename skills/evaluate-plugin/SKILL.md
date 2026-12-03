---
name: evaluate-plugin
description: Design, check or run paired evaluations that measure how enabling a skill, plugin or MCP tool changes task outcomes on Codex, Claude Code or AgentCore. Also use for the recorded Simple Plugins Evals demo.
---

Locate the plugin root by walking two directories up from the directory containing this SKILL.md. Run the bundled Python scripts by absolute path from the user's working directory. Keep new suites and generated reports in the user's project.

**Try the demo.** For a walkthrough, run `python3 "<plugin root>/demo.py" release`. This regrades recorded answers offline. Use `routing` for a shared skill or `pickup` for an MCP tool. Return the printed HTML report path and show what changed in one pair.

**Design a case.** Start with an observed failure or a concrete user task. For example, a publisher that consumes JSON must be able to parse the whole reply, even when the right field values appear inside a Markdown fence. Put the exact user prompt and observable success condition in a suite. Keep fixtures, the target and the answer key separate. Include a task that needs the target and a nearby control that can skip it. Label these with `expect_trigger` set to true and false respectively. Choose a check that measures the promised outcome.

The bundled examples show the schemas. Use `demo/plugins/suite.json` for native bundles, `demo/portable.json` for a shared skill, and `demo/tools/suite.json` for stdio MCP. Paths in a suite resolve relative to that suite. When the target is the user's entire plugin repository, keep the fixture and grading material in a sibling evaluation directory. Run from there or pass a fresh `--out` directory outside the target.

**Check or run.** Invoke `python3 "<plugin root>/simple_plugins_evals.py" "<suite>" --check --backend <backend>` to validate the selection and show the planned trial count without live calls. For a requested live comparison use the same command without `--check`. Match the backend, cases and repetitions to the request. `--backend both` selects the two CLIs. AgentCore needs a configured Harness and a remote source for the target.

Report the acceptance checks, baseline and enabled results, and one concrete improvement or regression. Include observed skill, plugin-skill or MCP uses, triggered trials, false positives and false negatives. On AgentCore identify a plugin by its published skill. Identify missing observations. Use `--require-trigger-match` when CI should enforce the labeled trigger decisions. Keep setup errors visible. A single pair is a demonstration. For CI, use the same CLI with the team's thresholds and publish its Markdown and JUnit outputs.
