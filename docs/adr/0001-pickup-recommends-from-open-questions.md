---
status: accepted
date: 2026-12-28
issue: "lucashinhand/cc-dashboard-monorepo#910"
---

# /pickup plays the ticket back, then recommends a mode from its open questions

`/pickup` grilled by default, which cost founder time on tickets that already said enough. The part that builds trust is the playback: seeing that the agent has understood. So `/pickup` now always plays the ticket back with its recommendations for anything left open, then offers grill me, grill with docs, or plan and implement.

The recommendation takes the first rule that applies:

1. A major decision worth an ADR: grill with docs, whatever the count.
2. More than three open questions, or any without a good recommendation: grill me.
3. Otherwise: plan and implement.

The agent works out the questions itself from the ticket, code and docs, because a ticket rarely lists everything it leaves open. The playback states what the agent would do and asks nothing. Asking belongs to a grilling.

## Considered options

- **Grill on anything open.** Safest, but most tickets leave something open, so little time would be saved.
- **Count only.** Quick, but one lasting decision could pass without discussion or a record.
- **Recommend by difficulty or risk.** A hard change can be fully settled and an easy one can hide a major decision. Risk decides supervision, which is a separate question.

## Consequences

- Choosing plan and implement accepts the recommendations in the playback. It never approves the plan: code still waits for explicit approval.
- Three is a judgement, not a measurement. Change it if pickups are grilled too often or too little.
