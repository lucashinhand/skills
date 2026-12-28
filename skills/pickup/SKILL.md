---
name: pickup
description: Pick up a ticket and start a working session. Invoked via /pickup with a GitHub issue — by number or description — and optional mode (grill-me or grill-with-docs). Reads the issue, grounds in the relevant codebase, plays the ticket back with its recommendations, then offers grill me, grill with docs, or plan and implement, with one recommended. Use when starting work on a new ticket or issue.
---

# /pickup <issue> [grill-me|grill-with-docs]

1. Read the GitHub issue by number, or search by description.
2. Ground yourself in the codebase. When the ticket spans more than a handful of reads, send Explore agents, using the repository's subagent policy (model and effort) where it defines one.
3. Work out the open questions yourself, from the ticket, the code and the docs. Keep only genuine ones: looking further can't settle them, and the answer changes what gets built.
4. Play the ticket back, even when a mode was named. Keep it short and readable, one or two sentences for each part and each recommendation. Leave the detail for the plan. Ask nothing in the playback:
   - **Goal:** the outcome, and why we are doing it.
   - **Today:** what happens now, with evidence.
   - **Scope:** what is in and what is out.
   - **Biggest assumption**
   - **Main risk**
   - **How we'll know it worked**
   - **Recommendations:** what you would do about each open question, at a high level. State each as a choice you'd make, not as a question. If you can't recommend something, say what is undecided and why.
5. Always show all three choices, with one recommended and one reason. If a mode was named, start it without asking again. Otherwise ask how to proceed, using the harness's question tool or plain text:
   - **Grill me:** human steer for this session only.
   - **Grill with docs:** human steer worth recording in an ADR for future sessions.
   - **Plan and implement:** there is enough here. Say in the option that choosing it accepts your recommendations.
6. If the user corrects the playback, restate what changed, redo the recommendation and ask again.
7. Run the chosen mode. Questions belong in a grilling and nowhere else:
   - **Grill me:** run the `grilling` skill on the open questions.
   - **Grill with docs:** run `grilling` together with `domain-modeling`. The repository's own conventions win: if its glossary is in `CONTEXT.md` or `CONTEXT-MAP.md`, use those instead of `GLOSSARY.md` and `GLOSSARY-MAP.md`, and if it keeps superseded ADRs, don't delete them.
   - **Plan and implement:** go straight to the plan.

   If `grilling` or `domain-modeling` is missing or won't start, say so and point the user to `/setup-lucashinhand-skills`.

Every mode ends in a plan. Choosing a mode is not approval to build: write no code until the user explicitly approves the plan. If planning changed anything in the playback, or left something undecided, say so when you ask for approval.

## Which to recommend

Take the first that applies. Judge by what is undecided, never by how hard the change looks.

1. **Grill with docs:** any open question is a major decision worth an ADR, however few there are.
2. **Grill me:** there are more than three open questions, or any you have no good recommendation for.
3. **Plan and implement:** everything else.
