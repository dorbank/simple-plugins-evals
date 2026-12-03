# Demo

This demo measures whether giving an agent a support routing policy improves the records it writes. Five fictional tickets cover duplicate billing, a tenant-wide lockout, a single-user lockout, a data export, and a feature request.

- [Project fixture](project/) contains the dispatcher that reads the agent’s JSON output.
- [Shared skill](skill/support-policy/SKILL.md) supplies the routing policy to the enabled arm of either backend.
- [Suite](suite.json) defines identical prompts and expected output for both tools.

From the repository root, run one pair against a configured backend:

```sh
python3 simple_evals.py demo/suite.json --backend codex --case duplicate-charge --runs 1
python3 simple_evals.py demo/suite.json --backend claude --case duplicate-charge --runs 1
```

The expected answers use invented queue names, which makes the policy’s contribution visible. This demo checks the eval wiring and a narrowly scoped behavior. Use real tasks and comparable outcomes when estimating the value of a skill for your team.
