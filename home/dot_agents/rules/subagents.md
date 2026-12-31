---
trigger: always_on
description: "Judge every subagent spawn on cold-start cost; always dispatch through hc with cheap scoped templates."
---
# Judge every subagent spawn on its merits — then act, don't ask

A subagent starts cold: it re-pays the full system prompt, instructions, rules, and
skill/tool listings before it does a single useful thing. That fixed cost routinely
exceeds a small lookup done inline, where the same context is already cached and free.
So neither default is correct — apply the test below and commit to the answer. Never ask
permission for a spawn that clears the bar, and never narrate one you ruled out.

## The test: does delegating spare me from reading material I'd then throw away?

Spawn when yes:

- Wide or unknown search space — roughly 5+ files, or "find which of these does X".
- The useful output is a short verdict distilled from noisy input (log trawls, grep sweeps).
- Several genuinely independent questions — spawn them in parallel so they overlap.

Stay inline when no:

- I already know the file, symbol, or command, or it's ≤3 tool calls.
- I need the raw content, not a digest — a summary is lossy and I'd have to re-read anyway.
- One command settles it: a version, a flag, a config value, whether it compiles.
- The answer must be exact. Every summarizing hop is a chance to garble it.

## Dispatch through `hc` with the cheapest right template

- **Launch every one through `hc`, never a harness's native spawner** (Dmitry, 2026-12-29).
  Commands are in `shared-global.md`, "Herdr runtime (hc)".
- Use the 4 global `hc` templates:
  - `scout` (Gemini Helium high, read-only) for exploration, wide lookups, and audits.
  - `implementer` (Claude Sonnet medium) for scoped edits and fresh bug fixes.
  - `reviewer` (Codex `gpt-6.2-sol` medium, read-only) for independent cross-model reviews.
  - `orch` (`agy` Orchestrator Neon) only for complex multi-file phases needing deep planning.
- Any ad-hoc `claude` spawn passes `--effort medium` (Dmitry, 2026-11-12: "medium for all always when it comes to subagents").
- One well-scoped agent beats three overlapping ones. Give each a specific question, not a
  topic, and say what shape the answer should take.
