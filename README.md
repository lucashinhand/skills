# skills

My agent skills for Claude Code and Codex: `pickup`, `review-plan`, `review-impl`, `consultant` and `tugboat`. Two more install skills by other authors, which stay in their authors' repositories:

- **`/setup-lucashinhand-skills`:** the ones mine can't work without ([list](skills/setup-lucashinhand-skills/package.json)). `/pickup` uses them for its grillings.
- **`/lucashinhand-picked`:** the ones I like and recommend ([list](skills/lucashinhand-picked/package.json)).

Both check what you have, then install or update what's needed: in the current project by default, or globally if you add `global`, as in `/lucashinhand-picked global`. All of these are by [Matt Pocock](https://github.com/mattpocock/skills) today. The commands below do the same by hand.

## Install globally

This makes the skills available in every repository on your machine, including this one, which only holds their source:

```sh
# Mine
npx skills add lucashinhand/skills -g -s '*' -a claude-code codex -y

# Required by mine
npx skills add mattpocock/skills -g -s grilling domain-modeling -a claude-code codex -y

# Handpicked, optional
npx skills add mattpocock/skills -g -s handoff grill-me grill-with-docs wait-what wizard diagnosing-bugs retro writing-for-agents -a claude-code codex -y
```

To update:

```sh
npx skills update -g --source lucashinhand/skills --discover
npx skills update -g --source mattpocock/skills
```

`--discover` also installs skills that are new in a source, so only use it with mine.

In Claude Code, a global skill overrides a project skill with the same name, even when the project pins a different version. Keep the global copies up to date, or the project's version won't be the one that runs.

## Install in a project

Do this to pin a version for a repository, or to use the skills in cloud sessions, which only get what is committed. Add the required skills to the project's root `package.json`, and any handpicked ones you want:

```json
"skills": [
  "mattpocock/skills@grilling",
  "mattpocock/skills@domain-modeling"
]
```

Then install mine and the listed ones, and commit the result:

```sh
npx skills add lucashinhand/skills -s '*' -a claude-code codex -y
npx skills sync -a claude-code codex -y --no-gitignore
```

To update the listed ones, run `npx skills update <skills> -p`, because `sync` doesn't fetch newer versions.

## Add an external skill

Add it to one of the two lists and to the matching command above, then run `python3 -m unittest discover tests`, which checks that they match.
