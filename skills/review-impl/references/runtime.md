# Local implementation-review runner

This skill is self-contained. Its `scripts/reviewer_transport.py` is generated
from the skills repository's `shared/` source, byte-identical to review-plan's
and consultant's copies; edit the source and run `scripts/sync_shared.py`.

```sh
python3 <review-impl>/scripts/review_impl.py --repo <repo> \
  --plan <approved-plan.md> --base <base-ref> --head <head-ref> --author codex \
  [--context <author-response.md>]
```

`--author` selects the opposite reviewer, run on the pinned `review.*` model from
the repository's `.agents/models.toml` (`review_impl.py models show|set`, as for
review-plan). Both refs are resolved to commits; review covers merge-base to
head. The runner requires a clean checkout at that head, including no untracked
files. An absent plan is handled by the caller as an explicit no-plan skip.

The caller supplies the human-approved plan; the script does not infer human
approval from a filename or a previous reviewer verdict. Each attempt snapshots
the plan, context and complete binary-capable diff under the physical skill's
disposable `.state`, and the head, clean checkout and plan are checked again
before a result is accepted.

## The loop

One approved plan and reviewer get three passes, keyed by checkout root and plan
filename, and the same reviewer session is resumed across them as fixes land on
new heads. After each `CHANGES NEEDED`, triage every finding:

- **Fix** it in a new commit.
- **Rebut** it with evidence, in the `--context` file.
- **Ticket** it: search for a duplicate, then raise a new `needs-triage` issue
  and link `#NNN` in the context file.

Run again with the new head and `--context`; the reviewer accepts or contests the
rebuttals and tickets. Output is JSON:

| `status` | Meaning |
|---|---|
| `reviewed` | A verdict for this head, with `pass`, `feedback` and evidence paths. Advisory, never shipping approval. |
| `needs_human` | Three passes without LGTM, or the reviewer unavailable twice in one call (retried once with a fresh session; no pass used). Carries the exact scope. Ask Lucas in chat: only his explicit go-ahead on that scope waives review. Silence, a rejection or a new head is not a go-ahead. |
| `busy` | A review of this plan is already running; nothing was done. |
| `failed` | Bad input or a stale result (exit 1); fix the cause and rerun. |

Both reviewer prompts request source inspection, not test execution; the author
runs tests separately.
