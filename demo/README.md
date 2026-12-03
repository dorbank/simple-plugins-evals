# Demo guide

**Start with dispatch.** Run `python3 demo.py --open`. Two tickets need a depot and pickup code. The third only needs its ID formatted for a label. Show the observed calls and correct skips, then expand `format-ticket` to reveal why Claude Code's enabled answers failed the printer’s JSON check. [Recording](recordings/pickup.json) · [Tool guide](../docs/tools.md)

**Try the skill.** Run `python3 demo.py routing --open`. Expand `duplicate-charge` and compare both agents’ queue and urgency guesses with the values the support policy requires. [Recording](recordings/routing.json) · [Shared skill](skill/support-policy/SKILL.md)

**Show a CI failure that mattered.** In the first Release Desk plugin trial, Claude Code chose the right audience but put the JSON inside a Markdown code block. The publisher couldn't parse it. The suite caught that failure, and a clarified output instruction made the same check pass. Run `python3 demo.py release` to regrade the final recorded pair for each CLI. [First failure and revised instructions](../docs/tools.md)

**Run it live.** To repeat one pair per CLI, run the following from the repository root. The local code and checks are the same ones used to produce the recordings.

```sh
python3 simple_plugins_evals.py demo/portable.json --backend both --case duplicate-charge --runs 1
python3 simple_plugins_evals.py demo/tools/suite.json --backend both --case replacement-pickup --runs 1
```

For the file-writing version, use `demo/suite.json` with a local CLI. For a configured AgentCore Harness, use `demo/portable.json --backend agentcore`. [Dispatcher](project/) · [Managed setup](../docs/agentcore.md)
