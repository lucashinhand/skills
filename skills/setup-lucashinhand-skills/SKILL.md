---
name: setup-lucashinhand-skills
description: Install or update the external skills that lucashinhand/skills depends on, in the current project or globally. Use only when the user types /setup-lucashinhand-skills or asks for this, or when /lucashinhand-picked calls it. If one of those skills is missing, suggest this command instead of running it.
---

# /setup-lucashinhand-skills [project|global] [agents]

`package.json` beside this file lists the external skills ours can't work without, as `<source>@<skill>`. If `/lucashinhand-picked` called this, add its list to this one. Check what is installed, then make the changes yourself: running this command is the user's go-ahead, so don't hand them commands to paste. If a command is blocked or fails, stop, say what was and wasn't changed, and give them the command to run.

Use the scope and agents they named. Otherwise use the current project, for `claude-code codex`.

## Project

Work from the project's root. `skills-lock.json` records what is installed.

1. Add any listed skill that is missing from `skills` in the root `package.json`, creating the array, or the file with `"private": true`, if needed. Keep every other entry.
2. Install or update:
   - **Any listed skill is missing, or its lock entry has no `"via": "."`:** use `sync`. It skips skills that something else installed, so remove those first. Leave the `remove` part out when there are none. Never remove before step 1 is done, or `sync` won't put them back.

     ```sh
     npx skills remove <those skills> -y && npx skills sync -a <agents> -y --no-gitignore
     ```

   - **All are there:** `npx skills update <skills> -p -y`, because `sync` doesn't fetch newer versions.

## Global

`~/.agents/.skill-lock.json` records the source of each installed skill.

- **Any listed skill is missing or from another source:** install them all, with one command per source joined by `&&`. This replaces the ones from another source.

  ```sh
  npx skills add <source> -g -s <skills> -a <agents> -y
  ```

- **All are there:** `npx skills update <skills> -g -y`

## Afterwards

Check that every listed skill is on disk and in the lock with the right source, then say what was installed, updated or replaced. Tell them to run `/reload-skills` in Claude Code. For a project, tell them to review and commit the changes, because cloud sessions only get what is committed; don't commit unless they ask or the repository's rules say to. For global, mention that cloud sessions need the project scope.

Never use `--discover` for an external source: it installs everything that source has.
