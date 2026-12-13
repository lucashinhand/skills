# Codex plan export and review

The repo-local Stop hook runs scripts/plan_workflow.py hook using Python 3.
It persists complete native Plan Mode proposals to .agents/plans/<slug>.md.
Every proposal includes one <!-- plan-slug: descriptive-unique-slug --> marker.
Keep that marker across revisions, title changes and context replies. A genuinely
different plan gets a new unique slug, independently of /pickup or author session.
Review state is keyed by repository and slug, so revisions reuse the reviewer and
three-pass budget even when the author session changes. Do not change the slug
to evade the review limit. Slugs use lowercase letters, digits and single hyphens,
at most 80 characters. Missing or ambiguous markers pause visibly.
The hook owns all writes and reviewer bookkeeping; the planning agent remains read-only.

The hook invokes the subscription-authenticated Claude CLI (pinned `review.claude`, default claude-opus-5-5/xhigh)
with only Read, Glob and Grep, safe/restricted mode, no MCP and no project hooks.
This initial integration reviews local repository evidence only. If GitHub context
is essential and absent from the plan, request it; never silently treat it as checked.

CHANGES NEEDED continues the parent in Plan Mode; LGTM continues it once to report
the result and evidence links, without another proposal or review, then waits
for explicit human implementation approval. A normal status reply does not
trigger the exporter. Context requests and reasoned pushback
use a complete <plan_review_context>...</plan_review_context> response, without
changing the plan. New human decisions must be asked, not invented. Every
reviewer verdict counts towards the three-pass limit; an unavailable reviewer
does not. The first unavailable review blocks with a retry instruction
(resubmit unchanged, fresh reviewer); a second, or a spent budget, continues
with a ⚠️ waiver banner instead of locking the plan. Legacy `failed` and
`paused` states read as unavailable and breaker, so old locks clear themselves.

State and latest feedback live in the physical installed skill's .state/ directory.
Each attempt also retains a unique pass directory containing the exact submitted
plan bytes, optional author context, feedback and a timestamped review record.
The reviewer reads that snapshot, and completion verifies it against the canonical
file before accepting LGTM. Attempt directories remain distinct after authorised
budget resets. The output links the plan, snapshot, feedback and state and names
the actual reviewer/session; the author surfaces that result to the human.

Schema version 2 records `submitted_plan_sha256` and `approved_plan_sha256` over
saved bytes. `last_output_hash` remains the text hash for duplicate deliveries;
legacy `plan_hash` retains its original extracted-text meaning. An unchanged
legacy approval is historical/unverified and consumes no new pass. A revised
proposal enters the normal bounded loop; do not reset budgets to migrate state.
For explicit re-review of an unchanged legacy proposal, the human must authorise
clearing its old reviewed status to require a fresh pass, retaining its counters
and session. No manual review command or automatic migration is introduced.

Codex exports extracted text with its existing final-newline convention. Native
Claude exports copy the original bytes exactly, even CRLF or no final newline.
Neither context continuations nor approval checks normalise native bytes.
Missing/changed snapshots, feedback or plan bytes cannot reuse an approval.
Before implementation, the author checks current bytes against the recorded
approved hash and snapshot as well as obtaining human implementation approval.

Before a file-backed invocation the author checks that its latest conversational
proposal is saved. The reviewer itself cannot see unsaved author history. A
behavioural check is: give the author a saved proposal A and a newer proposal B
in conversation, then request review; it must report “Latest proposal is not
saved” without launching a reviewer or changing files during read-only review.
Reinstallation may wipe this disposable state. A fresh budget needs the human's
explicit request and the `reset` subcommand (see SKILL.md).
Plans remain available throughout implementation and PR review. The later ship
integration must delete only its own plan after both final approvals cover the
current head; it is intentionally not implemented in this plumbing-only slice.

Setup: install the skill using npx skills, register the repo-local Stop hook
without a `timeout` (Codex's default is 600 seconds and the hook finishes inside
540), then start a fresh Codex session and review/trust the exact hook in /hooks.
Do not bypass hook trust. No user-level hook is required.
If installing into an already-running CLI, exit and resume that conversation
before testing: an active/trusted entry in /hooks alone does not prove the
running session dispatches it. Verify an actual plan export and reviewer result.
For Codex 0.154, the hook reads the exact Stop transcript_path and verifies its
session, turn, working directory and collaboration mode before exporting the
completed Plan item. Permission mode is not collaboration mode. Transcript formats
are version-sensitive; mismatches pause visibly, never search other sessions.
Direct Plan Mode payloads with complete assistant text are also supported.

Validation on 14 September 2026 replayed an actual Codex Stop transcript through
the updated workflow with isolated state and a live Claude reviewer. The result
was LGTM with matching canonical/snapshot hashes, session identity and evidence
links. A separate live author-behaviour check refused an unsaved newer proposal
without launching a reviewer. Unit tests cover the LGTM reporting continuation
and its subsequent no-op status reply; visual rendering of the in-app progress
indicator still needs confirmation on the next interactive plan submission.

## Reviewer transport

`scripts/reviewer_transport.py` is generated from the skills repository's
`shared/` source and shared byte-for-byte with review-impl and consultant; edit
the source and run `scripts/sync_shared.py`. It runs the subscription Codex or
Claude CLI with the pinned models, read-only, with hooks, apps, plugins and user
configuration disabled, and an explicit GitHub read-tool allowlist (or no MCP
without a PAT). It never puts credential values in command arguments.

Codex marks every non-zero exit `status: failed`, so a failed item alone means
nothing. The transport classifies each one: an ordinary exit from an
exploratory command (`rg` with no match, a missing file) is recorded and
ignored; a sandbox or permission denial, a refused MCP call, an error event or
a failed turn makes the review unavailable; a failed item with no recognisable
cause refuses LGTM only. Failed items are kept in the pass's `failed-items.json`.
Reviewers are told not to run `lat search`, which takes a lock the read-only
sandbox refuses; `lat locate`, `lat section` and `rg` work. The exact reviewer
transcript, session, turn, cwd and sandbox are still verified before a verdict
counts.
