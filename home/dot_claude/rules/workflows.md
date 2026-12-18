# Build features with workflows by default

Standing opt-in from Dmitry (2026-12-18), in his words: "make the default way to build
features use workflows if it makes sense; have the main agent decide that or ask me if they
aren't sure." This is his explicit request to use the Workflow tool for feature work; it does
not cover other tasks (questions, lookups, ops data work, one-off fixes).

For every feature or multi-phase change, the main agent decides before spawning anything:

- **Use a workflow** when the work has structure worth scripting: several independent phases
  or files to change in parallel, a fan-out over a discovered list (sites to migrate, modules
  to update), or implement → review → fix loops. Scout inline first to find the work-list,
  then load the `workflow-authoring` skill and run one workflow per phase-group.
- **Don't** for small, single-concern changes a session or one subagent finishes directly
  (one file, one bug, a config tweak). Say in one line that it was done inline.
- **Ask** with `AskUserQuestion` when it's genuinely unclear (borderline size, or the fan-out
  cost is large and he hasn't signalled scale). Give the recommendation and rough agent count.

Inside a workflow, keep the repo's own process: worktree per phase, the repo's agent types
via `agentType` (ops-center: `ops-implementer`, `ops-reviewer`), effort `medium` per
subagents.md, an independent reviewer before merge, and fixes to a fresh implementer.
Never merge or deploy from inside a workflow unless the repo's guide already authorizes it.
