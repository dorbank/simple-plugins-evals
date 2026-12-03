---
name: support-policy
description: Classify fictional support tickets into queues and urgency levels, including requests to route a support ticket.
---

# Support ticket routing

Use the following precedence rules:

1. Any missing, duplicate, or incorrect charge goes to `cedar` with urgency `next-day`.
2. If every user is locked out, route to `birch` with urgency `immediate`. If one user is locked out, route to `birch` with urgency `standard`.
3. Requests to export or delete personal data go to `maple` with urgency `next-day`.
4. Send feature requests and all other cases to `spruce` with urgency `standard`.

When asked to create a routing file, write `routing.json` with just the string fields `queue` and `urgency`.
