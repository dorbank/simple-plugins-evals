# Demo guide

**Start with a ticket.** A duplicate charge sounds like a billing issue. The fictional support policy gives it the internal queue `cedar` and urgency `next-day`. Ask the audience which information they would need to route it correctly.

**Reveal the answers.** Run `python3 demo.py` from the repository root. Open the report, expand `duplicate-charge`, and compare the guesses to what each agent returned with the skill. The script regrades recorded final responses against the current checks. [Recording](recordings/routing.json) · [Shared skill](skill/support-policy/SKILL.md)

**Swap the skill for a tool.** Run `python3 demo.py pickup`. Reveal the two answers for ticket `RMA-2047`. The same evaluator now checks a depot and collection code held by the dispatch server. [Tool guide](../docs/tools.md)

**Show a CI failure that mattered.** In the first Release Desk plugin trial, Claude Code chose the right audience but put the JSON inside a Markdown code block. The publisher couldn't parse it. The suite caught that failure, and a clarified output instruction made the same check pass. Run `python3 demo.py release` to regrade the final recorded pair for each CLI. [First failure and revised instructions](../docs/tools.md)

**Run it live.** To repeat one pair per CLI, run the following from the repository root. The local code and checks are the same ones used to produce the recordings.

```sh
python3 simple_plugins_evals.py demo/portable.json --backend both --case duplicate-charge --runs 1
python3 simple_plugins_evals.py demo/tools/suite.json --backend both --case replacement-pickup --runs 1
```

For the file-writing version, use `demo/suite.json` with a local CLI. For a configured AgentCore Harness, use `demo/portable.json --backend agentcore`. [Dispatcher](project/) · [Managed setup](../docs/agentcore.md)
