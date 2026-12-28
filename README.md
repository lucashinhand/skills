# skills

My agent skills for Claude Code and Codex: `pickup`, `review-plan`, `review-impl`, `consultant`, `tugboat` and `sync-external-skills`.

`/pickup` also depends on skills by [Matt Pocock](https://github.com/mattpocock/skills). Like any dependency, they are listed here and installed from their author. The list is [`skills/sync-external-skills/package.json`](skills/sync-external-skills/package.json).

Once my skills are installed, `/sync-external-skills` checks what you have and gives you the right command for the external ones. The commands below do the same by hand.

## Install globally

This makes the skills available in every repository on your machine, including this one, which only holds their source:

```sh
npx skills add lucashinhand/skills -g -s '*' -a claude-code codex -y
npx skills add mattpocock/skills -g -s grilling domain-modeling grill-me grill-with-docs -a claude-code codex -y
```

To update:

```sh
npx skills update -g --source lucashinhand/skills --discover
npx skills update -g --source mattpocock/skills
```

`--discover` also installs skills that are new in a source, so only use it with mine.

In Claude Code, a global skill overrides a project skill with the same name, even when the project pins a different version. Keep the global copies up to date, or the project's version won't be the one that runs.

## Install in a project

Do this to pin a version for a repository, or to use the skills in cloud sessions, which only get what is committed. Add the external skills to the project's root `package.json`:

```json
"skills": [
  "mattpocock/skills@grilling",
  "mattpocock/skills@domain-modeling",
  "mattpocock/skills@grill-me",
  "mattpocock/skills@grill-with-docs"
]
```

Then install both sets, and commit the result:

```sh
npx skills add lucashinhand/skills -s '*' -a claude-code codex -y
npx skills sync -a claude-code codex -y --no-gitignore
```

To update the external ones, run `npx skills update grilling domain-modeling grill-me grill-with-docs -p`.

## Add an external skill

Add it to the list and to the commands above, then run `python3 -m unittest discover tests`, which checks that they match.
