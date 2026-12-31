# Build features with a fan-out of `hc` agents by default

Dmitry, 2026-12-18: "make the default way to build features use workflows if it makes sense;
have the main agent decide that or ask me if they aren't sure." Dmitry, 2026-12-29: every
subagent runs through herdr-core, always. So the main agent runs the workflow itself with
`hc run --bg` and `hc wait --children any`; the `Workflow` tool spawns native agents and is
not used unless he asks for it by name. This covers feature work, not questions, lookups, ops
data work or one-off fixes.

For every feature or multi-phase change, the main agent decides before spawning anything:

- **Fan out** when the work has structure: several independent phases or files to change in
  parallel, a discovered list (sites to migrate, modules to update), or implement → review →
  fix loops. Scout inline first to find the work-list.
- **Don't** for small, single-concern changes a session or one subagent finishes directly
  (one file, one bug, a config tweak). Say in one line that it was done inline.
- **Ask** with `AskUserQuestion` when it's genuinely unclear (borderline size, or the fan-out
  cost is large and he hasn't signalled scale). Give the recommendation and rough agent count.

Keep the repo's own process: worktree per phase, the repo's named agents
(`claude --agent ops-implementer`, `cer-implementer`, ...), effort `medium` per subagents.md,
an independent reviewer before merge, and fixes to a fresh implementer. Helpers never merge or
deploy unless the repo's guide already authorizes it.

When he asks for the "feature flow" or "agy orchestrator flow" (`agy` Orchestrator dispatches `agy`
helpers through `hc`), use the `feature-flow` skill; its roles and effort replace the ones above
for that task.
