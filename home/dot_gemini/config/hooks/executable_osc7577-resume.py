#!/usr/bin/env python3
"""osc7577-resume — Register the active Antigravity CLI conversation with OSC 7577.

Usage:
  Wired into ~/.gemini/config/hooks.json on SessionStart and PreInvocation.
  Reads the Antigravity hook JSON payload from stdin and writes an authenticated
  OSC 7577 Program Resume sequence to the ancestor `agy` process's controlling PTY
  so herdr-core automatically runs `agy --resume <conversationId>` in the same
  directory after a crash, server restart, or host reboot.

Preconditions:
  - Running inside a terminal that injects OSC7577_TOKEN (e.g. herdr-core).
  - Always prints `{}` on stdout and exits 0 so it never blocks the agent loop.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def _emit_ok() -> None:
    sys.stdout.write("{}\n")
    sys.stdout.flush()


def _find_agy_linux() -> tuple[int, str, str, str] | None:
    """Return (agy_pid, tty_path, token, proc_cwd) on Linux via /proc."""
    pid = os.getpid()
    agy_pid: int | None = None
    for _ in range(16):
        proc_dir = Path(f"/proc/{pid}")
        try:
            comm = (proc_dir / "comm").read_text(encoding="utf-8", errors="replace").strip()
            status = (proc_dir / "status").read_text(encoding="utf-8", errors="replace")
        except OSError:
            break
        if comm in ("agy", "antigravity"):
            agy_pid = pid
            break
        ppid = 0
        for line in status.splitlines():
            if line.startswith("PPid:"):
                try:
                    ppid = int(line.split()[1])
                except (IndexError, ValueError):
                    ppid = 0
                break
        if ppid <= 1:
            break
        pid = ppid

    if agy_pid is None:
        return None

    proc_dir = Path(f"/proc/{agy_pid}")
    tty_path = ""
    for fd in ("0", "1", "2"):
        try:
            target = os.readlink(proc_dir / "fd" / fd)
        except OSError:
            continue
        if target.startswith("/dev/pts/") or (target.startswith("/dev/tty") and target != "/dev/tty"):
            tty_path = target
            break
    if not tty_path:
        return None

    token = os.environ.get("OSC7577_TOKEN", "")
    if not token:
        try:
            for item in (proc_dir / "environ").read_bytes().split(b"\0"):
                if item.startswith(b"OSC7577_TOKEN="):
                    token = item.split(b"=", 1)[1].decode("utf-8", errors="replace")
                    break
        except OSError:
            pass
    if not token:
        return None

    proc_cwd = ""
    try:
        proc_cwd = os.readlink(proc_dir / "cwd")
    except OSError:
        pass
    return agy_pid, tty_path, token, proc_cwd


def _find_agy_macos() -> tuple[int, str, str, str] | None:
    """Return (agy_pid, tty_path, token, proc_cwd) on macOS via ps."""
    token = os.environ.get("OSC7577_TOKEN", "")
    if not token:
        return None
    pid = os.getpid()
    agy_pid: int | None = None
    tty_path = ""
    for _ in range(16):
        r = subprocess.run(
            ["ps", "-o", "ppid=,tty=,comm=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
        )
        parts = r.stdout.strip().split(None, 2)
        if len(parts) < 3:
            break
        try:
            ppid = int(parts[0])
        except ValueError:
            break
        tty, comm = parts[1], os.path.basename(parts[2].strip())
        if comm in ("agy", "antigravity"):
            agy_pid = pid
            if tty.startswith("ttys"):
                tty_path = f"/dev/{tty}"
            break
        if ppid <= 1:
            break
        pid = ppid

    if agy_pid is None or not tty_path:
        return None
    return agy_pid, tty_path, token, ""


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        _emit_ok()
        return
    if not isinstance(payload, dict):
        _emit_ok()
        return

    # PreInvocation fires before every model call in a turn; only register at turn start.
    inv_num = payload.get("invocationNum")
    if isinstance(inv_num, int) and inv_num > 0:
        _emit_ok()
        return

    conv_id = payload.get("conversationId")
    if not isinstance(conv_id, str) or not conv_id:
        _emit_ok()
        return

    # Never let a child subagent overwrite the pane's top-level interactive conversation.
    root_id = os.environ.get("ANTIGRAVITY_ROOT_CONVERSATION_ID", "")
    if root_id and root_id != conv_id:
        _emit_ok()
        return

    found = _find_agy_linux() if Path("/proc/self").is_dir() else _find_agy_macos()
    if not found:
        _emit_ok()
        return
    agy_pid, tty_path, token, proc_cwd = found

    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        ws = payload.get("workspacePaths")
        cwd = ws[0] if isinstance(ws, list) and ws and isinstance(ws[0], str) else proc_cwd

    argv = ["agy", "--resume", conv_id]
    argv_b64 = ",".join(base64.b64encode(a.encode("utf-8")).decode("ascii") for a in argv)
    parts = [f"pid={agy_pid}", f"time={int(time.time())}", f"argv={argv_b64}"]
    if cwd:
        cwd_b64 = base64.b64encode(cwd.encode("utf-8")).decode("ascii")
        parts.append(f"cwd={cwd_b64}")
    body = ":".join(parts)
    mac = hashlib.sha256(f"{body}:{token}".encode("utf-8")).hexdigest()
    seq = f"\033]7577;{body}:mac={mac}\033\\".encode("ascii")

    try:
        with open(tty_path, "wb", buffering=0) as tty:
            tty.write(seq)
    except OSError:
        pass

    _emit_ok()


if __name__ == "__main__":
    main()
