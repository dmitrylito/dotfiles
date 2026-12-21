#!/usr/bin/env python3
"""Claude Code WorktreeRemove hook paired with worktree-create.py.

Usage (wired by home/dot_claude/modify_settings.json.tmpl):
    python3 ~/.claude/hooks/worktree-remove.py < hook_json

Safely removes a linked git worktree created by worktree-create.py, safely deletes
its auto-created `worktree-*` branch only when merged (git branch -d), and prunes
empty `<parent>/worktrees/<repo>` wrapper directories. Requires Python 3.11+ and git.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys


def fail(message: str) -> None:
    print(f"worktree-remove: {message}", file=sys.stderr)
    sys.exit(1)


def run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = os.environ | {"GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        text=True,
        capture_output=True,
        env=env,
        check=check,
    )


def resolve_git_path(cwd: Path, flag: str) -> Path:
    raw = run_git(cwd, "rev-parse", flag).stdout.strip()
    path = Path(raw)
    if not path.is_absolute():
        path = cwd / path
    return path.resolve()


def main() -> None:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError as exc:
        fail(f"invalid JSON on stdin: {exc}")

    raw_path = payload.get("worktree_path") or ""
    if not raw_path:
        return

    wt_path = Path(raw_path)
    if wt_path.is_symlink():
        fail(f"refusing symlinked worktree path: {wt_path}")
    if not wt_path.exists():
        return

    wt_resolved = wt_path.resolve()
    try:
        git_dir = resolve_git_path(wt_resolved, "--git-dir")
        git_common_dir = resolve_git_path(wt_resolved, "--git-common-dir")
    except subprocess.CalledProcessError as exc:
        fail(f"not a git worktree ({wt_resolved}): {exc.stderr.strip()}")

    if git_dir == git_common_dir:
        fail(f"refusing to remove main checkout: {wt_resolved}")

    main_root = git_common_dir.parent.resolve() if git_common_dir.name == ".git" else git_common_dir

    branch_res = run_git(wt_resolved, "symbolic-ref", "--short", "-q", "HEAD", check=False)
    branch = branch_res.stdout.strip() if branch_res.returncode == 0 else ""

    run_git(main_root, "worktree", "unlock", str(wt_resolved), check=False)
    remove = run_git(main_root, "worktree", "remove", "--force", str(wt_resolved), check=False)
    if remove.stdout:
        print(remove.stdout, file=sys.stderr, end="")
    if remove.stderr:
        print(remove.stderr, file=sys.stderr, end="")
    if remove.returncode != 0:
        fail(f"git worktree remove failed ({remove.returncode})")

    if branch.startswith("worktree-"):
        run_git(main_root, "branch", "-d", branch, check=False)

    run_git(main_root, "worktree", "prune", check=False)

    expected_repo_dir = main_root.parent / "worktrees" / main_root.name
    if wt_resolved.parent == expected_repo_dir:
        for directory in (expected_repo_dir, expected_repo_dir.parent):
            try:
                directory.rmdir()
            except OSError:
                break


if __name__ == "__main__":
    main()
