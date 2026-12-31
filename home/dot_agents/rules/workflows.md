---
trigger: always_on
description: "Default Herdr (hc) feature fan-out workflow across all harnesses."
---
# Build features with a fan-out of `hc` agents by default

Dmitry, 2026-12-18: "make the default way to build features use workflows if it makes sense;
have the main agent decide that or ask me if they aren't sure." Dmitry, 2026-12-29: every
subagent runs through herdr-core, always. Run workflows yourself with `hc run --bg` and
`hc wait --children any`; never use a harness's native subagent or workflow spawner unless
Dmitry asks for it by name. This covers feature work, not questions, lookups, ops data work,
or one-off fixes.

For every feature or multi-phase change, decide before spawning anything:

- **Fan out** when the work has structure: several independent phases or files to change in
  parallel, a discovered list (sites to migrate, modules to update), or implement → review →
  fix loops. Scout inline first to find the work-list.
- **Don't** for small, single-concern changes finished directly (one file, one bug, a config
  tweak). Say in one line that it was done inline.
- **Ask** Dmitry directly when it's genuinely unclear (borderline size, or large fan-out cost
  where he hasn't signalled scale). Give the recommendation and rough agent count.

Use one worktree per phase (`../worktrees/<repo>/<slug>`) and the 4 global `hc` templates
to spread load across providers:

- `scout` — Gemini Helium high (`agy`), read-only exploration and audits.
- `implementer` — Claude Sonnet medium (`claude`), scoped implementation and fresh bug fixes.
- `reviewer` — Codex `gpt-6.2-sol` medium (`codex --no-daemon`), independent cross-model review.
- `orch` — `agy` Orchestrator (Neon), escape hatch for complex multi-file phases.

Every worker reads the repo's `AGENTS.md` first for domain rules, verification commands, and
review checklists. Send review fixes to a fresh `implementer`, never back to the original
writer. Helpers never merge or deploy unless the repo's guide already authorizes it.

Use the `feature-flow` skill for the full step-by-step Herdr multi-phase procedure.
