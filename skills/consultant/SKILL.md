---
name: consultant
description: Get an outside, cross-model expert opinion at key moments, without being asked. Consult before committing to a hard-to-reverse approach (architecture, data shape, an ADR, a shared contract), when you are stuck or an error keeps recurring (after /advisor, in Claude), before pushing back on a reviewer or the user, and before declaring something impossible. At most twice per task. Advice only, never approval. If the other vendor's CLI is unavailable, follow the returned fallback (/advisor in Claude; a pinned advisor subagent in Codex).
---

# Consultant

`/advisor` is in-house, and Claude-only: a stronger Claude reads this
conversation and whispers advice. Codex has no native advisor, so there the
consultant is the only built-in second opinion. A consultant is external: the *other* vendor's model (Codex for a Claude
session, Claude for a Codex session) reads this conversation, explores the
repository read-only with its own explorers, and returns a recommendation. Use it
for the few decisions where a different model's blind spots are worth minutes.

## When

You decide, as `/advisor` does: there is no schedule. Consult when:

- **A fork is hard to reverse:** two or more viable approaches and the choice
  shapes architecture, data, an ADR or a contract others depend on.
- **You are stuck:** the same error keeps recurring, or two attempts failed, and
  (in Claude) `/advisor` has not unblocked you.
- **You are about to disagree:** pushing back on a reviewer finding or on the
  user's stated direction.
- **You are about to say "impossible":** test the claim against an outside view first.

Not for routine choices, style, or anything one file read answers. At most two
consultations per task; a third means the question belongs with the human.

## How

```sh
python3 <this skill>/scripts/consult.py --question "<the decision, in one or two sentences>"
```

Run it in the background or with a long timeout: a consultation takes minutes.
Say in chat that you are consulting and why. The consultant reads this session's
conversation automatically: your and the user's messages plus tool calls, with
every tool output dropped. Add `--brief <file>` only to focus a narrow question.
`--resume <session_id>` asks a follow-up in the same consultation.

The output is JSON. `consulted` carries `answer` and `answer_path`. `unavailable`
carries the reason and a `fallback`: in Claude, use `/advisor`; in Codex, which
has no native advisor, spawn one read-only advisor subagent on the
`advisor.codex` pin or proceed on your own judgement. Then carry on. A
consultation never blocks work.

## Using the answer

Report the outcome in a line (*Consulted: <one-line gist>* or *Consultant
unavailable: <reason>*). Verify every factual claim against the primary source
before relying on it. Weigh the advice; you own the decision, and you say where
and why you disagree. Advice is never approval and uses no review budget.

Models come from the repository's `.agents/models.toml` (`advisor.*` and
`explorer.*` roles); `python3 <this skill>/scripts/consult.py models show|set`
reads or pins them. Conversation text goes to the other vendor's subscription
CLI, never an API key.
