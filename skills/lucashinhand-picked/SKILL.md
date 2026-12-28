---
name: lucashinhand-picked
description: Give the user one command that installs or updates Lucas's handpicked skills by other authors. Use when the user types /lucashinhand-picked, or asks which external skills are recommended.
---

# /lucashinhand-picked [global|project] [agents]

`package.json` beside this file lists skills by other authors that are worth having, though nothing here needs them.

If the user wants only some of them, use those. Then run the `setup-lucashinhand-skills` skill with the same arguments and this list as well as its own, because the grilling skills here don't work without the ones it lists.
