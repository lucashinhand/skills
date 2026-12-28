# skills

Agent skills for Claude Code and Codex: `pickup`, `review-plan`, `review-impl`, `consultant` and `tugboat`.

## Install globally

This makes the skills available in every repository on your machine, including this one, which only holds their source:

```sh
npx skills add lucashinhand/skills -g -s '*' -a claude-code codex
```

`/pickup` also uses two skills from another repository. Keep them pinned to this commit, because later versions can only be started by typing them, so `/pickup` can't run them:

```sh
npx skills add mattpocock/skills@b843cb5ea74b1fe5e58a0fc23cddef9e66076fb8 -g -s grill-me grill-with-docs -a claude-code codex
```

To update after a change lands here:

```sh
npx skills update -g --source lucashinhand/skills
```

In Claude Code, a global skill overrides a project skill with the same name, even when the project pins a different version. Keep the global copies up to date, or the project's version won't be the one that runs.

## Install in a project

Do this to pin a version for a repository, or to use the skills in cloud sessions, which only get what is committed:

```sh
npx skills add lucashinhand/skills -s '*' -a claude-code codex
npx skills add mattpocock/skills@b843cb5ea74b1fe5e58a0fc23cddef9e66076fb8 -s grill-me grill-with-docs -a claude-code codex
```
