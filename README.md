# skills

The one home for my agent skills, for Claude Code and Codex. A skill from elsewhere moves in once it proves useful.

- **Mine:** `pickup`, `review-plan`, `review-impl`, `consultant` and `tugboat`.
- **From [mattpocock/skills](https://github.com/mattpocock/skills):** `grilling`, `domain-modeling`, `grill-me` and `grill-with-docs`. `/pickup` uses the first two.

## Install globally

This makes the skills available in every repository on your machine, including this one, which only holds their source:

```sh
npx skills add lucashinhand/skills -g -s '*' -a claude-code codex -y
```

To update after a change lands here:

```sh
npx skills update -g --source lucashinhand/skills --discover
```

In Claude Code, a global skill overrides a project skill with the same name, even when the project pins a different version. Keep the global copies up to date, or the project's version won't be the one that runs.

## Install in a project

Do this to pin a version for a repository, or to use the skills in cloud sessions, which only get what is committed:

```sh
npx skills add lucashinhand/skills -s '*' -a claude-code codex -y
```

## Update Matt Pocock's skills

```sh
python3 scripts/sync_upstream.py
python3 -m unittest discover tests
```

Review the diff, merge it, then update the global install.
