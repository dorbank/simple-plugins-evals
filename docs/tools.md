# Does the dispatch tool help?

A customer has ticket `RMA-2047` and needs a pickup depot and code. The only copy of the dispatch ledger supplied to the agent lives behind the MCP server in the enabled arm. Both arms see the same question and start in an empty fixture. The checks look for the correct depot and code in the final answer. This lets an agent get credit for solving the task regardless of how it answers.

From the repo root, run one pair with an authenticated CLI.

```sh
python3 simple_plugins_evals.py demo/tools/suite.json --backend codex --case replacement-pickup
```

Use `--backend claude` for Claude Code or `--backend both` for a side-by-side comparison. Run `python3 demo.py pickup --open` to replay two pickup requests and a formatting-only control offline. [Suite](../demo/tools/suite.json) · [Dispatch server](../demo/tools/dispatch/server.py)

<a id="measure-tool-use"></a>

## Measure target use

Use `"expect_trigger": true` when the task needs the target and `false` for a control. The expectation stays with the grader. Every **enabled** trial with conclusive evidence contributes one decision. A required use is a TP, an unneeded use an FP, a missed use an FN, and a correct skip a TN. Each distinct request counts toward total uses. Multiple uses in the same trial still produce one decision.

| Target | Counted evidence |
| --- | --- |
| Local MCP server | A distinct request ID to the configured server in a completed Codex or Claude Code trace. A failed tool request still counts as a request. |
| Local skill | A Claude `Skill` request for the installed skill or an explicit read of that trial’s installed instruction file. Codex traces identify successful direct `cat`, supported `sed` reads, and successful reads through the nested macOS skill reader. |
| Native plugin | An invocation or instruction read attributed to an exported skill in the installed plugin. Plugin discovery, installation and hooks are outside this metric. |
| AgentCore | The named skill activation or an identified read of its configured instruction path. Remote MCP requests match the server identity in the stream. A plugin is evaluated through the skill published to the Harness. [Managed evidence](agentcore.md#trigger-counts) |

When the evaluator runs inside a macOS Codex workspace sandbox, the child CLI can discover skills but macOS can reject a second shell sandbox before it opens a file. For standalone skill trials the runner provides the same read-only MCP tool, `eval_files.read_file`, in both arms. The enabled arm serves the selected SKILL.md at its installed path, and the baseline has an empty file set. Codex must request the file to see the instructions. The trial JSON records `skill_reader` and the trace records individual requests. This transport covers the instruction file only. Tasks that need scripts or other files also require working execution tools.

Codex exposes skill instruction loads in its execution trace. Claude Code exposes invocations through its Skill tool and names plugin skills in the plugin namespace. [Codex skills](https://developers.openai.com/codex/skills/) · [Claude Code skills](https://code.claude.com/docs/en/skills)

A completed trace with no target use is a skip. An incomplete stream, opaque shell program or ambiguous skill read is unmeasured. Unmeasured trials are excluded from the decision counts and fail a required trigger gate with exit **2**. An observed FP or FN exits **1**. Unlabeled trials can still contribute observed uses. The output grader independently checks the final answer or workspace.

```sh
python3 simple_plugins_evals.py demo/tools/suite.json --backend both --runs 3 --min-with 1 --require-trigger-match
```

## Bring your own stdio server

Keep the tool and fixture in separate directories. Add a `tool.json` to the tool directory.

```json
{
  "name": "dispatch",
  "command": "python3",
  "args": ["./server.py"]
}
```

Set `"target": {"tool": "dispatch"}` in your suite, with the path relative to the suite file. Use letters, digits or hyphens in the server name. The runner copies the directory into the enabled trial and resolves arguments beginning with `./` against that copy. Commands run as argument lists. Use a server you trust to run under your account, and preinstall any dependencies it needs.

Codex requires the server to connect at startup. Claude Code uses strict MCP configuration, disables account connectors and preapproves tools from the named server. A failed startup is a trial error. The baseline receives an empty MCP configuration. A local trial is a quality test with trusted inputs. Use a separate machine or container if you need filesystem isolation from other host files. [Codex MCP configuration](https://developers.openai.com/codex/mcp) · [Claude Code MCP permissions](https://code.claude.com/docs/en/permissions#mcp)

Use `target.plugins` for native plugin skills. Claude Code’s plugin trials disable MCP servers, so evaluate a plugin’s MCP functionality with `target.tool`. For a managed AgentCore Harness, add a corresponding hosted MCP endpoint to the same suite under `agentcore.tool` and keep the prompts and checks identical. [AgentCore setup](agentcore.md)

## Try a native plugin

A feature release has reached 10% of customers. Should its release note go out to everyone? The Release Desk plugin supplies the publisher’s accepted channel and audience values. Codex installs it from a temporary marketplace and Claude Code loads its directory. Both use the same bundled skill and JSON check. AgentCore can evaluate the published skill separately through its Harness skill interface. [Plugin suite](../demo/plugins/suite.json) · [Plugin files](../demo/plugins/release-desk/)

```sh
python3 simple_plugins_evals.py demo/plugins/suite.json --backend both
```

The first live run caught a formatting bug. Claude Code picked the right audience and returned the following three lines, including the fences. The publisher’s JSON parser rejected them.

~~~~text
```json
{"channel": "cohort-bulletin", "visibility": "preview-members", "change_id": "EXP-1842"}
```
~~~~

We clarified in the prompt and skill that the publisher parses the entire reply as raw JSON. On the next run, both Codex and Claude Code passed with the plugin enabled and missed the check without it. Each backend ran one trial per arm. The grader stayed the same.

## Claude Code sign-in

For CI, set `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`. Each trial then gets a fresh CLI configuration directory. For local runs, you can also sign in with `claude auth login` using a recent Claude Code version that supports `--restricted`. The runner calls `claude auth status --json` on your profile before the first trial. The CLI handles the stored credential.

With stored sign-in, both arms use restricted mode, project-only settings, a fresh workspace, disabled memory loading and disabled session persistence. The CLI uses your normal profile to authenticate and can update its usual cache. The runner places an enabled skill in a temporary plugin so the CLI can load it explicitly. Personal skills and installed user plugins are excluded. Built-in features and organization-managed policies can still apply to both arms. [Claude Code authentication](https://code.claude.com/docs/en/authentication) · [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference)
