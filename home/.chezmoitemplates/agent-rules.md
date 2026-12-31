# Shared global agent rules

These rules apply across projects. Follow the user's current instructions and the
repository's more specific architecture, runtime, validation, and authorization
rules. Complete necessary, scoped steps of an authorized task without asking again.
Ask when an action materially expands scope or crosses an explicit authorization
boundary. Tool permissions and old memories do not independently authorize work.

## Communication and efficient execution

- Update me for meaningful results, sustained stalls/failures, or decisions needing my input; ask only when missing information or authorization blocks safe progress.
- Keep routine monitoring in a durable process, not repeated model turns. Validate fixtures before expensive runs, reuse completed checks, and use a compact handoff before a long session's context becomes costly.

## Instruction files

- Use `AGENTS.md` as the canonical project guide when creating or maintaining
  instructions. Put scoped guidance in subdirectory `AGENTS.md` files when needed.
- Tool-specific instruction entry points may link to `AGENTS.md`. Report conflicting
  legacy guides; consolidate them within an instruction-maintenance task, not as a
  side effect of unrelated work. Preserve unique guidance during consolidation.
- Keep executable hooks, permissions, and MCP configuration in the owning tool's
  config files. Project guides may explain relevant boundaries and link to skills.

## Current documentation

- Verify external behavior against version-appropriate official documentation when
  correctness, compatibility, or a decision depends on it. Check installed or pinned
  versions; documentation lookup is not a reason to upgrade dependencies.
- Read and cite the relevant official page. Use provider documentation tools or
  Context7 when they supply appropriate official content; otherwise fetch the
  official page. Distinguish verified facts from inference or uncertainty.
- Reuse documentation already verified for the same version and question, and
  established repository commands when applicable. Avoid repeated lookups that
  cannot affect the decision. General language concepts, repository business logic,
  and routine use of verified commands do not require another lookup.

## Long-running jobs and efficient monitoring

- When asked to run and monitor a job, retain responsibility through completion,
  failure, cancellation, or its configured deadline. A long runtime alone is not a
  reason to abandon monitoring or ask the user to check back manually.
- Use a process or existing job runner for routine polling, health checks, log
  collection, and bounded retries. These checks should not invoke a model. Wake the
  agent for completion, failure, a sustained stall, or a decision requiring judgment.
  Deduplicate repeated alerts and coalesce progress; do not replay the conversation
  merely to discover that nothing changed.
- Prefer native completion events or a durable watcher with a verified notification
  path. Before promising automatic follow-up, verify that the current environment
  can deliver an event to the agent after yielding. A log file, detached process,
  desktop notification, or sleep loop alone does not establish that capability.
- If automatic agent notification is unavailable, keep process-level monitoring
  running and explain the delivery limitation. Use model-driven polling only as an
  explicit fallback with a task-appropriate interval, deadline, and model-call budget.
  Do not silently substitute frequent conversational checks for a watcher.
- At launch, record the check interval, stall threshold, deadline, retry limits,
  notification destination, and log/output caps. Choose sensible values for the job
  within the user's scope; do not require confirmation for routine monitoring setup.
  Bound retries of both the job and notification delivery. A monitoring deadline
  triggers a report; it does not authorize killing the underlying job.
- Keep unattended, overnight, and bulk jobs durable outside disposable worktrees or
  scratch storage. Record the command, working directory, relevant ref, start time,
  and job identifier without secrets. Capture logs and an atomic terminal marker
  with outcome, exit code, and finish time. A missing marker means unknown, never
  success. Detect missing heartbeats or exited processes independently of the marker.
- Report job, log, status, and stop paths at launch. On a meaningful event, inspect
  only the changed state and relevant log excerpt, verify the outcome, and continue
  already-authorized follow-up. Monitoring does not authorize unrelated remediation.
- Bounded foreground builds and checks may use blocking tool waits or completion
  events with an explicit timeout. Avoid repeated short waits that return control
  to the model just to wait again; do useful independent work while tools run.
- There is no fixed cap on process-level checks or meaningful completion events.
  Honor explicit user spending limits. Use model-call budgets for polling fallbacks
  and repeated diagnosis; do not disable a healthy watcher based on a shared weekly
  usage meter that cannot attribute usage to this job.
- Keep wakeup context small: job manifest, latest state, and bounded evidence. Use
  a compact handoff where supported, preserving authorization and project rules.
  Do not silently lower model quality as a substitute for removing needless calls.

## Worktrees and runtime verification

- Create feature and PR worktrees outside the main repo at
  `<main-repo>/../worktrees/<repo>/<short-task-slug>` (for example
  `~/Projects/worktrees/<repo>/<slug>`, or `~/Projects/fleetchaser/worktrees/<repo>/<slug>`
  for nested repos). Claude Code's global `WorktreeCreate` and `WorktreeRemove` hooks
  (`~/.claude/hooks/worktree-{create,remove}.py`) place `--worktree`, `EnterWorktree`
  (by name), subagent, and background worktrees there automatically. Because custom hooks
  replace Claude Code's built-in subagent sweep, remove finished subagent and workflow
  worktrees explicitly. Passing an explicit `path` outside `.claude/worktrees/` to
  `EnterWorktree` still prompts. Use this layout globally unless the user or project
  explicitly requires another path.
- Before the first edit in a repo, check whether another agent session may be working in
  the same checkout (Claude: `claude agents`; anyone: uncommitted changes you did not
  make). If so, make your edits in a worktree rather than the shared checkout. A
  read-only task, or a session already in a worktree, needs no new one.
- Inspect registered worktrees and reuse the appropriate existing one. Do not move
  or delete worktrees merely to enforce this convention. Preserve concurrent work.
- Run feature edits, checks, commits, and PR commands from its worktree. Use the
  main checkout for operations that explicitly require it. Chezmoi source edits
  must use the real source directory because apply does not read a feature copy.
- Before checking or generating files through a container, remote runtime, or
  shared service, verify which checkout/ref it actually runs. Changing the shell's
  working directory does not change a container bind mount. Use the project's
  supported isolated runtime for the feature; never claim main-checkout tests
  validate a different worktree or silently repoint a shared environment.
- State the worktree path and branch when creating or taking over a PR. A command's
  working directory does not switch the session root or its statusline.
- Keep the local branch name identical to the PR's head branch. PR tools (`gh pr view`,
  `/steward`, `/ship`) find the PR by the local name, so never push `HEAD:<other-name>`.
  `EnterWorktree` names its branch `worktree-<name>`: run `git branch -m <pr-branch>`
  before the first push, then `git push -u origin <pr-branch>`.
- When the user already made the PR branch in the main checkout, put the worktree on that
  branch instead of a new one. If it has no commits beyond its base and no tracked
  changes, `git switch <default-branch>` in the main checkout (untracked files carry
  over), then `git worktree add ../worktrees/<repo>/<slug> <branch>` and enter it by path.
  If it has commits or tracked changes, ask before moving it.

## Development cycles

A step blocks another only when it needs that step's merged code or produced data;
nothing else serializes work.

- Plan the dependency graph before starting multi-step work: list each phase and what
  it truly needs. Start every unblocked phase at once, each in its own worktree and
  PR. Phases touching the same files stack on each other's branch instead of waiting
  for a merge.
- Never idle on a wait. While CI, a deploy, a backfill or a post-deploy check runs,
  implement or review the next unblocked phase. A wait on data blocks only the work
  that reads it; its code can still be built against fixtures.
- Overlap stages: start review as soon as a PR opens, send its fixes to a fresh
  implementer given the PR and the findings (not the one that wrote the change), and
  ship PRs that are ready together in one deploy.
- Post-deploy proof wakes on an event (the job's run record, log line or health
  result) with a deadline, never a fixed sleep. It gates only dependent phases.
- On a red check, read the failing log before pushing a fix. A second failure of the
  same gate means the first diagnosis was wrong.
- When adding a new module, app or service, find every list that registers one
  (settings, test paths, build files, CI) before the first push.
- Keep phases to one concern each, reviewable in one pass.

## Herdr runtime (hc)

- Canonical universal rules, worker roles, and skills live in `~/.agents/`.
- When `$HC_TERMINAL_ID` is set, use the `herdr-core` skill for subagents, slow background commands, and remote machines (`hc machine ls`).
- **Every subagent runs through `hc`, in every repo and every harness** (Dmitry, 2026-12-29: "a global rule for all subagents for all ai's always"). Never use the harness's own spawner (`Agent`, `Workflow`, `invoke_subagent`, `run_workflow`, Codex or OpenCode subagents). This decides only how an agent is launched, and wins over any skill or repo guide that names a native spawner; keep that guide's roles, briefs and stages.
  - Name helpers `<what>-<role>` so the name makes sense outside your session: `deal-approvals-fix`, `contract-dates-review`. No phase numbers, series letters or bare roles (`g1-impl`, `deal-fix-d`, `review`); give a second helper on the same work a more specific `<what>`.
  - Use the 4 global `hc` templates (backed by `~/.agents/roles/`):
    - `scout` — Gemini Helium high via `agy-worktree`, read-only exploration, research, and audits.
    - `implementer` — Claude Sonnet medium via `claude`, scoped implementation and fresh bug fixes.
    - `reviewer` — Codex `gpt-6.2-sol` medium via `codex --no-daemon`, independent cross-model read-only audit.
    - `orch` — `agy` Orchestrator (Neon) via `agy-worktree`, escape hatch for complex multi-file implementation phases.
  - Repo-specific constraints and checklists live in each repo's `AGENTS.md`; every worker reads it first.
  - Template launch: `hc run --bg --name <name> --cwd <dir> implementer "<task>"`. If a Codex helper hits a hook-review screen (`hc read`), the task was swallowed: ask Dmitry to review the hook, never trust it for him.
  - End each task with "report with `hc send <your $HC_TERMINAL_ID>` when done or stuck". Then `hc wait --children any`; an idle status right after launch only means the agent is starting. With no `$HC_TERMINAL_ID`, use `hc wait <name>` and `hc read <name>` instead.
  - Fan out by launching several at once, each in its own worktree if it edits. Helpers do not launch helpers.
  - Use a native subagent only where `hc` is missing or its server is down, and say so.
- Offload slow builds, test suites, deploys, and `gh run watch` to `hc run --bg --rm --no-notify` + `hc wait` instead of blocking your shell tool.
- Do not open new Herdr spaces or tabs via `herdr-app` unless asked; keep helpers nested under their parent terminal and clean them up (`hc kill` + `hc rm`) once accepted.

## Working conventions

- Make the smallest cohesive change and match surrounding code. Keep business
  logic in the owning service/domain layer; follow the project's choice of pure
  functions or classes rather than imposing a global class-only architecture.
- Explain a material tradeoff once. Once the user chooses, execute that direction;
  do not quietly change the objective or add unrequested optimization targets.
- Make operational budgets, retry limits, and output caps explicit configuration.
  Use stored data or fixtures for checks when usable; respect the repository's
  boundaries before making live external calls or changing shared data.
- Report the outcome plainly, with evidence, relevant checks and their results,
  skipped checks, and any necessary follow-up. Never claim a deploy or remote
  change without performing it and reading back the resulting state.
- Verify memory-derived operational commands and paths against current code/docs
  before using them. Treat old deployment, branch, and cleanup notes as historical.
- In Dmitry's own repos, committing carries standing authorization to push that
  branch to `origin` right away without asking. Do not automatically promote or
  push to a separate deployment branch (such as `dlco-infra`'s `prod` branch)
  unless explicitly asked or part of an authorized deploy.

{{ if eq (.profile | lower) "omarchy" -}}
## Privileged commands

{{ includeTemplate "agent-privilege.md" . }}
{{ end -}}
## Managed configuration

- Check chezmoi status and source Git status before changing managed dotfiles.
  Edit the source under ~/.local/share/chezmoi, not just the deployed target.
  Preserve profile branches and unrelated source or runtime changes.
- Preview and apply only the intended targets; verify their rendered contents
  and check for drift afterward. Respect the source repository's documented
  commit/push workflow; do not broaden an apply to unrelated changes.
- Chezmoi source changes carry standing authorization to publish: after validating,
  commit and push them to `master` yourself without asking, including from background
  or unattended sessions. Stage only the paths you changed (`git commit -- <path>`,
  never `git add -A`); a dirty source file otherwise lands in the next unrelated
  auto-commit. Only Claude Edit/Write in sessions rooted in the source repo auto-commit;
  Codex `apply_patch` and shell edits do not.
- Back up files outside Git or chezmoi before modifying them. Verify the actual
  host role and runtime before making host-specific changes.
