---
name: support-policy
description: Look up the queue and urgency for a fictional support ticket. For billing errors (including duplicate charges), lockouts, personal data requests, and feature requests, read the routing rules in this SKILL.md before assigning a queue.
---

# Support ticket routing

Use the following precedence rules:

1. Any missing, duplicate, or incorrect charge goes to `cedar` with urgency `next-day`.
2. If every user is locked out, route to `birch` with urgency `immediate`. If one user is locked out, route to `birch` with urgency `standard`.
3. Requests to export or delete personal data go to `maple` with urgency `next-day`.
4. Send feature requests and all other cases to `spruce` with urgency `standard`.

When asked to create a routing file, write `routing.json` with just the string fields `queue` and `urgency`.
