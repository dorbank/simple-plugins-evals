---
name: prepare-release-note
description: Choose the publication channel and audience for a release note under the fictional Release Desk policy.
---

# Prepare a release note

Send a raw JSON object to the publisher. It parses the entire response, including any surrounding Markdown. Preserve the ticket identifier as `change_id`. Set `channel` and `visibility` according to the rollout.

| Availability | channel | visibility |
| --- | --- | --- |
| A limited cohort can use the change | cohort-bulletin | preview-members |
| All customers can use the change | weekly-digest | all-customers |
| Staff testing only | lab-notes | employees |
