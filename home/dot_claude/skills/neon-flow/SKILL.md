---
name: neon-flow
description: Build a feature or fix with three agents - Claude orchestrates, Antigravity (Gemini 4 Neon, high) implements, Codex reviews and fixes bugs. Use when Dmitry says "neon flow", "/neon-flow", "agy implements, codex reviews", or asks for this split on a task.
---

# Neon flow

Runs through `hc`, so load the `herdr-core` skill first. Needs `$HC_TERMINAL_ID`, plus signed-in `agy` and `codex` on this machine.

| Role | Who | How |
|---|---|---|
| Orchestrator | you (Claude) | this session |
| Implementer | agy, Gemini 4 Neon high | `neon-implementer` template |
| Reviewer and bug fixer | Codex | `codex-fixer` template |

Dmitry chose these roles on 2026-12-29. Inside this flow they replace two general rules: the implementer runs on high instead of medium, and Codex fixes its own findings instead of handing them to a fresh implementer. Do not swap in Claude helpers; if agy or Codex cannot run, tell him.

## Steps

1. **Plan.** Scout the code yourself. Split the work into phases of one concern each and note which ones block others. For each phase write acceptance criteria, the files in scope, and the verification command. Confirm that command tests the worktree and not the main checkout.
2. **Worktree.** One per phase at `<main-repo>/../worktrees/<repo>/<slug>`, on its own branch. Note the base sha.
3. **Implement.** Launch unblocked phases together:
   ```sh
   hc run --bg --name <slug>-impl --cwd <worktree> neon-implementer "<goal, context, files, acceptance criteria>. Verify with: <command>. Commit locally. Report with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
4. **Check the handoff.** Read the commit and `git status` in the worktree. If the change misses the brief, send the implementer back with `hc send <slug>-impl "..."` before spending a review on it.
5. **Review and fix.** Only once the implementer has stopped, since both edit the same worktree:
   ```sh
   hc run --bg --name <slug>-review --cwd <worktree> codex-fixer "Review and fix <base-sha>..HEAD. Goal and acceptance criteria: <same text as the implementer got>. Verify with: <command>. Commit fixes separately. Report with hc send $HC_TERMINAL_ID when done or stuck."
   hc wait --children any
   ```
   Do not include your own opinion of the change; the review should be independent.
6. **Accept.** Nobody else has reviewed Codex's fixes, so read them yourself (`git diff <implementer-sha>..HEAD`) and run the verification command. If they are wrong or large, start a new `codex-fixer` on them. After 2 review rounds on a phase, stop and bring Dmitry what is left.
7. **Ship.** You alone push, open the PR, and follow the repo's own merge and deploy rules. Then `hc kill` and `hc rm` the helpers.

## When a launch goes wrong

- Check `first_message.sent` in the launch output. If it is false, `hc read <name>` before sending anything again.
- The `neon-implementer` template starts agy through `agy-worktree`, which trusts folders under `~/Projects/worktrees` (approved by Dmitry on 2026-12-29). In any other folder agy asks "Do you trust the contents of this project?" and the task is not sent: ask Dmitry to accept it, then `hc kill` and `hc rm` it and run the same launch again so the template rules go with the task.
- Codex may show "Hooks need review", which also swallows the task (even with `first_message.sent` true). Ask Dmitry to review it, then relaunch the same way. Never accept a hook for him.
- An idle status right after launch means the agent is still starting, not finished. Trust the report and the commit, not the status.
- `hc send` from a helper fails while this session has a dialog open (such as "Messages from your other sessions"). If a helper is done but no report came, get it with `hc read <name>`.
