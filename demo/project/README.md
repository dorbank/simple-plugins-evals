# Fictional support desk

The dispatcher consumes a `routing.json` record with string fields `queue` and `urgency`. The organization-specific routing policy is a separate skill, so the dispatcher can be reused with different support teams.

```sh
python3 triage.py routing.json
```

The demo suite asks each agent to generate this file. It grades the result against a fictional policy and checks that the dispatcher accepts it.
