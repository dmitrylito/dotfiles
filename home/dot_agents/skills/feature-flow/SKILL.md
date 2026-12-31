---
name: feature-flow
description: Build multi-phase features or non-trivial fixes from any harness (agy Orchestrator, Claude Code, or Codex) using the 3-provider global herdr-core (hc) worker pool (scout=Gemini Helium, implementer=Claude Sonnet, reviewer=Codex GPT-6.2-Sol, orch=agy Neon). Use when Dmitry says "feature flow", "/feature-flow", "agy orchestrator flow", "agy flow", or asks to run a multi-phase feature workflow.
---

# Feature flow (3-provider `hc` workflow)

Works from any main orchestrator (`agy` `Orchestrator (Neon)`, Claude Code, or Codex) and launches every worker through `hc` so each helper is watchable and steerable in Herdr while spreading load across all three providers. Load the `herdr-core` skill first.

Preconditions: `$HC_TERMINAL_ID` is set. Never use native `Agent`, `Workflow`, `invoke_subagent`, `run_workflow`, or `/swarm` — every worker launches via `hc`.

| Role | Template | Model / Provider | Purpose |
|---|---|---|---|
| Orchestrator | current session | `agy` `Orchestrator (Neon)`, Claude Code, or Codex | Plans, creates worktrees, dispatches via `hc`, checks handoffs, merges/ships. |
| Scout (optional) | `scout` | Gemini Helium high (`agy-worktree`) | Fast parallel read-only codebase/docs exploration and audits. |
| Implementer (default) | `implementer` | Claude Sonnet medium (`claude`) | Scoped implementation and fresh bug fixes. |
| Escalation Implementer | `orch` | Gemini Orchestrator (Neon) (`agy-worktree`) | Complex multi-file phases that benefit from Neon planning + Helium edit/test loops. |
| Independent Reviewer | `reviewer` | Codex `gpt-6.2-sol` medium (`codex --no-daemon`) | Strictly read-only cross-model audit of the diff. |
| Fresh Fixer | new `implementer` | Claude Sonnet medium (`claude`) | Minimal fixes for verified `path:line` findings. Never reuse the original implementer. |

`agy-worktree` auto-trusts folders under `~/Projects/worktrees` only (approved by Dmitry on 2026-12-29).

## Steps

1. **Plan (read-only).**
   - Scout inline first; for wide searches, plan parallel read-only `scout` launches.
   - Skip fan-out for small, single-concern 1-file changes — do it inline and note in one line that it was done inline.
   - Split multi-step work into dependency-ordered phases of one concern each. For each phase, write:
     - worktree slug (`<main-repo>/../worktrees/<repo>/<slug>`) and branch name
     - files in scope and dependencies on earlier phases
     - worker template (`implementer` default; `orch` for complex multi-file phases)
     - acceptance criteria
     - exact verification command (confirmed to test the worktree, not the main checkout)
   - Re-plan (or escalate to Dmitry) on:
     - a worker reporting a blocker, contradiction, or ambiguous brief
     - architectural or high-severity reviewer findings
     - 2 verification failures on the same phase
     - more than 2 review rounds on a phase
     - cross-phase interface drift

2. **Worktrees.**
   Create one worktree per unblocked phase at `<main-repo>/../worktrees/<repo>/<slug>` on its own branch. Record `base-sha`. Run `mise trust <worktree>` if the repo carries mise/env config.

3. **Implement (via `hc`).**
   Launch all unblocked phases together:
   ```sh
   hc run --bg --name <slug>-impl --cwd <worktree> implementer "<goal, context, files in scope, acceptance criteria>. Verify with: <command>. Commit locally. Report with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
   Use `orch` instead of `implementer` for phases needing deeper planning. Check `first_message.sent` on every launch. One `hc wait` per tool call — never sleep or poll.

4. **Check the handoff.**
   When an implementer reports, inspect `git status` and `git diff <base-sha>..HEAD` in the worktree (and note `<impl-sha>`). If the change missed the brief, steer it back with `hc send <slug>-impl "..."` before spending a review.

5. **Independent review.**
   Only once the implementer has stopped, launch read-only `reviewer`:
   ```sh
   hc run --bg --name <slug>-review --cwd <worktree> reviewer "Review <base-sha>..HEAD. Goal and acceptance criteria: <same text as the implementer got>. Report findings with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
   Do not include your own opinion of the change so the review stays independent.

6. **Fresh fix loop.**
   If `reviewer` reports real findings (and none are design/architecture issues requiring a re-plan), launch a **new** `implementer` on the worktree:
   ```sh
   hc run --bg --name <slug>-fix --cwd <worktree> implementer "Fix these verified findings in <worktree>: <exact path:line findings>. Acceptance criteria: <same criteria>. Verify with: <command>. Commit fixes separately. Report with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
   Re-run `reviewer` if the fixes are non-trivial. Stop after 2 review rounds on a phase and bring remaining items to Dmitry.

7. **Accept & ship.**
   Inspect the final diff (`git diff <impl-sha>..HEAD` and `<base-sha>..HEAD`) and run the verification command (offload slow commands with `hc run --bg --rm --no-notify`). Push with the local branch matching the PR head branch, open the PR, and follow the repo's merge and deploy rules. Clean up finished helpers with `hc kill <name> && hc rm <name>`.

## When a launch goes wrong

- Check `first_message.sent` in the launch output. If it is false, `hc read <name>` before sending anything again.
- For `agy-worktree` (`scout`/`orch`) outside `~/Projects/worktrees`, `agy` prompts "Do you trust the contents of this project?" and swallows the task — ask Dmitry to accept it, then `hc kill` and `hc rm` the helper and relaunch so template rules are delivered with the task.
- If `hc read` on a Codex `reviewer` shows a hook-review screen, the task was swallowed: ask Dmitry to review the hook, never trust it for him.
- An idle status right after launch means the agent is still starting, not finished. Trust the `hc send` report and the commit.
- If a helper finishes without delivering `hc send` (for example, an open dialog blocked delivery), inspect its result with `hc read <name>`.
