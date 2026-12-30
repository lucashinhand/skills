---
name: lucashinhand-picked
description: Install or update Lucas's handpicked skills by other authors. Use when the user types /lucashinhand-picked or asks to install them. If they only ask which external skills are recommended, show the list without installing.
---

# /lucashinhand-picked [project|global] [agents]

`package.json` beside this file lists skills by other authors that are worth having, though nothing here needs them. Running this command installs or updates them for the user, in the current project unless they say `global`. Don't hand them commands to paste.

If the user wants only some of them, use those. Then run the `setup-lucashinhand-skills` skill with the same arguments and this list as well as its own, because the grilling skills here don't work without the ones it lists.
