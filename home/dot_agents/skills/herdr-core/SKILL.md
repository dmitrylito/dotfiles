---
name: herdr-core
description: Use `hc` (herdr-core) and `herdr-app` to run persistent background terminals, spawn watchable/steerable cross-harness coding agents via templates, offload slow commands without blocking your shell tool, run remote commands/file edits on configured machines (`dlco-1`..`dlco-4`, `fcoffice`, etc.), and customize the Herdr desktop app UI. Read BEFORE orchestrating agents with `hc`, running remote tasks via Herdr machines, or editing `~/.config/herdr-app/`.
---

# Herdr Core (`hc`) & Herdr App

`hc` is the persistent terminal/agent runtime (`herdr-core`); `herdr-app` is the desktop window showing spaces, tabs, and panes. Run `hc --skill` or `herdr-app --skill` when you need the full version-matched manual.

## 1. Spawn watchable, steerable helper agents (`hc`)

Check available templates first (`~/.config/herdr-core/templates/*.md`, backed by `~/.agents/roles/`):
```sh
hc templates
```
Shipped global templates:
- `scout` — Gemini Helium high (`agy-worktree`), read-only exploration, research, and audits.
- `implementer` — Claude Sonnet medium (`claude`), scoped implementation and fresh bug fixes.
- `reviewer` — Codex `gpt-6.2-sol` medium (`codex --no-daemon`), independent cross-model read-only audit.
- `orch` — `agy` Orchestrator (Neon) (`agy-worktree`), escape hatch for complex multi-file phases.

Always launch agents with `--bg`, a `--name` of the form `<what>-<role>`, an exact `--cwd`, and the first task inline:
```sh
hc run --bg --name x-parser-review --cwd /path/to/repo reviewer "Review src/x.py only. Report findings via hc send $HC_TERMINAL_ID when done or stuck."
```

Every subagent in every repo is launched this way, never with a harness's own spawner. Repo-specific checklists live in each repo's `AGENTS.md`, which every worker reads first.

Rules:
- Names must make sense outside your session: `deal-approvals-fix`, `contract-dates-review`. No phase numbers, series letters or bare roles (`g1-impl`, `deal-fix-d`, `review`); give a second helper on the same work a more specific `<what>`.
- Never run agents in one-shot print mode (`-p`); keep them interactive so the user can attach/peek and steer.
- Codex must always run with `--no-daemon` inside `hc`.
- Wait with `hc wait --children all` or `hc wait --children any` (one `hc wait` per tool call — never poll or loop with `sleep`).
- Check `first_message.sent` on task launches; if false, `hc read <t>` before retrying.
- Clean up helpers you started once accepted: `hc kill <t> && hc rm <t>`.
- Never run `hc server stop` or `hc server restart` unless explicitly asked.

## 2. Offload slow commands (stay reachable while builds/tests/CI run)

Instead of blocking your own shell tool on a slow build, test suite, deploy, or `gh run watch`:
```sh
hc run --bg --rm --no-notify --name tests --cwd /path/to/repo pytest
hc wait tests
hc read tests --lines 60
```
Wait for a readiness string on dev servers with `hc wait <name> --output "ready"`.

## 3. Remote machines (`hc machine ls`)

Use `hc` instead of ad-hoc SSH/heredocs for remote hosts configured in Herdr:
```sh
hc machine ls
hc exec --on dlco-1 --cwd /srv/app git status
hc run --bg --on dlco-1 --cwd /srv/app --name build cargo build
hc file read --on dlco-1 /path/to/file --offset 1 --limit 120
hc file edit --on dlco-1 /path/to/file --old 'exact text' --new 'replacement'
```

## 4. Customizing `herdr-app`

- Read `~/.config/herdr-app/AGENTS.md` and `~/.config/herdr-app/AGENTS.local.md` first.
- Edit chezmoi source under `~/.local/share/chezmoi/home/dot_config/herdr-app/` and preview/apply via chezmoi rather than editing targets directly.
- Never edit shipped layouts (`main`, `terminals`, `win98`) or shipped mods in place — clone with `herdr-app do layout.clone` / `mod.clone` first.
- Verify every UI/mod change with `herdr-app check <mod-dir>`, `herdr-app status`, and `herdr-app shot /tmp/check.png`.
