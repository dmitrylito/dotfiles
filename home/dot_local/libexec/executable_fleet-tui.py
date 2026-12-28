#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "textual>=1.0.0",
# ]
# ///
"""fleet-tui — High-performance split-pane TUI cockpit for the DLCO fleet (DLCO-1/2/3).

Usage:
  fleet          (no arguments on an interactive TTY)
  fleet tui
  ~/.local/libexec/fleet-tui.py

Preconditions:
  - ~/.local/bin/fleet installed on DLCO-1
  - SSH multiplexing + Docker contexts dlco-2 and dlco-3 configured
  - Komodo credentials at ~/.config/secrets/komodo.env (optional)
  - uv available in PATH
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any
import urllib.error
import urllib.request

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, RichLog, Static

FLEET_BIN = shutil.which("fleet") or str(Path.home() / ".local" / "bin" / "fleet")
NODES = ("dlco-1", "dlco-2", "dlco-3")
NODE_META: dict[str, dict[str, Any]] = {
    "dlco-1": {"ip": "192.168.0.11", "local": True, "docker_context": None},
    "dlco-2": {"ip": "192.168.0.12", "local": False, "docker_context": "dlco-2"},
    "dlco-3": {"ip": "192.168.0.13", "local": False, "docker_context": "dlco-3"},
}
DLCO_INFRA_DIR = Path.home() / "Projects" / "dlco-infra"
CHEZMOI_DIR = Path.home() / ".local" / "share" / "chezmoi"
DEFAULT_KOMODO_ENV = Path.home() / ".config" / "secrets" / "komodo.env"

SSH_FAST_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=3"]
EXITED_CODE_RE = re.compile(r"Exited \((\d+)\)")
CRITICAL_PATTERNS = ("komodo", "cer-pg", "patroni", "etcd", "caddy", "cloudflared", "keepalived")

# Single-shot remote/local probe: gathers OS metrics, failed units, ZFS, Docker containers,
# and libvirt VM state (on dlco-2) in one invocation to eliminate redundant SSH round trips.
HOST_PROBE_SCRIPT = r"""
from concurrent.futures import ThreadPoolExecutor
import json, os, pathlib, shutil, socket, subprocess

def cmd_out(argv, timeout=6):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)

def get_failed(user=False):
    argv = ["systemctl"] + (["--user"] if user else []) + ["--failed", "--no-legend", "--plain"]
    rc, out, _ = cmd_out(argv, timeout=4)
    if rc != 0 or not out:
        return []
    return [line.split()[0] for line in out.splitlines() if line.strip()]

def get_zfs():
    if not shutil.which("zpool"):
        return None
    pools = []
    rc, out, _ = cmd_out(["zpool", "list", "-H", "-o", "name,health,cap"], timeout=4)
    if rc == 0 and out:
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                pools.append({"name": parts[0], "health": parts[1], "cap": parts[2]})
    _, out_x, _ = cmd_out(["zpool", "status", "-x"], timeout=4)
    all_healthy = out_x == "all pools are healthy"
    has_data_errors = False
    if not all_healthy and out_x:
        for line in out_x.splitlines():
            s = line.strip()
            if s.startswith("errors:") and "No known data errors" not in s:
                has_data_errors = True
    return {"pools": pools, "all_healthy": all_healthy, "has_data_errors": has_data_errors}

def get_docker():
    fmt = '{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.stack.namespace"}}\t{{.Names}}\t{{.State}}\t{{.Status}}\t{{.Image}}'
    rc, out, err = cmd_out(["docker", "ps", "-a", "--format", fmt], timeout=8)
    if rc != 0:
        return None, (err or out or f"docker exit {rc}")[:80]
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 6:
            rows.append(parts)
    return rows, None

def get_vms():
    if not shutil.which("virsh"):
        return None
    rc, out, _ = cmd_out(["virsh", "-r", "-c", "qemu:///system", "list", "--all"], timeout=5)
    if rc != 0:
        return {}
    vms = {}
    for line in out.splitlines()[2:]:
        parts = line.split()
        if len(parts) >= 3:
            vms[parts[1]] = " ".join(parts[2:])
    return vms

def get_cz_sha():
    cz_dir = pathlib.Path.home() / ".local" / "share" / "chezmoi"
    if not (cz_dir / ".git").exists():
        return None
    rc, out, _ = cmd_out(["git", "-C", str(cz_dir), "rev-parse", "--short", "HEAD"], timeout=3)
    return out if rc == 0 else None

uptime_s = None
try:
    uptime_s = float(pathlib.Path("/proc/uptime").read_text().split()[0])
except Exception:
    pass

load = [round(x, 2) for x in os.getloadavg()]
mem_total_gb = mem_used_gb = mem_pct = None
try:
    mi = {}
    for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("MemTotal:", "MemAvailable:"):
            mi[parts[0][:-1]] = int(parts[1])
    if "MemTotal" in mi and "MemAvailable" in mi and mi["MemTotal"] > 0:
        tot = mi["MemTotal"]
        used = max(0, tot - mi["MemAvailable"])
        mem_total_gb = round(tot / (1024**2), 1)
        mem_used_gb = round(used / (1024**2), 1)
        mem_pct = round((used / tot) * 100, 1)
except Exception:
    pass

running_kernel = os.uname().release
modules_root = pathlib.Path("/usr/lib/modules")
installed_kernels = []
if modules_root.is_dir():
    for entry in sorted(modules_root.iterdir()):
        if (entry / "modules.builtin").is_file():
            installed_kernels.append(entry.name)
reboot_needed = bool(installed_kernels) and (running_kernel not in installed_kernels)

du = shutil.disk_usage("/")
root_pct = round((du.used / du.total) * 100, 1) if du.total else 0.0

with ThreadPoolExecutor(max_workers=6) as pool:
    f_sys = pool.submit(get_failed, False)
    f_usr = pool.submit(get_failed, True)
    f_zfs = pool.submit(get_zfs)
    f_doc = pool.submit(get_docker)
    f_vms = pool.submit(get_vms)
    f_cz = pool.submit(get_cz_sha)
    failed_sys = f_sys.result()
    failed_usr = f_usr.result()
    zfs = f_zfs.result()
    containers, docker_err = f_doc.result()
    vms = f_vms.result()
    cz_sha = f_cz.result()

print(json.dumps({
    "hostname": socket.gethostname(),
    "uptime_seconds": uptime_s,
    "load_avg": load,
    "mem_used_gb": mem_used_gb,
    "mem_total_gb": mem_total_gb,
    "mem_pct": mem_pct,
    "kernel_running": running_kernel,
    "kernel_installed": installed_kernels,
    "reboot_needed": reboot_needed,
    "root_disk_pct": root_pct,
    "root_disk_used_gb": round(du.used / (1024**3), 1),
    "root_disk_total_gb": round(du.total / (1024**3), 1),
    "failed_system_units": failed_sys,
    "failed_user_units": failed_usr,
    "zfs": zfs,
    "chezmoi_sha": cz_sha,
    "containers": containers,
    "docker_error": docker_err,
    "vms": vms,
}))
"""


def _fmt_uptime(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    total = int(seconds)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        return f"{days}d{hours}h"
    if hours:
        return f"{hours}h{mins}m"
    return f"{mins}m"


def _short_status(status: str) -> str:
    s = status.strip()
    for old, new in (
        (" (healthy)", " ✓"),
        (" (unhealthy)", " ✗"),
        (" (health: starting)", " …"),
        ("About an hour", "1h"),
        ("About a minute", "1m"),
        (" seconds", "s"),
        (" second", "s"),
        (" minutes", "m"),
        (" minute", "m"),
        (" hours", "h"),
        (" hour", "h"),
        (" days", "d"),
        (" day", "d"),
        (" weeks", "w"),
        (" week", "w"),
        (" months", "mo"),
        (" month", "mo"),
        (" ago", ""),
        ("Up ", "up "),
    ):
        s = s.replace(old, new)
    return s


def _classify_container(state: str, status: str) -> tuple[str, int | None]:
    st = state.lower()
    if st == "running":
        if "(unhealthy)" in status.lower():
            return "issue", None
        return "running", None
    if st in ("restarting", "dead", "error"):
        return "issue", None
    if st == "paused":
        return "paused", None
    if st == "created":
        return "stopped", None
    if st == "exited":
        m = EXITED_CODE_RE.search(status)
        code = int(m.group(1)) if m else 1
        return ("exited_ok", 0) if code == 0 else ("issue", code)
    return "stopped", None


def _short_container_name(name: str, stack: str, is_swarm: bool) -> str:
    if is_swarm and "." in name:
        parts = name.split(".")
        if len(parts) >= 3:
            service = parts[0].removeprefix(f"{stack}_")
            return f"{service} [{parts[-1][:7]}]"
    prefix = f"{stack}-"
    if stack != "(standalone)" and name.startswith(prefix) and len(name) > len(prefix):
        return name[len(prefix):]
    return name


def _docker_cmd(host: str) -> list[str]:
    ctx = NODE_META[host]["docker_context"]
    return ["docker", "--context", ctx] if ctx else ["docker"]


def _is_critical_target(stack_name: str, container_names: list[str]) -> bool:
    hay = " ".join([stack_name, *container_names]).lower()
    return any(p in hay for p in CRITICAL_PATTERNS)


def _agent_env() -> dict[str, str]:
    env = os.environ.copy()
    runtime_dir = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    sock = Path(runtime_dir) / "ssh-agent.socket"
    if sock.is_socket():
        env["SSH_AUTH_SOCK"] = str(sock)
    env["PYTHONUNBUFFERED"] = "1"
    env["ANSIBLE_FORCE_COLOR"] = "1"
    return env


def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        values[key] = val
    return values


def _probe_host(host: str) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
    meta = NODE_META[host]
    if meta["local"]:
        cmd = [sys.executable, "-c", HOST_PROBE_SCRIPT]
    else:
        cmd = ["ssh", *SSH_FAST_OPTS, host, f"python3 -c {shlex.quote(HOST_PROBE_SCRIPT)}"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
    except subprocess.TimeoutExpired:
        node = {"name": host, "ip": meta["ip"], "reachable": False, "error": "timed out"}
        return node, [], None
    except OSError as exc:
        node = {"name": host, "ip": meta["ip"], "reachable": False, "error": str(exc)}
        return node, [], None

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        node = {"name": host, "ip": meta["ip"], "reachable": False, "error": err[:80]}
        return node, [], None

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        node = {"name": host, "ip": meta["ip"], "reachable": False, "error": f"bad json: {exc}"}
        return node, [], None

    payload["name"] = host
    payload["ip"] = meta["ip"]
    payload["reachable"] = True

    containers: list[dict[str, Any]] = []
    raw_ctrs = payload.pop("containers", None)
    docker_err = payload.pop("docker_error", None)
    if docker_err:
        containers.append({
            "host": host,
            "stack": "<docker-error>",
            "is_swarm": False,
            "name": "<error>",
            "state": "error",
            "status": docker_err[:40],
            "image": "",
            "kind": "issue",
            "exit_code": None,
        })
    elif raw_ctrs:
        for parts in raw_ctrs:
            compose_proj, swarm_ns, name, state, status, image = parts
            is_swarm = bool(swarm_ns and not compose_proj)
            stack = compose_proj or swarm_ns or "(standalone)"
            kind, code = _classify_container(state, status)
            containers.append({
                "host": host,
                "stack": stack,
                "is_swarm": is_swarm,
                "name": name,
                "state": state,
                "status": status,
                "image": image,
                "kind": kind,
                "exit_code": code,
            })

    vms = payload.pop("vms", None)
    vm_state: str | None = None
    if vms is not None:
        vm_state = vms.get("vspc", "none")

    return payload, containers, vm_state


def _build_stacks(by_host: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for h in NODES:
        for c in by_host.get(h, []):
            key = (c["host"], c["stack"])
            entry = grouped.get(key)
            if entry is None:
                entry = {
                    "id": f"{c['host']}:{c['stack']}",
                    "host": c["host"],
                    "stack": c["stack"],
                    "is_swarm": c["is_swarm"],
                    "containers": [],
                }
                grouped[key] = entry
            entry["containers"].append(c)

    stacks: list[dict[str, Any]] = []
    kind_order = {"issue": 0, "running": 1, "paused": 2, "exited_ok": 3, "stopped": 4}
    for entry in grouped.values():
        ctrs = entry["containers"]
        ctrs.sort(key=lambda c: (kind_order.get(c["kind"], 9), c["name"]))
        running = sum(1 for c in ctrs if c["kind"] == "running")
        issues = sum(1 for c in ctrs if c["kind"] == "issue")
        exited_ok = sum(1 for c in ctrs if c["kind"] == "exited_ok")
        stopped = sum(1 for c in ctrs if c["kind"] in ("stopped", "paused"))
        if issues > 0:
            stack_state, sort_bucket = "issue", 0
        elif running > 0:
            stack_state, sort_bucket = "running", 1
        else:
            stack_state, sort_bucket = "stopped", 2
        entry["running"] = running
        entry["issues"] = issues
        entry["exited_ok"] = exited_ok
        entry["stopped"] = stopped
        entry["stack_state"] = stack_state
        entry["sort_bucket"] = sort_bucket
        stacks.append(entry)

    host_rank = {h: i for i, h in enumerate(NODES)}
    stacks.sort(key=lambda s: (s["sort_bucket"], host_rank.get(s["host"], 9), s["stack"]))
    return stacks


def _probe_patroni_all() -> dict[str, dict[str, Any]]:
    def _one(name: str) -> dict[str, Any]:
        ip = NODE_META[name]["ip"]
        url = f"http://{ip}:8008/patroni"
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return {
                "node": name,
                "reachable": True,
                "state": data.get("state", "unknown"),
                "role": data.get("role", "unknown"),
                "sync_standby": bool(data.get("sync_standby", False)),
                "timeline": data.get("timeline"),
            }
        except urllib.error.HTTPError as exc:
            try:
                data = json.loads(exc.read().decode("utf-8", errors="replace"))
                return {
                    "node": name,
                    "reachable": True,
                    "state": data.get("state", f"http-{exc.code}"),
                    "role": data.get("role", "unknown"),
                    "sync_standby": bool(data.get("sync_standby", False)),
                    "timeline": data.get("timeline"),
                }
            except Exception:
                return {"node": name, "reachable": False, "error": f"HTTP {exc.code}"}
        except Exception as exc:
            return {"node": name, "reachable": False, "error": str(exc)}

    with ThreadPoolExecutor(max_workers=len(NODES)) as pool:
        futs = {n: pool.submit(_one, n) for n in NODES}
        return {n: f.result() for n, f in futs.items()}


def _probe_swarm() -> dict[str, dict[str, Any]]:
    try:
        r = subprocess.run(
            ["docker", "node", "ls", "--format", "{{json .}}"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if r.returncode != 0:
            return {}
        out: dict[str, dict[str, Any]] = {}
        for line in r.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            hn = str(item.get("Hostname", "")).lower()
            out[hn] = {
                "hostname": hn,
                "status": item.get("Status", ""),
                "availability": item.get("Availability", ""),
                "manager_status": item.get("ManagerStatus", "") or "Worker",
                "engine_version": item.get("EngineVersion", ""),
            }
        return out
    except Exception:
        return {}


def _probe_komodo() -> dict[str, Any]:
    env_path = Path(os.environ.get("KOMODO_ENV_FILE", str(DEFAULT_KOMODO_ENV))).expanduser()
    if not env_path.is_file():
        return {"available": False, "note": "no credentials"}
    try:
        env = _load_env_file(env_path)
    except OSError as exc:
        return {"available": False, "note": str(exc)}
    url = env.get("KOMODO_URL", "http://192.168.0.13:9120").rstrip("/")
    key = env.get("KOMODO_API_KEY", "")
    secret = env.get("KOMODO_API_SECRET", "")
    if not key or not secret:
        return {"available": False, "note": "missing api key/secret"}

    def _read(op: str, params: dict[str, Any] | None = None) -> Any:
        body = json.dumps({"type": op, "params": params or {}}).encode("utf-8")
        req = urllib.request.Request(
            f"{url}/read",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Api-Key": key,
                "X-Api-Secret": secret,
            },
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_srv = pool.submit(_read, "ListServers")
            f_stk = pool.submit(_read, "ListStacks")
            f_swm = pool.submit(_read, "ListSwarms")
            f_alr = pool.submit(_read, "ListAlerts", {"query": {"resolved": False}, "page": 0})
            servers_raw = f_srv.result()
            stacks_raw = f_stk.result()
            swarms_raw = f_swm.result()
            alerts_raw = f_alr.result()
    except Exception as exc:
        return {"available": False, "note": str(exc)}

    unhealthy = []
    running = 0
    for st in stacks_raw:
        info = st.get("info", {})
        state = info.get("state", "unknown")
        if str(state).lower() == "running":
            running += 1
        else:
            unhealthy.append({
                "name": st.get("name"),
                "state": state,
                "status": info.get("status", ""),
                "target": info.get("server_name") or info.get("swarm_name") or "",
            })
    alerts = []
    for al in alerts_raw.get("alerts", []):
        ad = al.get("data", {})
        inner = ad.get("data", {}) if isinstance(ad, dict) else {}
        alerts.append({
            "level": al.get("level"),
            "type": ad.get("type") if isinstance(ad, dict) else "",
            "resource": inner.get("name") if isinstance(inner, dict) else "",
        })
    return {
        "available": True,
        "servers": [
            {"name": s.get("name"), "state": s.get("info", {}).get("state")}
            for s in servers_raw
        ],
        "swarms": [
            {"name": sw.get("name"), "state": sw.get("info", {}).get("state")}
            for sw in swarms_raw
        ],
        "stacks_total": len(stacks_raw),
        "stacks_running": running,
        "unhealthy_stacks": unhealthy,
        "open_alerts": alerts,
    }


def _probe_repos() -> dict[str, Any]:
    def _git(repo: Path, *args: str) -> tuple[int, str]:
        try:
            r = subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            return r.returncode, r.stdout.strip()
        except Exception:
            return 1, ""

    with ThreadPoolExecutor(max_workers=6) as pool:
        f_cz_sha = pool.submit(_git, CHEZMOI_DIR, "rev-parse", "--short", "HEAD")
        f_cz_dirty = pool.submit(_git, CHEZMOI_DIR, "status", "--porcelain")
        infra_ok = DLCO_INFRA_DIR.is_dir()
        f_ib = f_is = f_id = f_ia = None
        if infra_ok:
            f_ib = pool.submit(_git, DLCO_INFRA_DIR, "rev-parse", "--abbrev-ref", "HEAD")
            f_is = pool.submit(_git, DLCO_INFRA_DIR, "rev-parse", "--short", "HEAD")
            f_id = pool.submit(_git, DLCO_INFRA_DIR, "status", "--porcelain")
            f_ia = pool.submit(_git, DLCO_INFRA_DIR, "rev-list", "--count", "origin/prod..HEAD")

        cz_sha = f_cz_sha.result()[1] or "?"
        cz_dirty = len([ln for ln in f_cz_dirty.result()[1].splitlines() if ln.strip()])
        infra: dict[str, Any] = {"present": infra_ok}
        if infra_ok:
            assert f_ib and f_is and f_id and f_ia
            dirty_lines = [ln for ln in f_id.result()[1].splitlines() if ln.strip()]
            rc_a, out_a = f_ia.result()
            infra.update({
                "branch": f_ib.result()[1] or "?",
                "sha": f_is.result()[1] or "?",
                "dirty": bool(dirty_lines),
                "dirty_count": len(dirty_lines),
                "ahead_of_prod": int(out_a) if rc_a == 0 and out_a.isdigit() else 0,
            })

    return {
        "chezmoi": {"sha": cz_sha, "source_dirty_count": cz_dirty},
        "dlco_infra": infra,
    }


def _probe_auth_unlocked() -> bool:
    sock = f"/run/user/{os.getuid()}/ssh-agent.socket"
    env = os.environ.copy()
    if Path(sock).is_socket():
        env["SSH_AUTH_SOCK"] = sock
    try:
        proc = subprocess.run(["ssh-add", "-l"], capture_output=True, text=True, env=env, timeout=2, check=False)
        return proc.returncode == 0 and "dlco-sudo" in proc.stdout
    except Exception:
        return False


def _patroni_quorum_summary(patroni: dict[str, dict[str, Any]]) -> tuple[bool, str, str]:
    """Return (quorum_ok, leader_name, human_summary)."""
    healthy = []
    leader = "none"
    for h in NODES:
        p = patroni.get(h)
        if not p or not p.get("reachable"):
            continue
        state = str(p.get("state", "")).lower()
        role = str(p.get("role", "")).lower()
        if state in ("running", "streaming"):
            healthy.append(h)
        if role in ("primary", "leader", "master"):
            leader = h
    ok = len(healthy) >= 3 and leader != "none"
    summary = f"{len(healthy)}/3 healthy · leader={leader}"
    return ok, leader, summary


class ConfirmModal(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.6);
    }
    #confirm-box {
        width: 58;
        height: auto;
        border: round #e0af68;
        background: #1a1b26;
        padding: 1 2;
    }
    #confirm-box.danger {
        border: round #f7768e;
    }
    #confirm-title {
        text-style: bold;
        color: #e0af68;
        margin-bottom: 1;
    }
    #confirm-box.danger #confirm-title {
        color: #f7768e;
    }
    #confirm-body {
        color: #c0caf5;
    }
    #confirm-buttons {
        margin-top: 1;
        height: auto;
        align-horizontal: right;
    }
    #confirm-buttons Button {
        margin-left: 1;
        min-width: 12;
    }
    """

    BINDINGS = [
        Binding("y", "confirm", "Yes", show=False),
        Binding("n", "cancel", "No", show=False),
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(
        self,
        title: str,
        body: str,
        confirm_label: str = "Confirm [y]",
        *,
        danger: bool = False,
    ) -> None:
        super().__init__()
        self._title = title
        self._body = body
        self._confirm_label = confirm_label
        self._danger = danger

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-box", classes="danger" if self._danger else ""):
            yield Static(self._title, id="confirm-title")
            yield Static(self._body, id="confirm-body")
            with Horizontal(id="confirm-buttons"):
                yield Button("Cancel [n]", id="cancel")
                yield Button(
                    self._confirm_label,
                    variant="error" if self._danger else "warning",
                    id="confirm",
                )

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#confirm")
    def _on_confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#cancel")
    def _on_cancel(self) -> None:
        self.dismiss(False)


class RebootModal(ModalScreen[dict[str, Any] | None]):
    DEFAULT_CSS = """
    RebootModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #reboot-box {
        width: 72;
        height: auto;
        border: round #e0af68;
        background: #1a1b26;
        padding: 1 2;
    }
    #reboot-title {
        text-style: bold;
        color: #e0af68;
        margin-bottom: 1;
    }
    #reboot-preflight {
        color: #c0caf5;
        margin-bottom: 1;
    }
    #reboot-force-status {
        color: #9aa5ce;
        margin-bottom: 1;
    }
    .modal-row {
        height: auto;
        margin-bottom: 1;
    }
    .modal-row Button {
        margin-right: 1;
    }
    #reboot-footer {
        height: auto;
        align-horizontal: right;
    }
    #reboot-footer Button {
        margin-left: 1;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("1", "choose('remotes')", "Remotes", show=False),
        Binding("2", "choose('all')", "All", show=False),
        Binding("3", "choose('dlco-2')", "DLCO-2", show=False),
        Binding("4", "choose('dlco-3')", "DLCO-3", show=False),
        Binding("5", "choose('dlco-1')", "DLCO-1", show=False),
        Binding("f", "toggle_force", "Force", show=False),
        Binding("c", "choose('cancel_local')", "Cancel Local", show=False),
    ]

    def __init__(
        self,
        nodes: dict[str, dict[str, Any]],
        patroni: dict[str, dict[str, Any]],
        vm_state: str,
        auth_unlocked: bool,
    ) -> None:
        super().__init__()
        self._host_nodes = nodes
        self._patroni = patroni
        self._vm_state = vm_state
        self._auth_unlocked = auth_unlocked
        self._force = False

    def _preflight_text(self) -> Text:
        t = Text()
        for h in NODES:
            n = self._host_nodes.get(h)
            t.append(f"  {h:<7} ", style="bold #7aa2f7")
            if not n or not n.get("reachable"):
                t.append("UNREACHABLE\n", style="bold #f7768e")
                continue
            rk = n.get("kernel_running", "?")
            ik_list = n.get("kernel_installed") or []
            ik = ik_list[-1] if ik_list else rk
            if n.get("reboot_needed"):
                t.append(f"{rk} → {ik} ", style="#e0af68")
                t.append("[REBOOT NEEDED]\n", style="bold #e0af68")
            else:
                t.append(f"{rk} ", style="#9aa5ce")
                t.append("[current]\n", style="#9ece6a")

        t.append("\n")
        q_ok, _, q_sum = _patroni_quorum_summary(self._patroni)
        t.append("  Patroni ", style="#565f89")
        t.append(q_sum, style="#9ece6a" if q_ok else "bold #f7768e")
        if not q_ok:
            t.append("  ⚠ quorum degraded!", style="bold #f7768e")
        t.append("\n")

        t.append("  vspc    ", style="#565f89")
        if self._vm_state == "running":
            t.append("running on dlco-2  ⚠ rebooting dlco-2 will affect VM\n", style="bold #e0af68")
        else:
            t.append(f"{self._vm_state}\n", style="#9aa5ce")

        t.append("  sudo    ", style="#565f89")
        if self._auth_unlocked:
            t.append("unlocked (fleet auth active)", style="#9ece6a")
        else:
            t.append("locked (will prompt via fleet auth)", style="#e0af68")
        return t

    def _force_text(self) -> Text:
        t = Text("  [f] Force reboot even if kernel current: ", style="#9aa5ce")
        if self._force:
            t.append("ON (--force)", style="bold #f7768e")
        else:
            t.append("OFF (kernel updates only)", style="#9ece6a")
        return t

    def compose(self) -> ComposeResult:
        with Vertical(id="reboot-box"):
            yield Static("Safe Rolling Reboot (Patroni-checked)", id="reboot-title")
            yield Static(self._preflight_text(), id="reboot-preflight")
            yield Static(self._force_text(), id="reboot-force-status")
            with Horizontal(classes="modal-row"):
                yield Button("[1] Rolling Remotes (d2→d3)", variant="warning", id="rb-remotes")
                yield Button("[2] Rolling All (d2→d3→d1)", variant="error", id="rb-all")
            with Horizontal(classes="modal-row"):
                yield Button("[3] dlco-2", id="rb-dlco-2")
                yield Button("[4] dlco-3", id="rb-dlco-3")
                yield Button("[5] dlco-1 (+1m)", variant="warning", id="rb-dlco-1")
                yield Button("[f] Force", id="rb-force")
            with Horizontal(id="reboot-footer"):
                yield Button("[c] Cancel dlco-1 shutdown", id="rb-cancel-local")
                yield Button("Close [Esc]", id="rb-close")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_toggle_force(self) -> None:
        self._force = not self._force
        self.query_one("#reboot-force-status", Static).update(self._force_text())

    def action_choose(self, target: str) -> None:
        self.dismiss({"target": target, "force": self._force})

    @on(Button.Pressed)
    def _on_btn(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "rb-close":
            self.dismiss(None)
        elif bid == "rb-force":
            self.action_toggle_force()
        elif bid == "rb-remotes":
            self.action_choose("remotes")
        elif bid == "rb-all":
            self.action_choose("all")
        elif bid == "rb-dlco-2":
            self.action_choose("dlco-2")
        elif bid == "rb-dlco-3":
            self.action_choose("dlco-3")
        elif bid == "rb-dlco-1":
            self.action_choose("dlco-1")
        elif bid == "rb-cancel-local":
            self.action_choose("cancel_local")


class UpdateModal(ModalScreen[dict[str, Any] | None]):
    DEFAULT_CSS = """
    UpdateModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #update-box {
        width: 68;
        height: auto;
        border: round #7aa2f7;
        background: #1a1b26;
        padding: 1 2;
    }
    #update-title {
        text-style: bold;
        color: #7aa2f7;
        margin-bottom: 1;
    }
    #update-body {
        color: #c0caf5;
        margin-bottom: 1;
    }
    .modal-row {
        height: auto;
        margin-bottom: 1;
    }
    .modal-row Button {
        margin-right: 1;
    }
    #update-footer {
        height: auto;
        align-horizontal: right;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("1", "choose('all')", "All", show=False),
        Binding("2", "choose('all_reboot')", "All+Reboot", show=False),
        Binding("3", "choose('all_reboot_local')", "All+RebootAll", show=False),
        Binding("4", "choose('dlco-1')", "DLCO-1", show=False),
        Binding("5", "choose('dlco-2')", "DLCO-2", show=False),
        Binding("6", "choose('dlco-3')", "DLCO-3", show=False),
    ]

    def __init__(self, host_filter: str) -> None:
        super().__init__()
        self._host_filter = host_filter

    def compose(self) -> ComposeResult:
        scope_hint = f"Active host filter: {self._host_filter}" if self._host_filter != "all" else "Scope: all nodes"
        with Vertical(id="update-box"):
            yield Static("Update Fleet Packages", id="update-title")
            yield Static(
                f"Runs pacman -Syu, yay -Sua, mise, and chezmoi via fleet auth.\n{scope_hint}",
                id="update-body",
            )
            with Horizontal(classes="modal-row"):
                yield Button("[1] All nodes", variant="primary", id="u-all")
                yield Button("[2] All + Reboot remotes", variant="warning", id="u-all-rb")
                yield Button("[3] All + Reboot ALL", variant="error", id="u-all-rbl")
            with Horizontal(classes="modal-row"):
                yield Button("[4] dlco-1 only", id="u-d1")
                yield Button("[5] dlco-2 only", id="u-d2")
                yield Button("[6] dlco-3 only", id="u-d3")
            with Horizontal(id="update-footer"):
                yield Button("Close [Esc]", id="u-close")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_choose(self, mode: str) -> None:
        self.dismiss({"mode": mode})

    @on(Button.Pressed)
    def _on_btn(self, event: Button.Pressed) -> None:
        mapping = {
            "u-all": "all",
            "u-all-rb": "all_reboot",
            "u-all-rbl": "all_reboot_local",
            "u-d1": "dlco-1",
            "u-d2": "dlco-2",
            "u-d3": "dlco-3",
        }
        bid = event.button.id or ""
        if bid in mapping:
            self.dismiss({"mode": mapping[bid]})
        else:
            self.dismiss(None)


class VmModal(ModalScreen[str | None]):
    DEFAULT_CSS = """
    VmModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #vm-box {
        width: 58;
        height: auto;
        border: round #bb9af7;
        background: #1a1b26;
        padding: 1 2;
    }
    #vm-title {
        text-style: bold;
        color: #bb9af7;
        margin-bottom: 1;
    }
    #vm-body {
        color: #c0caf5;
        margin-bottom: 1;
    }
    .modal-row {
        height: auto;
        margin-bottom: 1;
    }
    .modal-row Button {
        margin-right: 1;
    }
    #vm-footer {
        height: auto;
        align-horizontal: right;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("1", "choose('start')", "Start", show=False),
        Binding("2", "choose('shutdown')", "Shutdown", show=False),
        Binding("3", "choose('reboot')", "Reboot", show=False),
        Binding("4", "choose('status')", "Status", show=False),
    ]

    def __init__(self, vm_state: str) -> None:
        super().__init__()
        self._vm_state = vm_state

    def compose(self) -> ComposeResult:
        with Vertical(id="vm-box"):
            yield Static("VM Control — vspc (DLCO-2)", id="vm-title")
            yield Static(f"Current state: {self._vm_state}", id="vm-body")
            with Horizontal(classes="modal-row"):
                yield Button("[1] Start", variant="success", id="vm-start")
                yield Button("[2] Shutdown", variant="warning", id="vm-shutdown")
                yield Button("[3] Reboot", variant="warning", id="vm-reboot")
                yield Button("[4] Status", id="vm-status")
            with Horizontal(id="vm-footer"):
                yield Button("Close [Esc]", id="vm-close")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_choose(self, action: str) -> None:
        self.dismiss(action)

    @on(Button.Pressed)
    def _on_btn(self, event: Button.Pressed) -> None:
        mapping = {
            "vm-start": "start",
            "vm-shutdown": "shutdown",
            "vm-reboot": "reboot",
            "vm-status": "status",
        }
        bid = event.button.id or ""
        self.dismiss(mapping.get(bid))


class RunCommandModal(ModalScreen[tuple[str, str] | None]):
    DEFAULT_CSS = """
    RunCommandModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #run-box {
        width: 68;
        height: auto;
        border: round #7dcfff;
        background: #1a1b26;
        padding: 1 2;
    }
    #run-title {
        text-style: bold;
        color: #7dcfff;
        margin-bottom: 1;
    }
    #run-box Input {
        margin-bottom: 1;
    }
    #run-buttons {
        height: auto;
        align-horizontal: right;
    }
    #run-buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel", show=False)]

    def __init__(self, default_target: str) -> None:
        super().__init__()
        self._default_target = default_target

    def compose(self) -> ComposeResult:
        with Vertical(id="run-box"):
            yield Static("Run Command Across Fleet (fleet run)", id="run-title")
            yield Input(value=self._default_target, placeholder="target: all | remotes | dlco-1,dlco-2", id="run-target")
            yield Input(placeholder="command (e.g. uptime, df -h /, uname -r)", id="run-cmd")
            with Horizontal(id="run-buttons"):
                yield Button("Cancel [Esc]", id="run-cancel")
                yield Button("Run [Enter]", variant="primary", id="run-ok")

    def on_mount(self) -> None:
        self.query_one("#run-cmd", Input).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _submit(self) -> None:
        target = self.query_one("#run-target", Input).value.strip() or "all"
        cmd = self.query_one("#run-cmd", Input).value.strip()
        if not cmd:
            self.dismiss(None)
            return
        self.dismiss((target, cmd))

    @on(Input.Submitted, "#run-cmd")
    def _on_submit_cmd(self) -> None:
        self._submit()

    @on(Input.Submitted, "#run-target")
    def _on_submit_target(self) -> None:
        self.query_one("#run-cmd", Input).focus()

    @on(Button.Pressed, "#run-ok")
    def _on_ok(self) -> None:
        self._submit()

    @on(Button.Pressed, "#run-cancel")
    def _on_cancel(self) -> None:
        self.dismiss(None)


class HelpModal(ModalScreen[None]):
    DEFAULT_CSS = """
    HelpModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #help-box {
        width: 74;
        height: auto;
        border: round #7aa2f7;
        background: #1a1b26;
        padding: 1 2;
    }
    #help-title {
        text-style: bold;
        color: #7aa2f7;
        margin-bottom: 1;
    }
    #help-body {
        color: #c0caf5;
    }
    """

    BINDINGS = [
        Binding("escape", "close", "Close", show=False),
        Binding("question_mark", "close", "Close", show=False),
        Binding("q", "close", "Close", show=False),
    ]

    def compose(self) -> ComposeResult:
        t = Text()
        sections = [
            ("Navigation", [
                ("0 / 1 / 2 / 3", "Filter all / dlco-1 / dlco-2 / dlco-3 (or click card)"),
                ("/", "Filter stacks & containers (Esc clears)"),
                ("j / k / g / G", "Move / scroll focused pane (Ctrl+d/u half-page)"),
                ("Tab", "Switch focus between Stacks and Output pane"),
                ("Enter / Space", "Expand/collapse stack · Enter on container = logs"),
                ("h / l-arrow / r-arrow", "Collapse to stack / expand stack"),
                ("e", "Expand / collapse all visible stacks"),
            ]),
            ("Logs & Inspection", [
                ("o", "Live Fleet Overview (nodes, Patroni, Komodo, issues)"),
                ("l", "Tail logs snapshot (parallel for stacks)"),
                ("f", "Follow logs live (container or multi-container stack)"),
                ("i", "Inspect container/stack (health, ports, mounts, CPU/RAM)"),
                ("F", "Show failed systemd units + journalctl logs"),
                ("x", "Stop active log follow / running command"),
            ]),
            ("Operations", [
                ("R / S", "Restart / Start-or-Stop selected container or stack"),
                ("b", "Safe rolling Reboot menu (Patroni & kernel pre-flight)"),
                ("u", "Update packages menu (all, single host, or +reboot)"),
                ("V", "Manage vspc VM on dlco-2 (start/shutdown/reboot)"),
                ("v / s / d", "Validate / Sync chezmoi / Deploy dlco-infra"),
                ("!", "Run ad-hoc command via fleet run"),
                ("a / r / q", "Toggle sudo auth / Refresh now / Quit"),
            ]),
        ]
        for sec_idx, (heading, items) in enumerate(sections):
            if sec_idx:
                t.append("\n")
            t.append(f"{heading}\n", style="bold #bb9af7")
            for k, desc in items:
                t.append(f"  {k:<22} ", style="bold #7aa2f7")
                t.append(f"{desc}\n", style="#c0caf5")
        t.append("\nPress Esc or ? to close.", style="#565f89")

        with Vertical(id="help-box"):
            yield Static("DLCO Fleet TUI — Keybindings", id="help-title")
            yield Static(t, id="help-body")

    def action_close(self) -> None:
        self.dismiss(None)


class NodeCard(Static):
    def __init__(self, host: str, index: int) -> None:
        super().__init__(id=f"card-{host}", classes="node-card")
        self.host = host
        self.index = index
        self.border_title = f"[{index}] {host.upper()}"

    def on_click(self) -> None:
        self.app.action_filter_host(self.host)  # type: ignore[attr-defined]


class FleetApp(App[None]):
    ENABLE_COMMAND_PALETTE = False

    CSS = """
    Screen {
        background: transparent;
        color: #c0caf5;
        layout: vertical;
    }
    #topbar {
        height: 1;
        padding: 0 1;
        background: #1a1b26;
        color: #c0caf5;
    }
    #nodes-row {
        height: 4;
        margin: 0 1;
    }
    .node-card {
        width: 1fr;
        height: 4;
        border: round #3b4261;
        background: transparent;
        padding: 0 1;
        border-title-color: #7aa2f7;
        border-title-style: bold;
    }
    .node-card.active-filter {
        border: round #7aa2f7;
        border-title-color: #bb9af7;
    }
    .node-card.down {
        border: round #f7768e;
        border-title-color: #f7768e;
    }
    .node-card.reboot-needed {
        border-title-color: #e0af68;
    }
    #workspace {
        height: 1fr;
        margin: 0 1;
    }
    #left-pane {
        width: 44%;
        min-width: 40;
        height: 1fr;
        border: round #3b4261;
        background: transparent;
        border-title-color: #7aa2f7;
        margin-right: 1;
    }
    #left-pane:focus-within {
        border: round #7aa2f7;
    }
    #search-input {
        height: 1;
        border: none;
        background: #1f2335;
        color: #c0caf5;
        padding: 0 1;
        display: none;
    }
    #search-input.visible {
        display: block;
    }
    #stacks-table {
        height: 1fr;
        background: transparent;
        scrollbar-size: 1 1;
    }
    #stacks-table > .datatable--header {
        background: transparent;
        color: #565f89;
        text-style: bold;
    }
    #stacks-table > .datatable--cursor {
        background: #283457;
        color: #c0caf5;
        text-style: bold;
    }
    #right-pane {
        width: 1fr;
        height: 1fr;
        border: round #3b4261;
        background: transparent;
        border-title-color: #7dcfff;
    }
    #right-pane:focus-within {
        border: round #7dcfff;
    }
    #output-log {
        height: 1fr;
        background: transparent;
        padding: 0 1;
        scrollbar-size: 1 1;
    }
    #keybar {
        height: 1;
        padding: 0 1;
        background: #1a1b26;
        color: #565f89;
    }
    """

    BINDINGS = [
        Binding("q", "quit_app", "Quit", show=False),
        Binding("r", "refresh", "Refresh", show=False),
        Binding("/", "focus_search", "Search", show=False),
        Binding("escape", "escape_action", "Esc", show=False),
        Binding("tab", "toggle_pane_focus", "Pane", show=False),
        Binding("j", "nav_down", "Down", show=False),
        Binding("k", "nav_up", "Up", show=False),
        Binding("g", "nav_top", "Top", show=False),
        Binding("G", "nav_bottom", "Bottom", show=False),
        Binding("ctrl+d", "nav_half_down", "HalfDown", show=False),
        Binding("ctrl+u", "nav_half_up", "HalfUp", show=False),
        Binding("h", "collapse_or_parent", "Collapse", show=False),
        Binding("left", "collapse_or_parent", "Collapse", show=False),
        Binding("right", "expand_selected", "Expand", show=False),
        Binding("space", "toggle_selected", "Toggle", show=False),
        Binding("e", "toggle_expand_all", "Expand All", show=False),
        Binding("0", "filter_host('all')", "All", show=False),
        Binding("1", "filter_host('dlco-1')", "DLCO-1", show=False),
        Binding("2", "filter_host('dlco-2')", "DLCO-2", show=False),
        Binding("3", "filter_host('dlco-3')", "DLCO-3", show=False),
        Binding("o", "show_overview", "Overview", show=False),
        Binding("l", "logs", "Logs", show=False),
        Binding("f", "follow_logs", "Follow", show=False),
        Binding("i", "inspect_selected", "Inspect", show=False),
        Binding("F", "failed_units", "Failed Units", show=False),
        Binding("x", "stop_active", "Stop", show=False),
        Binding("R", "restart_selected", "Restart", show=False),
        Binding("S", "start_stop_selected", "Start/Stop", show=False),
        Binding("b", "reboot_menu", "Reboot", show=False),
        Binding("u", "update_menu", "Update", show=False),
        Binding("V", "vm_menu", "VM", show=False),
        Binding("v", "validate", "Validate", show=False),
        Binding("s", "sync", "Sync", show=False),
        Binding("d", "deploy", "Deploy", show=False),
        Binding("exclamation_mark", "run_cmd_modal", "Run", show=False),
        Binding("a", "auth", "Auth", show=False),
        Binding("question_mark", "show_help", "Help", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._host_nodes: dict[str, dict[str, Any]] = {}
        self._containers_by_host: dict[str, list[dict[str, Any]]] = {}
        self._stacks: list[dict[str, Any]] = []
        self._patroni: dict[str, dict[str, Any]] = {}
        self._swarm: dict[str, dict[str, Any]] = {}
        self._komodo: dict[str, Any] = {}
        self._repos: dict[str, Any] = {}
        self._vm_state = "?"
        self._auth_unlocked = False

        self._row_meta: dict[str, dict[str, Any]] = {}
        self._last_table_sig: tuple[Any, ...] = ()
        self._last_overview_sig: str = ""
        self._expanded: set[str] = set()
        self._host_filter = "all"
        self._search = ""
        self._search_timer: Any = None
        self._pane_mode = "overview"

        self._refreshing = False
        self._active_mutating = False
        self._active_label = ""
        self._active_procs: list[subprocess.Popen[str]] = []
        self._proc_lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._fast_poll_until = 0.0
        self._last_refresh_ts = 0.0

    def compose(self) -> ComposeResult:
        yield Static("DLCO FLEET  loading...", id="topbar")
        with Horizontal(id="nodes-row"):
            yield NodeCard("dlco-1", 1)
            yield NodeCard("dlco-2", 2)
            yield NodeCard("dlco-3", 3)
        with Horizontal(id="workspace"):
            with Vertical(id="left-pane") as left:
                left.border_title = "Stacks"
                yield Input(placeholder="filter stacks/containers (Esc to clear)...", id="search-input")
                yield DataTable(id="stacks-table", cursor_type="row", zebra_stripes=False)
            with Vertical(id="right-pane") as right:
                right.border_title = "Fleet Overview"
                yield RichLog(
                    id="output-log",
                    wrap=True,
                    highlight=False,
                    markup=False,
                    max_lines=3000,
                    auto_scroll=True,
                )
        yield Static(self._build_keybar(), id="keybar")

    def _build_keybar(self) -> Text:
        t = Text()
        items = [
            ("0-3", "host"),
            ("/", "find"),
            ("l/f", "logs/follow"),
            ("i", "inspect"),
            ("R/S", "restart/stop"),
            ("b", "reboot"),
            ("u", "update"),
            ("V", "vm"),
            ("d", "deploy"),
            ("F", "failed"),
            ("o", "overview"),
            ("a", "auth"),
            ("?", "help"),
            ("q", "quit"),
        ]
        for idx, (key, label) in enumerate(items):
            if idx:
                t.append("  ", style="#3b4261")
            t.append(key, style="bold #7aa2f7")
            t.append(f" {label}", style="#9aa5ce")
        return t

    def on_mount(self) -> None:
        table = self.query_one("#stacks-table", DataTable)
        table.add_columns("Host", "Stack / Container", "State")
        table.focus()
        self.query_one("#output-log", RichLog).write(Text("Probing DLCO-1 / DLCO-2 / DLCO-3...", style="#565f89"))
        self.refresh_all()
        self.set_interval(5, self._poll_tick)

    def _poll_tick(self) -> None:
        now = time.monotonic()
        interval = 5.0 if (self._active_mutating or now < self._fast_poll_until) else 15.0
        if not self._refreshing and (now - self._last_refresh_ts) >= interval:
            self.refresh_all()

    def _search_focused(self) -> bool:
        return self.query_one("#search-input", Input).has_focus

    def _output_focused(self) -> bool:
        return self.query_one("#output-log", RichLog).has_focus

    def _kill_active_procs(self) -> None:
        self._cancel_event.set()
        with self._proc_lock:
            procs = list(self._active_procs)
            self._active_procs.clear()
        for proc in procs:
            if proc.poll() is not None:
                continue
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                try:
                    proc.terminate()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    try:
                        proc.kill()
                    except OSError:
                        pass

    def _has_active_procs(self) -> bool:
        with self._proc_lock:
            return any(p.poll() is None for p in self._active_procs)

    def action_quit_app(self) -> None:
        if self._search_focused():
            return
        self._kill_active_procs()
        self.exit()

    def on_unmount(self) -> None:
        self._kill_active_procs()

    @work(thread=True, exclusive=True, group="refresh")
    def refresh_all(self) -> None:
        self._refreshing = True
        self._last_refresh_ts = time.monotonic()
        self.call_from_thread(self._render_topbar)

        tasks: dict[Any, str] = {}
        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                for h in NODES:
                    tasks[pool.submit(_probe_host, h)] = f"host:{h}"
                tasks[pool.submit(_probe_patroni_all)] = "patroni"
                tasks[pool.submit(_probe_swarm)] = "swarm"
                tasks[pool.submit(_probe_komodo)] = "komodo"
                tasks[pool.submit(_probe_repos)] = "repos"
                tasks[pool.submit(_probe_auth_unlocked)] = "auth"

                for fut in as_completed(tasks):
                    kind = tasks[fut]
                    try:
                        res = fut.result()
                    except Exception:
                        continue
                    self.call_from_thread(self._apply_partial, kind, res)
        finally:
            self._refreshing = False
            self._last_refresh_ts = time.monotonic()
            self.call_from_thread(self._finish_refresh)

    def _apply_partial(self, kind: str, data: Any) -> None:
        if kind.startswith("host:"):
            host = kind.split(":", 1)[1]
            node, containers, vm_state = data
            self._host_nodes[host] = node
            if node.get("reachable"):
                self._containers_by_host[host] = containers
            elif host not in self._containers_by_host:
                self._containers_by_host[host] = []
            if host == "dlco-2" and vm_state is not None:
                self._vm_state = vm_state
            self._stacks = _build_stacks(self._containers_by_host)
            self._render_node_card(host)
            self._render_stacks()
        elif kind == "patroni":
            self._patroni = data
            for h in NODES:
                self._render_node_card(h)
        elif kind == "swarm":
            self._swarm = data
            for h in NODES:
                self._render_node_card(h)
        elif kind == "komodo":
            self._komodo = data
            self._render_topbar()
        elif kind == "repos":
            self._repos = data
            self._render_topbar()
        elif kind == "auth":
            self._auth_unlocked = bool(data)
            self._render_topbar()

        if self._pane_mode == "overview":
            self._render_overview()

    def _finish_refresh(self) -> None:
        self._render_topbar()
        if self._pane_mode == "overview":
            self._render_overview()

    def _render_topbar(self) -> None:
        bar = Text()
        bar.append(" DLCO FLEET ", style="bold #1a1b26 on #7aa2f7")

        komodo = self._komodo
        if komodo:
            if komodo.get("available"):
                s_run = komodo.get("stacks_running", 0)
                s_tot = komodo.get("stacks_total", 0)
                alerts = len(komodo.get("open_alerts") or [])
                bar.append("  Komodo ", style="#565f89")
                bar.append(f"{s_run}/{s_tot}", style="#9ece6a" if s_run == s_tot else "bold #e0af68")
                if alerts:
                    bar.append(f" {alerts}!", style="bold #f7768e")
            else:
                bar.append("  Komodo offline", style="bold #f7768e")

        infra = self._repos.get("dlco_infra", {})
        if infra.get("present"):
            ahead = infra.get("ahead_of_prod") or 0
            bar.append("  ·  infra ", style="#565f89")
            bar.append(f"{infra.get('branch', '?')}@{infra.get('sha', '?')}", style="#c0caf5")
            if ahead:
                bar.append(f" (+{ahead})", style="bold #e0af68")
            if infra.get("dirty"):
                bar.append(" dirty", style="bold #f7768e")

        reboots = [h for h in NODES if (self._host_nodes.get(h) or {}).get("reboot_needed")]
        if reboots:
            bar.append("  ·  ", style="#565f89")
            bar.append(f"↻ {len(reboots)} reboot", style="bold #e0af68")

        bar.append("  ·  sudo ", style="#565f89")
        if self._auth_unlocked:
            bar.append("unlocked", style="#9ece6a")
        else:
            bar.append("locked", style="#565f89")

        if self._refreshing:
            bar.append("  ·  syncing…", style="italic #7dcfff")
        else:
            bar.append(f"  ·  {datetime.now().strftime('%H:%M:%S')}", style="#565f89")

        self.query_one("#topbar", Static).update(bar)

    def _render_node_card(self, host: str) -> None:
        card = self.query_one(f"#card-{host}", NodeCard)
        node = self._host_nodes.get(host)
        card.set_class(self._host_filter == host, "active-filter")

        if node is None:
            card.set_class(False, "down")
            card.set_class(False, "reboot-needed")
            card.border_title = f"[{card.index}] {host.upper()} …"
            card.update(Text("probing…", style="#565f89"))
            return

        reachable = bool(node.get("reachable"))
        reboot_needed = bool(node.get("reboot_needed"))
        card.set_class(not reachable, "down")
        card.set_class(reachable and reboot_needed, "reboot-needed")

        dot = "●" if reachable else "○"
        card.border_title = f"[{card.index}] {host.upper()} {dot}"

        t = Text()
        if not reachable:
            t.append("UNREACHABLE\n", style="bold #f7768e")
            t.append(node.get("error") or node.get("ip", ""), style="#565f89")
            card.update(t)
            return

        up = _fmt_uptime(node.get("uptime_seconds"))
        load = node.get("load_avg")
        load_s = f"{load[0]:.1f}" if load else "-"
        mem = node.get("mem_pct")
        mem_s = f"{mem:.0f}%" if mem is not None else "-"
        mem_style = "bold #f7768e" if (mem or 0) >= 90 else ("#e0af68" if (mem or 0) >= 80 else "#c0caf5")
        disk = node.get("root_disk_pct")
        disk_s = f"{disk:.0f}%" if disk is not None else "-"
        disk_style = "bold #f7768e" if (disk or 0) >= 85 else ("#e0af68" if (disk or 0) >= 75 else "#c0caf5")

        t.append(f"up {up}", style="#9aa5ce")
        t.append(" · ", style="#3b4261")
        t.append(f"ld {load_s}", style="#c0caf5")
        t.append(" · ", style="#3b4261")
        t.append(f"mem {mem_s}", style=mem_style)
        t.append(" · ", style="#3b4261")
        t.append(f"dsk {disk_s}", style=disk_style)

        failed = len(node.get("failed_system_units") or []) + len(node.get("failed_user_units") or [])
        if failed:
            t.append(" · ", style="#3b4261")
            t.append(f"{failed} fail", style="bold #e0af68")
        t.append("\n")

        pt = self._patroni.get(host)
        if pt is None:
            t.append("pg:…", style="#565f89")
        elif pt.get("reachable"):
            role = "sync" if pt.get("sync_standby") else pt.get("role", "?")
            t.append(f"pg:{role}", style="bold #7dcfff" if role in ("primary", "leader") else "#9ece6a")
        else:
            t.append("pg:down", style="bold #f7768e")

        sw = self._swarm.get(host)
        if sw:
            sw_tag = "leader" if sw.get("manager_status") == "Leader" else "swarm"
            t.append(" · ", style="#3b4261")
            t.append(sw_tag, style="#bb9af7" if sw_tag == "leader" else "#9aa5ce")

        if host == "dlco-2":
            t.append(" · ", style="#3b4261")
            t.append(f"vspc:{self._vm_state}", style="#9ece6a" if self._vm_state == "running" else "#e0af68")
        elif host == "dlco-1" and node.get("zfs"):
            zfs_ok = not node["zfs"].get("has_data_errors", False)
            t.append(" · ", style="#3b4261")
            t.append("zfs:ok" if zfs_ok else "zfs:err", style="#9ece6a" if zfs_ok else "bold #f7768e")

        if reboot_needed:
            t.append(" · ", style="#3b4261")
            t.append("↻reboot", style="bold #e0af68")

        card.update(t)

    def _stack_badge(self, s: dict[str, Any]) -> Text:
        state = s["stack_state"]
        running = s["running"]
        issues = s["issues"]
        exited_ok = s["exited_ok"]
        stopped = s["stopped"]
        t = Text()
        if state == "issue":
            t.append("✗ ", style="bold #f7768e")
            if running:
                t.append(f"{running} up · ", style="#9aa5ce")
            t.append(f"{issues} err", style="bold #f7768e")
        elif state == "running":
            t.append("● ", style="#9ece6a")
            t.append(f"{running} up", style="#9ece6a")
            if exited_ok:
                t.append(f" · {exited_ok} done", style="#565f89")
            if stopped:
                t.append(f" · {stopped} off", style="#565f89")
        else:
            total = exited_ok + stopped
            t.append("○ ", style="#565f89")
            t.append(f"stopped ({total})", style="#565f89")
        return t

    def _container_badge(self, c: dict[str, Any], stack_running: int) -> Text:
        kind = c["kind"]
        t = Text()
        if kind == "running":
            t.append("● ", style="#9ece6a")
            t.append(_short_status(c["status"]), style="#9aa5ce")
        elif kind == "issue":
            t.append("✗ ", style="bold #f7768e")
            if c["exit_code"] is not None:
                t.append(f"exit {c['exit_code']}", style="bold #f7768e")
            else:
                t.append(_short_status(c["status"]), style="bold #f7768e")
        elif kind == "exited_ok":
            if stack_running > 0:
                t.append("✓ ", style="#565f89")
                t.append("done", style="#565f89")
            else:
                t.append("○ ", style="#565f89")
                t.append("stopped", style="#565f89")
        elif kind == "paused":
            t.append("⏸ ", style="#565f89")
            t.append("paused", style="#565f89")
        else:
            t.append("○ ", style="#565f89")
            t.append("stopped", style="#565f89")
        return t

    def _current_row_key(self) -> str | None:
        table = self.query_one("#stacks-table", DataTable)
        if table.row_count == 0 or table.cursor_row is None:
            return None
        try:
            key = table.coordinate_to_cell_key((table.cursor_row, 0)).row_key.value
            return str(key) if key is not None else None
        except Exception:
            return None

    def _render_stacks(self, focus_key: str | None = None, *, force: bool = False) -> None:
        needle = self._search.lower().strip()
        rows_spec: list[tuple[str, Text, Text, Text, dict[str, Any], tuple[Any, ...]]] = []
        shown_stacks = 0
        running_stacks = 0
        issue_stacks = 0

        for s in self._stacks:
            if self._host_filter != "all" and s["host"] != self._host_filter:
                continue

            matching_ctrs = s["containers"]
            if needle:
                stack_hit = needle in s["stack"].lower() or needle in s["host"].lower()
                if not stack_hit:
                    matching_ctrs = [
                        c for c in s["containers"]
                        if needle in c["name"].lower() or needle in c["image"].lower()
                    ]
                    if not matching_ctrs:
                        continue

            shown_stacks += 1
            if s["stack_state"] == "running":
                running_stacks += 1
            elif s["stack_state"] == "issue":
                issue_stacks += 1

            stack_key = f"stack:{s['id']}"
            is_expanded = bool(needle) or (s["id"] in self._expanded)
            arrow = "▾ " if is_expanded else "▸ "
            host_tag = s["host"].replace("dlco-", "d")

            host_cell = Text(host_tag, style="#7aa2f7" if s["stack_state"] != "stopped" else "#565f89")
            name_cell = Text(arrow, style="#565f89")
            name_style = (
                "bold #c0caf5"
                if s["stack_state"] == "running"
                else ("bold #f7768e" if s["stack_state"] == "issue" else "#565f89")
            )
            name_cell.append(s["stack"], style=name_style)
            if s["is_swarm"]:
                name_cell.append(" swarm", style="#bb9af7")
            badge = self._stack_badge(s)
            sig = (stack_key, is_expanded, s["stack_state"], s["running"], s["issues"], s["exited_ok"], s["stopped"])
            rows_spec.append((stack_key, host_cell, name_cell, badge, {"type": "stack", "stack": s}, sig))

            if is_expanded:
                for c in matching_ctrs:
                    ctr_key = f"ctr:{s['id']}:{c['name']}"
                    short = _short_container_name(c["name"], s["stack"], s["is_swarm"])
                    c_name_cell = Text("   └ ", style="#3b4261")
                    c_style = (
                        "#c0caf5"
                        if c["kind"] == "running"
                        else ("bold #f7768e" if c["kind"] == "issue" else "#565f89")
                    )
                    c_name_cell.append(short, style=c_style)
                    c_badge = self._container_badge(c, s["running"])
                    c_sig = (ctr_key, c["kind"], c["status"], c["exit_code"])
                    rows_spec.append((
                        ctr_key,
                        Text("", style="#3b4261"),
                        c_name_cell,
                        c_badge,
                        {"type": "container", "stack": s, "container": c},
                        c_sig,
                    ))

        left = self.query_one("#left-pane")
        scope = self._host_filter if self._host_filter != "all" else "all"
        q_part = f'  "/{self._search}"' if self._search else ""
        err_part = f" · {issue_stacks} err" if issue_stacks else ""
        left.border_title = f"Stacks ({scope} · {running_stacks}/{shown_stacks} up{err_part}){q_part}"

        for h in NODES:
            self.query_one(f"#card-{h}", NodeCard).set_class(self._host_filter == h, "active-filter")

        new_sig = tuple(r[5] for r in rows_spec)
        if not force and focus_key is None and new_sig == self._last_table_sig:
            # Refresh metadata pointers even when table structure/badges did not change.
            self._row_meta = {r[0]: r[4] for r in rows_spec}
            return

        table = self.query_one("#stacks-table", DataTable)
        prev_key = focus_key or self._current_row_key()
        prev_scroll_y = table.scroll_y

        self._last_table_sig = new_sig
        self._row_meta = {}
        restore_idx: int | None = None

        with self.batch_update():
            table.clear()
            for idx, (row_key, c0, c1, c2, meta, _) in enumerate(rows_spec):
                if row_key == prev_key:
                    restore_idx = idx
                self._row_meta[row_key] = meta
                table.add_row(c0, c1, c2, key=row_key)
            if restore_idx is not None and rows_spec:
                table.move_cursor(row=restore_idx, animate=False)
                table.scroll_y = min(prev_scroll_y, max(0.0, table.max_scroll_y))

    def _selected_meta(self) -> dict[str, Any] | None:
        key = self._current_row_key()
        return self._row_meta.get(key) if key else None

    def _build_overview_lines(self) -> list[Text]:
        lines: list[Text] = []
        attention: list[tuple[str, str]] = []

        reboots = [h for h in NODES if (self._host_nodes.get(h) or {}).get("reboot_needed")]
        if reboots:
            attention.append((f"Kernel reboot needed: {', '.join(reboots)}  (press b)", "bold #e0af68"))

        for h in NODES:
            n = self._host_nodes.get(h)
            if n and not n.get("reachable"):
                attention.append((f"{h} UNREACHABLE: {n.get('error', '')}", "bold #f7768e"))
                continue
            if n:
                fsys = n.get("failed_system_units") or []
                fusr = [f"user:{u}" for u in (n.get("failed_user_units") or [])]
                if fsys or fusr:
                    attention.append((
                        f"{h} failed units: {', '.join(fsys + fusr)}  (press F)",
                        "bold #e0af68",
                    ))
                zfs = n.get("zfs")
                if zfs and zfs.get("has_data_errors"):
                    attention.append((f"{h} ZFS DATA ERRORS!", "bold #f7768e"))

        if self._patroni:
            q_ok, _, q_sum = _patroni_quorum_summary(self._patroni)
            if not q_ok:
                attention.append((f"Patroni quorum degraded: {q_sum}", "bold #f7768e"))

        if self._komodo.get("available"):
            for st in self._komodo.get("unhealthy_stacks") or []:
                attention.append((
                    f"Komodo stack {st['name']} ({st['target']}): {st['state']} {st['status']}",
                    "#e0af68",
                ))
            for al in self._komodo.get("open_alerts") or []:
                attention.append((
                    f"Komodo alert [{al['level']}]: {al['type']} {al['resource']}",
                    "bold #f7768e",
                ))
        elif self._komodo:
            attention.append((f"Komodo offline: {self._komodo.get('note', '')}", "bold #f7768e"))

        infra = self._repos.get("dlco_infra", {})
        if infra.get("ahead_of_prod"):
            attention.append((
                f"dlco-infra: {infra['ahead_of_prod']} commit(s) ahead of prod  (press d)",
                "#7dcfff",
            ))

        if attention:
            lines.append(Text("Needs Attention", style="bold #e0af68"))
            for msg, style in attention:
                t = Text("  • ", style=style)
                t.append(msg, style=style)
                lines.append(t)
            lines.append(Text(""))
        elif self._host_nodes:
            lines.append(Text("✓ Fleet healthy — no open issues", style="bold #9ece6a"))
            lines.append(Text(""))

        lines.append(Text("Nodes", style="bold #7aa2f7"))
        lines.append(Text(f"  {'HOST':<7} {'UPTIME':<8} {'LOAD':<6} {'MEM':<13} {'DISK':<13} {'KERNEL'}", style="#565f89"))
        for h in NODES:
            n = self._host_nodes.get(h)
            t = Text(f"  {h:<7} ", style="bold #c0caf5")
            if not n:
                t.append("probing…", style="#565f89")
                lines.append(t)
                continue
            if not n.get("reachable"):
                t.append(f"DOWN ({n.get('error', '')})", style="bold #f7768e")
                lines.append(t)
                continue
            up = _fmt_uptime(n.get("uptime_seconds"))
            ld = f"{n['load_avg'][0]:.2f}" if n.get("load_avg") else "-"
            if n.get("mem_used_gb") is not None and n.get("mem_total_gb") is not None:
                mem_s = f"{n['mem_used_gb']:.0f}/{n['mem_total_gb']:.0f}G({n['mem_pct']:.0f}%)"
            else:
                mem_s = "-"
            dsk_s = f"{n.get('root_disk_used_gb', 0):.0f}/{n.get('root_disk_total_gb', 0):.0f}G({n.get('root_disk_pct', 0):.0f}%)"
            rk = n.get("kernel_running", "?")
            t.append(f"{up:<8} {ld:<6} {mem_s:<13} {dsk_s:<13} ", style="#c0caf5")
            if n.get("reboot_needed"):
                ik = (n.get("kernel_installed") or [rk])[-1]
                t.append(f"{rk} → {ik}", style="bold #e0af68")
            else:
                t.append(rk, style="#9ece6a")
            lines.append(t)

            if n.get("zfs") and n["zfs"].get("pools"):
                zt = Text("          zfs: ", style="#565f89")
                for idx, p in enumerate(n["zfs"]["pools"]):
                    if idx:
                        zt.append("  ", style="#565f89")
                    zt.append(f"{p['name']}=", style="#9aa5ce")
                    zt.append(p["health"], style="#9ece6a" if p["health"] == "ONLINE" else "bold #f7768e")
                    zt.append(f"({p['cap']})", style="#565f89")
                lines.append(zt)

        lines.append(Text(""))
        lines.append(Text("Patroni HA & Swarm", style="bold #7aa2f7"))
        for h in NODES:
            pt = self._patroni.get(h)
            sw = self._swarm.get(h)
            t = Text(f"  {h:<7} ", style="bold #c0caf5")
            if pt and pt.get("reachable"):
                role = "sync-replica" if pt.get("sync_standby") else pt.get("role", "?")
                r_style = "bold #7dcfff" if role in ("primary", "leader") else "#9ece6a"
                t.append(f"pg:{role:<12} ", style=r_style)
                t.append(f"{pt.get('state', '?'):<10} tl={pt.get('timeline', '?')}   ", style="#9aa5ce")
            elif pt:
                t.append(f"pg:UNREACHABLE ({pt.get('error', '')[:24]})   ", style="bold #f7768e")
            else:
                t.append("pg:probing…   ", style="#565f89")
            if sw:
                sw_ok = sw.get("status") == "Ready"
                t.append(
                    f"swarm:{sw.get('manager_status', '?')} ({sw.get('status', '?')})",
                    style="#bb9af7" if sw.get("manager_status") == "Leader" else ("#9aa5ce" if sw_ok else "bold #f7768e"),
                )
            lines.append(t)

        lines.append(Text(""))
        lines.append(Text("Komodo & Repos", style="bold #7aa2f7"))
        if self._komodo.get("available"):
            kt = Text("  Komodo  ", style="#565f89")
            sr, stot = self._komodo.get("stacks_running", 0), self._komodo.get("stacks_total", 0)
            kt.append(f"{sr}/{stot} stacks running", style="#9ece6a" if sr == stot else "bold #e0af68")
            kt.append(f" · {len(self._komodo.get('open_alerts') or [])} alerts", style="#9aa5ce")
            lines.append(kt)
        if infra.get("present"):
            it = Text("  infra   ", style="#565f89")
            it.append(f"{infra.get('branch')}@{infra.get('sha')}", style="#c0caf5")
            it.append(
                f" · {infra.get('ahead_of_prod', 0)} ahead of prod" + (" · dirty" if infra.get("dirty") else " · clean"),
                style="#e0af68" if infra.get("ahead_of_prod") or infra.get("dirty") else "#9ece6a",
            )
            lines.append(it)
        cz = self._repos.get("chezmoi", {})
        if cz:
            ct = Text("  chezmoi ", style="#565f89")
            ct.append(f"@{cz.get('sha', '?')}", style="#c0caf5")
            dirty_n = cz.get("source_dirty_count", 0)
            ct.append(
                f" · {dirty_n} dirty" if dirty_n else " · clean",
                style="#e0af68" if dirty_n else "#9ece6a",
            )
            lines.append(ct)

        lines.append(Text(""))
        lines.append(
            Text("Tip: Enter/l logs · f follow · i inspect · b reboot · u update · V vm · ? help", style="#565f89")
        )
        return lines

    def _render_overview(self, *, force: bool = False) -> None:
        lines = self._build_overview_lines()
        sig = "\n".join(ln.plain for ln in lines)
        if not force and sig == self._last_overview_sig:
            return
        self._last_overview_sig = sig
        right = self.query_one("#right-pane")
        right.border_title = "Fleet Overview (live)"
        log_w = self.query_one("#output-log", RichLog)
        prev_y = log_w.scroll_y
        with self.batch_update():
            log_w.clear()
            for ln in lines:
                log_w.write(ln, scroll_end=False)
            log_w.scroll_y = min(prev_y, max(0.0, log_w.max_scroll_y))

    def action_refresh(self) -> None:
        if self._search_focused():
            return
        self.refresh_all()

    def action_show_overview(self) -> None:
        if self._search_focused():
            return
        if self._has_active_procs() and not self._active_mutating:
            self._kill_active_procs()
        self._pane_mode = "overview"
        self._render_overview(force=True)

    def action_show_help(self) -> None:
        if self._search_focused():
            return
        self.push_screen(HelpModal())

    def action_toggle_pane_focus(self) -> None:
        if self._search_focused():
            self.query_one("#stacks-table", DataTable).focus()
            return
        if self._output_focused():
            self.query_one("#stacks-table", DataTable).focus()
        else:
            self.query_one("#output-log", RichLog).focus()

    def action_filter_host(self, host: str) -> None:
        if self._search_focused():
            return
        self._host_filter = "all" if (host != "all" and self._host_filter == host) else host
        self._render_stacks(force=True)

    def action_focus_search(self) -> None:
        inp = self.query_one("#search-input", Input)
        inp.add_class("visible")
        inp.focus()

    def action_escape_action(self) -> None:
        inp = self.query_one("#search-input", Input)
        if inp.has_focus or self._search:
            self._search = ""
            inp.value = ""
            inp.remove_class("visible")
            self._render_stacks(force=True)
            self.query_one("#stacks-table", DataTable).focus()
            return
        if self._has_active_procs() and not self._active_mutating:
            self._kill_active_procs()
            self.notify("Stopped stream.")
            return
        if self._output_focused():
            self.query_one("#stacks-table", DataTable).focus()

    @on(Input.Changed, "#search-input")
    def _on_search_changed(self, event: Input.Changed) -> None:
        self._search = event.value
        if self._search_timer is not None:
            self._search_timer.stop()
        self._search_timer = self.set_timer(0.04, lambda: self._render_stacks(force=True))

    @on(Input.Submitted, "#search-input")
    def _on_search_submitted(self) -> None:
        inp = self.query_one("#search-input", Input)
        if not self._search:
            inp.remove_class("visible")
        self.query_one("#stacks-table", DataTable).focus()

    def action_nav_down(self) -> None:
        if self._search_focused():
            return
        if self._output_focused():
            self.query_one("#output-log", RichLog).scroll_down(animate=False)
        else:
            self.query_one("#stacks-table", DataTable).action_cursor_down()

    def action_nav_up(self) -> None:
        if self._search_focused():
            return
        if self._output_focused():
            self.query_one("#output-log", RichLog).scroll_up(animate=False)
        else:
            self.query_one("#stacks-table", DataTable).action_cursor_up()

    def action_nav_top(self) -> None:
        if self._search_focused():
            return
        if self._output_focused():
            self.query_one("#output-log", RichLog).scroll_home(animate=False)
        else:
            self.query_one("#stacks-table", DataTable).move_cursor(row=0, animate=False)

    def action_nav_bottom(self) -> None:
        if self._search_focused():
            return
        if self._output_focused():
            self.query_one("#output-log", RichLog).scroll_end(animate=False)
        else:
            table = self.query_one("#stacks-table", DataTable)
            if table.row_count:
                table.move_cursor(row=table.row_count - 1, animate=False)

    def action_nav_half_down(self) -> None:
        if self._search_focused():
            return
        if self._output_focused():
            log_w = self.query_one("#output-log", RichLog)
            log_w.scroll_relative(y=max(5, log_w.size.height // 2), animate=False)
        else:
            table = self.query_one("#stacks-table", DataTable)
            if table.row_count:
                step = max(5, table.size.height // 2)
                table.move_cursor(row=min(table.row_count - 1, (table.cursor_row or 0) + step), animate=False)

    def action_nav_half_up(self) -> None:
        if self._search_focused():
            return
        if self._output_focused():
            log_w = self.query_one("#output-log", RichLog)
            log_w.scroll_relative(y=-max(5, log_w.size.height // 2), animate=False)
        else:
            table = self.query_one("#stacks-table", DataTable)
            if table.row_count:
                step = max(5, table.size.height // 2)
                table.move_cursor(row=max(0, (table.cursor_row or 0) - step), animate=False)

    def action_toggle_selected(self) -> None:
        if self._search_focused():
            return
        meta = self._selected_meta()
        if not meta:
            return
        sid = meta["stack"]["id"]
        if sid in self._expanded:
            self._expanded.discard(sid)
        else:
            self._expanded.add(sid)
        self._render_stacks(focus_key=f"stack:{sid}", force=True)

    def action_expand_selected(self) -> None:
        if self._search_focused():
            return
        meta = self._selected_meta()
        if not meta:
            return
        if meta["type"] == "stack":
            sid = meta["stack"]["id"]
            if sid not in self._expanded:
                self._expanded.add(sid)
                self._render_stacks(focus_key=f"stack:{sid}", force=True)
        else:
            self.action_logs()

    def action_collapse_or_parent(self) -> None:
        if self._search_focused():
            return
        meta = self._selected_meta()
        if not meta:
            return
        sid = meta["stack"]["id"]
        if sid in self._expanded:
            self._expanded.discard(sid)
            self._render_stacks(focus_key=f"stack:{sid}", force=True)

    def action_toggle_expand_all(self) -> None:
        if self._search_focused():
            return
        visible_ids = {
            s["id"] for s in self._stacks
            if self._host_filter == "all" or s["host"] == self._host_filter
        }
        if visible_ids and visible_ids.issubset(self._expanded):
            self._expanded.difference_update(visible_ids)
        else:
            self._expanded.update(visible_ids)
        self._render_stacks(force=True)

    @on(DataTable.RowSelected, "#stacks-table")
    def _on_row_selected(self) -> None:
        meta = self._selected_meta()
        if not meta:
            return
        if meta["type"] == "stack":
            self.action_toggle_selected()
        else:
            self.action_logs()

    def _guard_busy_mutating(self) -> bool:
        if self._active_mutating and self._has_active_procs():
            self.notify(
                f"Operation in progress ({self._active_label}). Press x to abort.",
                severity="warning",
            )
            return True
        return False

    def action_stop_active(self) -> None:
        if self._search_focused():
            return
        if not self._has_active_procs():
            self.notify("No active stream or command.")
            return
        if self._active_mutating:
            self.push_screen(
                ConfirmModal(
                    "Abort Running Operation",
                    f"Terminate `{self._active_label}`?\nAborting a deploy, update, or reboot mid-flight can leave partial state.",
                    "Abort [y]",
                    danger=True,
                ),
                lambda ok: self._do_abort() if ok else None,
            )
        else:
            self._kill_active_procs()
            self.notify("Stopped stream.")

    def _do_abort(self) -> None:
        self._kill_active_procs()
        self.notify("Operation aborted.", severity="warning")

    def action_logs(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        meta = self._selected_meta()
        if not meta:
            return
        if meta["type"] == "container":
            c = meta["container"]
            if c["name"].startswith("<"):
                return
            self._run_streamed(
                f"logs {c['name']} ({c['host']})",
                [*_docker_cmd(c["host"]), "logs", "--tail", "150", c["name"]],
                mode="logs",
            )
            return

        s = meta["stack"]
        targets = [c for c in s["containers"] if c["kind"] in ("issue", "running") and not c["name"].startswith("<")]
        if not targets:
            targets = [c for c in s["containers"] if not c["name"].startswith("<")]
        if not targets:
            return
        if len(targets) == 1:
            c = targets[0]
            self._run_streamed(
                f"logs {c['name']} ({c['host']})",
                [*_docker_cmd(c["host"]), "logs", "--tail", "150", c["name"]],
                mode="logs",
            )
            return
        self._run_stack_logs(s, targets)

    def action_follow_logs(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        meta = self._selected_meta()
        if not meta:
            return
        if meta["type"] == "container":
            c = meta["container"]
            if c["name"].startswith("<"):
                return
            self._run_streamed(
                f"follow {c['name']} ({c['host']}) [x to stop]",
                [*_docker_cmd(c["host"]), "logs", "--tail", "100", "-f", c["name"]],
                mode="logs",
            )
            return

        s = meta["stack"]
        targets = [c for c in s["containers"] if c["kind"] in ("issue", "running") and not c["name"].startswith("<")]
        if not targets:
            self.notify(f"Stack {s['stack']} has no running containers to follow.", severity="warning")
            return
        if len(targets) == 1:
            c = targets[0]
            self._run_streamed(
                f"follow {c['name']} ({c['host']}) [x to stop]",
                [*_docker_cmd(c["host"]), "logs", "--tail", "100", "-f", c["name"]],
                mode="logs",
            )
            return
        self._run_stack_follow(s, targets[:8])

    @work(thread=True, exclusive=True, group="action")
    def _run_stack_logs(self, stack: dict[str, Any], targets: list[dict[str, Any]]) -> None:
        self._kill_active_procs()
        self._cancel_event.clear()
        self._active_mutating = False
        host = stack["host"]
        label = f"logs {stack['stack']} ({host})"
        self._active_label = label
        self.call_from_thread(self._begin_output, label, [f"docker logs (parallel, {len(targets)} containers)"], "logs")

        base = _docker_cmd(host)
        per_ctr = max(30, 180 // max(1, len(targets)))

        def _fetch_one(c: dict[str, Any]) -> tuple[str, list[str]]:
            short = _short_container_name(c["name"], stack["stack"], stack["is_swarm"])
            r = subprocess.run(
                [*base, "logs", "--tail", str(per_ctr), c["name"]],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=12,
                check=False,
            )
            return short, r.stdout.splitlines()

        try:
            with ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
                futs = [pool.submit(_fetch_one, c) for c in targets]
                chunks: list[Text | str] = []
                for f in futs:
                    short, lines = f.result()
                    chunks.append(Text(f"\n── {short} ──", style="bold #7aa2f7"))
                    chunks.extend(lines or ["(no output)"])
            self.call_from_thread(self._append_batch, chunks)
            self.call_from_thread(self._finish_output, f"{label} (ok)", True)
        except Exception as exc:
            self.call_from_thread(self._append_batch, [f"ERROR: {exc}"])
            self.call_from_thread(self._finish_output, f"{label} (error)", False)

    @work(thread=True, exclusive=True, group="action")
    def _run_stack_follow(self, stack: dict[str, Any], targets: list[dict[str, Any]]) -> None:
        self._kill_active_procs()
        self._cancel_event.clear()
        self._active_mutating = False
        host = stack["host"]
        label = f"follow {stack['stack']} ({host}) [x to stop]"
        self._active_label = label
        self.call_from_thread(self._begin_output, label, [f"docker logs -f ({len(targets)} containers)"], "logs")

        base = _docker_cmd(host)
        q: queue.Queue[Text | str] = queue.Queue()
        palette = ("#7aa2f7", "#9ece6a", "#bb9af7", "#7dcfff", "#e0af68", "#f7768e")

        def _reader(c: dict[str, Any], color: str) -> None:
            short = _short_container_name(c["name"], stack["stack"], stack["is_swarm"])
            try:
                proc = subprocess.Popen(
                    [*base, "logs", "--tail", "30", "-f", c["name"]],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                )
            except OSError as exc:
                q.put(Text(f"[{short}] {exc}", style="bold #f7768e"))
                return
            with self._proc_lock:
                self._active_procs.append(proc)
            assert proc.stdout is not None
            for raw in proc.stdout:
                if self._cancel_event.is_set():
                    break
                line = raw.rstrip("\n")
                t = Text(f"[{short}] ", style=f"bold {color}")
                t.append_text(Text.from_ansi(line)) if "\x1b" in line else t.append(line)
                q.put(t)
            proc.wait()

        threads = []
        for idx, c in enumerate(targets):
            th = threading.Thread(target=_reader, args=(c, palette[idx % len(palette)]), daemon=True)
            th.start()
            threads.append(th)

        while not self._cancel_event.is_set() and any(th.is_alive() for th in threads):
            batch: list[Text | str] = []
            try:
                batch.append(q.get(timeout=0.06))
                while len(batch) < 64:
                    batch.append(q.get_nowait())
            except queue.Empty:
                pass
            if batch:
                self.call_from_thread(self._append_batch, batch)

        self._kill_active_procs()
        self.call_from_thread(self._finish_output, f"follow {stack['stack']} (stopped)", True)

    def action_inspect_selected(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        meta = self._selected_meta()
        if not meta:
            return
        if meta["type"] == "container":
            c = meta["container"]
            if c["name"].startswith("<"):
                return
            self._run_inspect_container(c["host"], c["name"])
            return

        s = meta["stack"]
        self._pane_mode = "inspect"
        right = self.query_one("#right-pane")
        right.border_title = f"Inspect Stack: {s['stack']} ({s['host']})"
        log_w = self.query_one("#output-log", RichLog)
        with self.batch_update():
            log_w.clear()
            hdr = Text(f"Stack: {s['stack']}  ", style="bold #7aa2f7")
            hdr.append(f"host={s['host']}  type={'swarm' if s['is_swarm'] else 'compose'}", style="#9aa5ce")
            log_w.write(hdr, scroll_end=False)
            log_w.write(Text(""), scroll_end=False)
            for c in s["containers"]:
                row = Text(f"  {c['name']}", style="bold #c0caf5" if c["kind"] == "running" else ("bold #f7768e" if c["kind"] == "issue" else "#565f89"))
                row.append("  ")
                row.append_text(self._container_badge(c, s["running"]))
                log_w.write(row, scroll_end=False)
                if c.get("image"):
                    log_w.write(Text(f"    image: {c['image']}", style="#565f89"), scroll_end=False)
            log_w.write(Text("\nExpand stack and press i on a container for full inspect + live CPU/RAM.", style="#565f89"), scroll_end=False)

    @work(thread=True, exclusive=True, group="action")
    def _run_inspect_container(self, host: str, name: str) -> None:
        self._kill_active_procs()
        self._cancel_event.clear()
        self._active_mutating = False
        label = f"Inspect {name} ({host})"
        self._active_label = label
        self.call_from_thread(self._begin_output, label, [f"docker inspect + stats {name}"], "inspect")

        base = _docker_cmd(host)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_ins = pool.submit(
                subprocess.run,
                [*base, "inspect", name],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            f_st = pool.submit(
                subprocess.run,
                [*base, "stats", "--no-stream", "--format", "{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.NetIO}}\t{{.PIDs}}", name],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            r_ins = f_ins.result()

            if r_ins.returncode != 0:
                self.call_from_thread(self._append_batch, [Text(r_ins.stderr.strip() or "inspect failed", style="bold #f7768e")])
                self.call_from_thread(self._finish_output, f"{label} (error)", False)
                return

            try:
                info = json.loads(r_ins.stdout)[0]
            except Exception as exc:
                self.call_from_thread(self._append_batch, [Text(f"parse error: {exc}", style="bold #f7768e")])
                self.call_from_thread(self._finish_output, f"{label} (error)", False)
                return

            state = info.get("State") or {}
            cfg = info.get("Config") or {}
            hcfg = info.get("HostConfig") or {}
            net = info.get("NetworkSettings") or {}

            out: list[Text | str] = []
            kv = [
                ("Container", f"{name} ({info.get('Id', '')[:12]})"),
                ("Image", cfg.get("Image", "?")),
                ("Status", f"{state.get('Status', '?')} · exit={state.get('ExitCode', '?')} · oom={state.get('OOMKilled', False)} · restarts={info.get('RestartCount', 0)}"),
                ("StartedAt", str(state.get("StartedAt", "-"))[:19].replace("T", " ")),
                ("RestartPolicy", (hcfg.get("RestartPolicy") or {}).get("Name", "-")),
            ]
            for k, v in kv:
                t = Text(f"  {k:<14} ", style="bold #7aa2f7")
                t.append(str(v), style="#c0caf5")
                out.append(t)

            health = state.get("Health")
            if health:
                out.append(Text(""))
                hst = health.get("Status", "?")
                ht = Text("Healthcheck: ", style="bold #7aa2f7")
                ht.append(f"{hst} (failing_streak={health.get('FailingStreak', 0)})", style="#9ece6a" if hst == "healthy" else "bold #f7768e")
                out.append(ht)
                for entry in (health.get("Log") or [])[-3:]:
                    rc = entry.get("ExitCode", "?")
                    msg = (entry.get("Output") or "").strip().replace("\n", " ")[:140]
                    et = Text(f"  [{rc}] ", style="#9ece6a" if rc == 0 else "bold #f7768e")
                    et.append(msg, style="#9aa5ce")
                    out.append(et)

            ports = net.get("Ports") or {}
            port_lines = []
            for cport, bindings in ports.items():
                if bindings:
                    for b in bindings:
                        port_lines.append(f"{b.get('HostIp', '')}:{b.get('HostPort', '')} → {cport}")
                else:
                    port_lines.append(f"{cport} (internal)")
            if port_lines:
                out.append(Text(""))
                out.append(Text("Ports", style="bold #7aa2f7"))
                for pl in port_lines[:15]:
                    out.append(Text(f"  {pl}", style="#c0caf5"))

            nets = list((net.get("Networks") or {}).items())
            if nets:
                out.append(Text(""))
                out.append(Text("Networks", style="bold #7aa2f7"))
                for nname, ndata in nets:
                    out.append(Text(f"  {nname:<24} {ndata.get('IPAddress', '-')}", style="#c0caf5"))

            mounts = info.get("Mounts") or []
            if mounts:
                out.append(Text(""))
                out.append(Text("Mounts", style="bold #7aa2f7"))
                for m in mounts[:15]:
                    mode = "ro" if not m.get("RW", True) else "rw"
                    src = m.get("Source") or m.get("Name") or "?"
                    out.append(Text(f"  [{m.get('Type', '?')}:{mode}] {src} → {m.get('Destination', '?')}", style="#9aa5ce"))

            self.call_from_thread(self._append_batch, out)

            r_st = f_st.result()
            if not self._cancel_event.is_set() and r_st.returncode == 0 and r_st.stdout.strip():
                sp = r_st.stdout.strip().split("\t")
                if len(sp) >= 5:
                    st_line = Text("\n  Live Stats     ", style="bold #7dcfff")
                    st_line.append(f"CPU {sp[0]} · Mem {sp[1]} ({sp[2]}) · Net {sp[3]} · PIDs {sp[4]}", style="#c0caf5")
                    self.call_from_thread(self._append_batch, [st_line])

        self.call_from_thread(self._finish_output, f"{label} (ok)", True)

    def action_failed_units(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        self._run_failed_units()

    @work(thread=True, exclusive=True, group="action")
    def _run_failed_units(self) -> None:
        self._kill_active_procs()
        self._active_mutating = False
        label = "Failed Systemd Units"
        self._active_label = label
        self.call_from_thread(self._begin_output, label, ["journalctl for failed units across DLCO-1/2/3"], "inspect")

        targets: list[tuple[str, bool, str]] = []
        for h in NODES:
            n = self._host_nodes.get(h) or {}
            for u in n.get("failed_system_units") or []:
                targets.append((h, False, u))
            for u in n.get("failed_user_units") or []:
                targets.append((h, True, u))

        if not targets:
            self.call_from_thread(self._append_batch, [Text("✓ No failed systemd units across the fleet.", style="bold #9ece6a")])
            self.call_from_thread(self._finish_output, f"{label} (0 failed)", True)
            return

        def _fetch_journal(host: str, is_user: bool, unit: str) -> tuple[str, bool, str, str]:
            jcmd = ["journalctl"] + (["--user"] if is_user else []) + ["-u", unit, "-n", "35", "--no-pager"]
            if NODE_META[host]["local"]:
                argv = jcmd
            else:
                argv = ["ssh", *SSH_FAST_OPTS, host, shlex.join(jcmd)]
            r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=10, check=False)
            return host, is_user, unit, r.stdout

        chunks: list[Text | str] = []
        with ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
            futs = [pool.submit(_fetch_journal, h, uflag, unit) for h, uflag, unit in targets]
            for f in futs:
                h, is_user, unit, out = f.result()
                scope = "user" if is_user else "system"
                chunks.append(Text(f"\n── {h} [{scope}] {unit} ──", style="bold #e0af68"))
                chunks.extend(out.splitlines() or ["(no journal entries)"])

        self.call_from_thread(self._append_batch, chunks)
        self.call_from_thread(self._finish_output, f"{label} ({len(targets)} failed)", True)

    def action_restart_selected(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        meta = self._selected_meta()
        if not meta:
            return
        if meta["type"] == "container":
            c = meta["container"]
            if c["name"].startswith("<"):
                return
            crit = _is_critical_target(meta["stack"]["stack"], [c["name"]])
            warn = "\n\n⚠ CRITICAL INFRA SERVICE — verify Patroni quorum / ingress first." if crit else ""
            self.push_screen(
                ConfirmModal("Restart Container", f"Restart {c['name']} on {c['host']}?{warn}", "Restart [y]", danger=crit),
                lambda ok: self._do_docker_action(c["host"], "restart", [c["name"]], c["name"]) if ok else None,
            )
            return

        s = meta["stack"]
        names = [c["name"] for c in s["containers"] if c["kind"] in ("running", "issue") and not c["name"].startswith("<")]
        if not names:
            self.notify(f"Stack {s['stack']} has no running containers to restart.", severity="warning")
            return
        crit = _is_critical_target(s["stack"], names)
        warn = "\n\n⚠ CRITICAL INFRA STACK — verify Patroni quorum / edge ingress first." if crit else ""
        self.push_screen(
            ConfirmModal(
                "Restart Stack",
                f"Restart {len(names)} container(s) in {s['stack']} on {s['host']}?{warn}",
                "Restart [y]",
                danger=crit,
            ),
            lambda ok: self._do_docker_action(s["host"], "restart", names, s["stack"]) if ok else None,
        )

    def action_start_stop_selected(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        meta = self._selected_meta()
        if not meta:
            return

        if meta["type"] == "container":
            c = meta["container"]
            if c["name"].startswith("<"):
                return
            is_running = c["kind"] == "running" or c["state"].lower() == "running"
            verb = "stop" if is_running else "start"
            crit = is_running and _is_critical_target(meta["stack"]["stack"], [c["name"]])
            warn = "\n\n⚠ CRITICAL INFRA SERVICE — stopping this can break control plane, DB quorum, or ingress!" if crit else ""
            self.push_screen(
                ConfirmModal(
                    f"{verb.title()} Container",
                    f"{verb.title()} {c['name']} on {c['host']}?{warn}",
                    f"{verb.title()} [y]",
                    danger=crit,
                ),
                lambda ok: self._do_docker_action(c["host"], verb, [c["name"]], c["name"]) if ok else None,
            )
            return

        s = meta["stack"]
        running_names = [c["name"] for c in s["containers"] if c["state"].lower() == "running" and not c["name"].startswith("<")]
        if running_names:
            crit = _is_critical_target(s["stack"], running_names)
            warn = "\n\n⚠ CRITICAL INFRA STACK — stopping this can break control plane, DB quorum, or ingress!" if crit else ""
            self.push_screen(
                ConfirmModal(
                    "Stop Stack Containers",
                    f"Stop {len(running_names)} running container(s) in {s['stack']} on {s['host']}?{warn}",
                    "Stop [y]",
                    danger=crit,
                ),
                lambda ok: self._do_docker_action(s["host"], "stop", running_names, s["stack"]) if ok else None,
            )
        else:
            stopped_names = [c["name"] for c in s["containers"] if not c["name"].startswith("<")]
            if not stopped_names:
                return
            self.push_screen(
                ConfirmModal(
                    "Start Stack Containers",
                    f"Start {len(stopped_names)} container(s) in {s['stack']} on {s['host']}?",
                    "Start [y]",
                ),
                lambda ok: self._do_docker_action(s["host"], "start", stopped_names, s["stack"]) if ok else None,
            )

    def _do_docker_action(self, host: str, verb: str, names: list[str], label: str) -> None:
        cmd = [*_docker_cmd(host), verb, *names]
        self._run_streamed(f"{verb.title()} {label} ({host})", cmd, refresh_after=True, mutating=True)

    def action_reboot_menu(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        self.push_screen(
            RebootModal(self._host_nodes, self._patroni, self._vm_state, self._auth_unlocked),
            self._handle_reboot_choice,
        )

    def _handle_reboot_choice(self, choice: dict[str, Any] | None) -> None:
        if not choice:
            return
        target = choice["target"]
        force = bool(choice.get("force"))

        if target == "cancel_local":
            self._run_streamed(
                "Cancel scheduled dlco-1 shutdown",
                ["bash", "-c", f"{shlex.quote(FLEET_BIN)} auth && sudo shutdown -c && echo 'Cancelled scheduled shutdown on dlco-1.'"],
                refresh_after=True,
                mutating=True,
            )
            return

        cmd = [FLEET_BIN, "reboot"]
        if target == "all":
            cmd.append("--include-local")
            desc = "Rolling reboot ALL nodes (dlco-2 → dlco-3 → dlco-1 last)"
        elif target == "remotes":
            desc = "Rolling reboot remote nodes (dlco-2 → dlco-3)"
        elif target == "dlco-1":
            cmd.extend(["--host", "dlco-1", "--include-local"])
            desc = "Schedule reboot on dlco-1 (+1 min after Patroni check)"
        else:
            cmd.extend(["--host", target])
            desc = f"Safe reboot on {target} (with Patroni quorum check)"

        if force:
            cmd.append("--force")
            desc += " [FORCE]"

        extra = ""
        if target in ("all", "remotes", "dlco-2") and self._vm_state == "running":
            extra += "\n\n⚠ vspc VM is currently running on dlco-2."
        if target in ("all", "dlco-1"):
            extra += "\n⚠ dlco-1 is your local control node — SSH/TUI will disconnect in ~1 minute after scheduling."

        self.push_screen(
            ConfirmModal("Confirm Reboot", f"{desc}\n\nCommand: {' '.join(cmd)}{extra}", "Reboot [y]", danger=True),
            lambda ok: self._launch_reboot(desc, cmd) if ok else None,
        )

    def _launch_reboot(self, label: str, cmd: list[str]) -> None:
        self._fast_poll_until = time.monotonic() + 300.0
        self._run_streamed(label, cmd, refresh_after=True, mutating=True)

    def action_update_menu(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        self.push_screen(UpdateModal(self._host_filter), self._handle_update_choice)

    def _handle_update_choice(self, choice: dict[str, Any] | None) -> None:
        if not choice:
            return
        mode = choice["mode"]
        cmd = [FLEET_BIN, "update"]
        if mode == "all":
            label = "Update packages (DLCO-1/2/3)"
        elif mode == "all_reboot":
            cmd.append("--reboot")
            label = "Update + rolling reboot remotes"
        elif mode == "all_reboot_local":
            cmd.extend(["--reboot", "--include-local"])
            label = "Update + rolling reboot ALL (dlco-1 last)"
        else:
            cmd.extend(["--host", mode])
            label = f"Update packages ({mode})"
        self._fast_poll_until = time.monotonic() + 180.0
        self._run_streamed(label, cmd, refresh_after=True, mutating=True)

    def action_vm_menu(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        self.push_screen(VmModal(self._vm_state), self._handle_vm_choice)

    def _handle_vm_choice(self, action: str | None) -> None:
        if not action:
            return
        if action == "status":
            self._run_streamed("VM status (dlco-2)", [FLEET_BIN, "vm", "status"], refresh_after=True)
            return
        self.push_screen(
            ConfirmModal(
                f"VM {action.title()}",
                f"Run `fleet vm {action} vspc` on dlco-2?",
                f"{action.title()} [y]",
                danger=(action in ("shutdown", "reboot")),
            ),
            lambda ok: self._run_streamed(
                f"VM {action} vspc (dlco-2)",
                [FLEET_BIN, "vm", action, "vspc"],
                refresh_after=True,
                mutating=True,
            )
            if ok
            else None,
        )

    def action_run_cmd_modal(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        default_target = self._host_filter if self._host_filter != "all" else "all"
        self.push_screen(RunCommandModal(default_target), self._handle_run_cmd)

    def _handle_run_cmd(self, result: tuple[str, str] | None) -> None:
        if not result:
            return
        target, raw_cmd = result
        try:
            parts = shlex.split(raw_cmd)
        except ValueError as exc:
            self.notify(f"Invalid command syntax: {exc}", severity="error")
            return
        if not parts:
            return
        self._run_streamed(f"run [{target}] {raw_cmd}", [FLEET_BIN, "run", target, "--", *parts])

    def action_validate(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        self._run_streamed("Validate (dlco-infra + chezmoi)", [FLEET_BIN, "validate"])

    def action_sync(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        self._run_streamed("Sync chezmoi (DLCO-1/2/3)", [FLEET_BIN, "sync"], refresh_after=True, mutating=True)

    def action_auth(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        if self._auth_unlocked:
            self._run_streamed("Lock fleet sudo", [FLEET_BIN, "auth", "lock"], refresh_after=True, mutating=True)
        else:
            self._run_streamed("Unlock fleet sudo (15m)", [FLEET_BIN, "auth"], refresh_after=True, mutating=True)

    def action_deploy(self) -> None:
        if self._search_focused() or self._guard_busy_mutating():
            return
        ahead = (self._repos.get("dlco_infra") or {}).get("ahead_of_prod") or 0
        self.push_screen(
            ConfirmModal(
                "Deploy dlco-infra",
                f"Validate, promote main → prod, and watch Komodo?\nCommits ahead of prod: {ahead}",
                "Deploy [y]",
            ),
            lambda ok: self._launch_deploy() if ok else None,
        )

    def _launch_deploy(self) -> None:
        self._fast_poll_until = time.monotonic() + 180.0
        self._run_streamed("Deploy (main -> prod)", [FLEET_BIN, "deploy"], refresh_after=True, mutating=True)

    @work(thread=True, exclusive=True, group="action")
    def _run_streamed(
        self,
        label: str,
        cmd: list[str],
        *,
        refresh_after: bool = False,
        mutating: bool = False,
        mode: str = "action",
    ) -> None:
        self._kill_active_procs()
        self._cancel_event.clear()
        self._active_mutating = mutating
        self._active_label = label
        self.call_from_thread(self._begin_output, label, cmd, mode)

        rc = -1
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=_agent_env(),
                start_new_session=True,
            )
            with self._proc_lock:
                self._active_procs.append(proc)

            assert proc.stdout is not None
            line_q: queue.Queue[Text | str | None] = queue.Queue()

            def _pump() -> None:
                assert proc.stdout is not None
                for raw in proc.stdout:
                    if self._cancel_event.is_set():
                        break
                    line = raw.rstrip("\n")
                    line_q.put(Text.from_ansi(line) if "\x1b" in line else line)
                line_q.put(None)

            pump_thread = threading.Thread(target=_pump, daemon=True)
            pump_thread.start()

            eof = False
            while not eof and not self._cancel_event.is_set():
                batch: list[Text | str] = []
                try:
                    item = line_q.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item is None:
                    eof = True
                else:
                    batch.append(item)
                    deadline = time.monotonic() + 0.04
                    while len(batch) < 64:
                        rem = deadline - time.monotonic()
                        if rem <= 0:
                            break
                        try:
                            nxt = line_q.get(timeout=rem)
                        except queue.Empty:
                            break
                        if nxt is None:
                            eof = True
                            break
                        batch.append(nxt)
                if batch:
                    self.call_from_thread(self._append_batch, batch)

            rc = proc.wait()
            with self._proc_lock:
                if proc in self._active_procs:
                    self._active_procs.remove(proc)

            if self._cancel_event.is_set():
                self.call_from_thread(self._finish_output, f"{label} (stopped)", True)
            else:
                tag = "ok" if rc == 0 else f"exit {rc}"
                self.call_from_thread(self._finish_output, f"{label} ({tag})", rc == 0)
        except Exception as exc:
            self.call_from_thread(self._append_batch, [Text(f"ERROR: {exc}", style="bold #f7768e")])
            self.call_from_thread(self._finish_output, f"{label} (error)", False)
        finally:
            self._active_mutating = False

        if refresh_after:
            self.refresh_all()

    def _begin_output(self, label: str, cmd: list[str], mode: str) -> None:
        self._pane_mode = mode
        right = self.query_one("#right-pane")
        right.border_title = f"{label}  running…"
        log_w = self.query_one("#output-log", RichLog)
        with self.batch_update():
            log_w.clear()
            log_w.write(Text(f"$ {' '.join(cmd)}", style="#565f89"))

    def _append_batch(self, items: list[Text | str]) -> None:
        log_w = self.query_one("#output-log", RichLog)
        with self.batch_update():
            last_idx = len(items) - 1
            for idx, item in enumerate(items):
                log_w.write(item, scroll_end=(idx == last_idx))

    def _finish_output(self, title: str, ok: bool) -> None:
        right = self.query_one("#right-pane")
        right.border_title = title
        log_w = self.query_one("#output-log", RichLog)
        log_w.write(Text(f"── {title} ──", style="#9ece6a" if ok else "bold #f7768e"))


if __name__ == "__main__":
    FleetApp().run()
