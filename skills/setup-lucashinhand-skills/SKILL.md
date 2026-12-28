---
name: setup-lucashinhand-skills
description: Give the user one command that installs or updates the external skills that lucashinhand/skills depends on, globally or in the current project. Use when the user types /setup-lucashinhand-skills, when one of those skills is missing, or when /lucashinhand-picked calls it.
---

# /setup-lucashinhand-skills [global|project] [agents]

`package.json` beside this file lists the external skills ours can't work without, as `<source>@<skill>`. If `/lucashinhand-picked` called this, add its list to this one. Check what is installed, then give the user one command to paste. Don't run it or change any file yourself.

Use the scope and agents they named. Otherwise assume global, for `claude-code codex`, and mention that cloud sessions need project scope, because they only get what is committed.

## Global

`~/.agents/.skill-lock.json` records the source of each installed skill.

- **Any listed skill is missing or from another source:** install them all, with one command per source joined by `&&`. This replaces the ones from another source.

  ```sh
  npx skills add <source> -g -s <skills> -a <agents> -y
  ```

- **All are there:** `npx skills update <skills> -g -y`

## Project

The project's root `package.json` needs the same `skills` entries. If any are missing, show the lines to add first. `skills-lock.json` records what is installed.

- **Any listed skill is missing, or its lock entry has no `"via": "."`:** use `sync`. It skips skills that something else installed, so remove those first. Leave the `remove` part out when there are none.

  ```sh
  npx skills remove <those skills> -y && npx skills sync -a <agents> -y --no-gitignore
  ```

- **All are there:** `npx skills update <skills> -p -y`, because `sync` doesn't fetch newer versions.

## Afterwards

Tell them to run `/reload-skills` in Claude Code and, for a project, to review and commit the changes. Never suggest `--discover` for an external source: it installs everything that source has.
