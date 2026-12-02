# Task recipes

These 42 task recipes are copied unmodified from
[RoboProbe/RoboProbe](https://github.com/RoboProbe/RoboProbe/tree/52300752080325086095854e01977a8cf281b684/policy/RoboDojo_Agent_L3_Inspect/recipes),
commit `52300752080325086095854e01977a8cf281b684`, under the Apache-2.0 license preserved in `LICENSE`.
`manifest.json` records each original checksum.

`knowin_agent.knowledge.task_brief` includes the recipe of a task when the switch `knowledge.recipe`
is on (the default) and verifies its checksum against `manifest.json` first. Random variants
reuse their base task recipe. Where a recipe disagrees with the scoring notes, the scoring
notes win.

A recipe may name unavailable tools; only the API described in the task prompt exists.
Treat these recipes as supplied task knowledge, separately from the learned task skills.
