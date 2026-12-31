---
name: feature-flow
description: Build multi-phase features or non-trivial fixes with agy Orchestrator (Orchestrator (Neon)) dispatching agy workers through herdr-core (hc) so every worker runs live in Herdr. Use when Dmitry says "feature flow", "/feature-flow", "agy orchestrator flow", "agy flow", or asks to build a feature with the agy orchestrator setup.
---

# Feature flow (`agy` Orchestrator + `hc`)

Runs all roles inside `agy` and launches every worker through `hc` so each helper is watchable and steerable in Herdr. Load the `herdr-core` skill first.

Preconditions: `$HC_TERMINAL_ID` is set and `agy` (`1.6.7+`, default model `Orchestrator (Neon)`) is signed in. Never use native `invoke_subagent`, `run_workflow`, or `/swarm` — every worker launches via `hc`.

| Role | Model / How | Purpose |
|---|---|---|
| Orchestrator | this `agy` session (`Orchestrator (Neon)`) | Gemini Neon High plans and handles escalations; Gemini Helium High runs worktrees, `hc`, git, and PRs. |
| Scout (optional) | `agy-scout` (`gemini-helium-high`) | Fast parallel read-only codebase and docs exploration. |
| Implementer (default) | `agy-implementer` (`claude-sonnet-5-5-high`) | Scoped implementation; uses the separate `agy` Claude quota bucket and saves Gemini weekly quota. |
| Gemini Orchestrator Implementer | `agy-orch` (`gemini-pro-orchestrator-neon`) | Multi-file phases that benefit from Neon planning + Helium edit/test loops. |
| Independent Reviewer | `agy-reviewer` (`claude-opus-5-5-high`) | Strictly read-only cross-model audit of the diff. |
| Fresh Fixer | new `agy-implementer` (`claude-sonnet-5-5-high`) | Minimal fixes for verified `path:line` findings. Never reuse the original implementer. For gnarly fixes, override with `agy-worktree --model claude-opus-5-5-high` or `gemini-4-neon-high`. |

All `agy-*` templates run through `agy-worktree`, which auto-trusts folders under `~/Projects/worktrees`.

## Steps

1. **Plan (Gemini Neon, read-only).**
   - Scout inline first; for wide searches, plan parallel read-only `agy-scout` launches.
   - Skip fan-out for small, single-concern 1-file changes — do it inline and note in one line that it was done inline.
   - Split multi-step work into dependency-ordered phases of one concern each. For each phase, write:
     - worktree slug (`<main-repo>/../worktrees/<repo>/<slug>`) and branch name
     - files in scope and dependencies on earlier phases
     - worker template (`agy-implementer` default; `agy-orch` for multi-file phases needing Gemini Neon planning)
     - acceptance criteria
     - exact verification command (confirmed to test the worktree, not the main checkout)
   - Include explicit **"Re-plan if:"** triggers so the executor (Helium) hands back to the planner (Neon) on:
     - a worker reporting a blocker, contradiction, or ambiguous brief
     - architectural or high-severity reviewer findings
     - 2 verification failures on the same phase
     - more than 2 review rounds on a phase
     - cross-phase interface drift

2. **Worktrees (Gemini Helium).**
   Create one worktree per unblocked phase at `<main-repo>/../worktrees/<repo>/<slug>` on its own branch. Record `base-sha`. Run `mise trust <worktree>` if the repo carries mise/env config.

3. **Implement (Helium via `hc`).**
   Launch all unblocked phases together:
   ```sh
   hc run --bg --name <slug>-impl --cwd <worktree> agy-implementer "<goal, context, files in scope, acceptance criteria>. Verify with: <command>. Commit locally. Report with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
   Use `agy-orch` instead of `agy-implementer` for phases assigned to Gemini Orchestrator. Check `first_message.sent` on every launch. One `hc wait` per tool call — never sleep or poll.

4. **Check the handoff.**
   When an implementer reports, inspect `git status` and `git diff <base-sha>..HEAD` in the worktree (and note `<impl-sha>`). If the change missed the brief, steer it back with `hc send <slug>-impl "..."` before spending a review.

5. **Independent review.**
   Only once the implementer has stopped, launch read-only `agy-reviewer`:
   ```sh
   hc run --bg --name <slug>-review --cwd <worktree> agy-reviewer "Review <base-sha>..HEAD. Goal and acceptance criteria: <same text as the implementer got>. Report findings with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
   Do not include your own opinion of the change so the review stays independent.

6. **Fresh fix loop.**
   If `agy-reviewer` reports real findings (and none are design/architecture issues requiring a Neon re-plan), launch a **new** `agy-implementer` on the worktree:
   ```sh
   hc run --bg --name <slug>-fix --cwd <worktree> agy-implementer "Fix these verified findings in <worktree>: <exact path:line findings>. Acceptance criteria: <same criteria>. Verify with: <command>. Commit fixes separately. Report with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
   Re-run `agy-reviewer` if the fixes are non-trivial. Stop after 2 review rounds on a phase and bring remaining items to Dmitry.

7. **Accept & ship.**
   Inspect the final diff (`git diff <impl-sha>..HEAD` and `<base-sha>..HEAD`) and run the verification command (offload slow commands with `hc run --bg --rm --no-notify`). Push with the local branch matching the PR head branch, open the PR, and follow the repo's merge and deploy rules. Clean up finished helpers with `hc kill <name> && hc rm <name>`.

## When a launch goes wrong

- Check `first_message.sent` in the launch output. If it is false, `hc read <name>` before sending anything again.
- `agy-worktree` auto-trusts folders under `~/Projects/worktrees` only (approved by Dmitry on 2026-12-29). Outside that directory, `agy` prompts "Do you trust the contents of this project?" and swallows the task — ask Dmitry to accept it, then `hc kill` and `hc rm` the helper and relaunch so template rules are delivered with the task.
- An idle status right after launch means the agent is still starting, not finished. Trust the `hc send` report and the commit.
- If a helper finishes without delivering `hc send` (for example, an open dialog blocked delivery), inspect its result with `hc read <name>`.
