#!/usr/bin/env python3
"""Claude Code WorktreeCreate hook placing git worktrees outside the main repo.

Usage (wired by home/dot_claude/modify_settings.json.tmpl):
    python3 ~/.claude/hooks/worktree-create.py < hook_json

Creates worktrees at `<main-repo>/../worktrees/<repo>/<slug>` (e.g.
`~/Projects/worktrees/ops-center/<slug>` or
`~/Projects/fleetchaser/worktrees/backend/<slug>`), on branch `worktree-<slug>`.
Prints only the normalized absolute worktree path to stdout; all diagnostics go to
stderr. Requires Python 3.11+ and git.
"""

from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

FETCH_TIMEOUT_SECONDS = 5
MISE_TIMEOUT_SECONDS = 5
MISE_CONFIG_FILES = (".mise.toml", "mise.toml", ".mise.local.toml", ".tool-versions")


def fail(message: str) -> None:
    print(f"worktree-create: {message}", file=sys.stderr)
    sys.exit(1)


def run_git(cwd: Path, *args: str, timeout: int | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = os.environ | {"GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        text=True,
        capture_output=True,
        env=env,
        timeout=timeout,
        check=check,
    )


def resolve_git_common_dir(cwd: Path) -> Path:
    try:
        raw = run_git(cwd, "rev-parse", "--git-common-dir").stdout.strip()
    except subprocess.CalledProcessError as exc:
        fail(f"not a git repository ({cwd}): {exc.stderr.strip()}")
    path = Path(raw)
    if not path.is_absolute():
        path = cwd / path
    return path.resolve()


def sanitize_slug(name: str) -> str:
    slug = re.sub(r"[/\\]+", "-", name.strip()).strip(".")
    if not slug or ".." in slug or "\x00" in slug:
        fail(f"invalid worktree name: {name!r}")
    return slug


def read_base_ref_setting(main_root: Path) -> str:
    candidates = (
        main_root / ".claude/settings.local.json",
        main_root / ".claude/settings.json",
        Path.home() / ".claude/settings.json",
    )
    for path in candidates:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        base_ref = (data.get("worktree") or {}).get("baseRef")
        if base_ref in ("fresh", "head"):
            return base_ref
    return "fresh"


def ref_exists(repo: Path, ref: str) -> bool:
    return run_git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False).returncode == 0


def resolve_base_ref(cwd: Path, main_root: Path) -> str:
    if read_base_ref_setting(main_root) == "head":
        return run_git(cwd, "rev-parse", "HEAD").stdout.strip()

    default_branch = None
    sym = run_git(main_root, "symbolic-ref", "-q", "refs/remotes/origin/HEAD", check=False)
    if sym.returncode == 0:
        prefix = "refs/remotes/origin/"
        target = sym.stdout.strip()
        if target.startswith(prefix):
            default_branch = target[len(prefix):]

    if not default_branch:
        for candidate in ("main", "master"):
            if ref_exists(main_root, f"refs/remotes/origin/{candidate}"):
                default_branch = candidate
                break

    if default_branch:
        try:
            run_git(main_root, "fetch", "-q", "origin", default_branch, timeout=FETCH_TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired:
            pass
        remote_ref = f"origin/{default_branch}"
        if ref_exists(main_root, remote_ref):
            return remote_ref

    return run_git(cwd, "rev-parse", "HEAD").stdout.strip()


def copy_worktreeinclude(main_root: Path, worktree_dir: Path) -> None:
    include_file = main_root / ".worktreeinclude"
    if not include_file.is_file():
        return
    patterns = [
        line.strip()
        for line in include_file.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not patterns:
        return
    ignored = run_git(main_root, "ls-files", "--others", "--ignored", "--exclude-standard", check=False)
    if ignored.returncode != 0:
        return
    for rel in ignored.stdout.splitlines():
        if any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(Path(rel).name, pat) for pat in patterns):
            src = main_root / rel
            dst = worktree_dir / rel
            if src.is_file() and not src.is_symlink():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)


def maybe_trust_mise(worktree_dir: Path) -> None:
    if not shutil.which("mise"):
        return
    if not any((worktree_dir / name).exists() for name in MISE_CONFIG_FILES):
        return
    try:
        subprocess.run(
            ["mise", "trust", "-q", str(worktree_dir)],
            stdout=sys.stderr,
            stderr=sys.stderr,
            timeout=MISE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def main() -> None:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError as exc:
        fail(f"invalid JSON on stdin: {exc}")

    name = payload.get("name") or ""
    cwd = Path(payload.get("cwd") or os.getcwd()).resolve()
    slug = sanitize_slug(name)

    git_common_dir = resolve_git_common_dir(cwd)
    main_root = git_common_dir.parent.resolve() if git_common_dir.name == ".git" else git_common_dir

    worktree_dir = main_root.parent / "worktrees" / main_root.name / slug

    if worktree_dir.exists():
        if worktree_dir.is_symlink():
            fail(f"refusing symlinked worktree path: {worktree_dir}")
        existing_common = resolve_git_common_dir(worktree_dir)
        if existing_common == git_common_dir:
            print(worktree_dir.resolve())
            return
        fail(f"path exists and belongs to a different repo: {worktree_dir}")

    worktree_dir.parent.mkdir(parents=True, exist_ok=True)
    branch = f"worktree-{slug}"

    if ref_exists(main_root, f"refs/heads/{branch}"):
        cmd = ["worktree", "add", str(worktree_dir), branch]
    else:
        base_ref = resolve_base_ref(cwd, main_root)
        cmd = ["worktree", "add", "-b", branch, str(worktree_dir), base_ref]

    result = run_git(main_root, *cmd, check=False)
    if result.stdout:
        print(result.stdout, file=sys.stderr, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    if result.returncode != 0:
        fail(f"git {' '.join(cmd)} failed with code {result.returncode}")

    copy_worktreeinclude(main_root, worktree_dir)
    maybe_trust_mise(worktree_dir)
    print(worktree_dir.resolve())


if __name__ == "__main__":
    main()
