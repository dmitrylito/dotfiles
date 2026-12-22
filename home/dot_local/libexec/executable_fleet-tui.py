#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "textual>=1.0.0",
# ]
# ///
"""fleet-tui — Streamlined split-pane TUI cockpit for the DLCO fleet (DLCO-1/2/3).

Usage:
  fleet          (no arguments on an interactive TTY)
  fleet tui
  ~/.local/libexec/fleet-tui.py

Preconditions:
  - ~/.local/bin/fleet installed on DLCO-1
  - Docker contexts dlco-2 and dlco-3 configured
  - uv available in PATH
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, RichLog, Static

FLEET_BIN = shutil.which("fleet") or str(Path.home() / ".local" / "bin" / "fleet")
NODES = ("dlco-1", "dlco-2", "dlco-3")
DOCKER_CONTEXTS = {"dlco-1": None, "dlco-2": "dlco-2", "dlco-3": "dlco-3"}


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
        ("Up ", "up "),
        ("Exited ", "exit "),
    ):
        s = s.replace(old, new)
    return s


def _fetch_fleet_status() -> dict[str, Any]:
    proc = subprocess.run([FLEET_BIN, "status", "--json"], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"fleet status exited {proc.returncode}")
    return json.loads(proc.stdout)


def _fetch_vm_summary() -> str:
    try:
        proc = subprocess.run([FLEET_BIN, "vm", "status"], capture_output=True, text=True, timeout=10)
        if proc.returncode != 0:
            return "?"
        for line in proc.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[1] == "vspc":
                return " ".join(parts[2:])
        return "none"
    except Exception:
        return "?"


def _fetch_auth_unlocked() -> bool:
    sock = f"/run/user/{os.getuid()}/ssh-agent.socket"
    env = os.environ.copy()
    if Path(sock).is_socket():
        env["SSH_AUTH_SOCK"] = sock
    try:
        proc = subprocess.run(["ssh-add", "-l"], capture_output=True, text=True, env=env, timeout=3)
        return proc.returncode == 0 and "dlco-sudo" in proc.stdout
    except Exception:
        return False


def _fetch_host_containers(host: str) -> list[dict[str, str]]:
    cmd = ["docker"]
    ctx = DOCKER_CONTEXTS[host]
    if ctx:
        cmd.extend(["--context", ctx])
    cmd.extend(["ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}\t{{.Image}}"])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
        if proc.returncode != 0:
            return [{"host": host, "name": "<error>", "state": "error", "status": proc.stderr.strip()[:40], "image": ""}]
        rows = []
        for line in proc.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 4:
                rows.append({"host": host, "name": parts[0], "state": parts[1], "status": parts[2], "image": parts[3]})
        rows.sort(key=lambda r: (0 if r["state"] != "running" else 1, r["name"]))
        return rows
    except Exception as exc:
        return [{"host": host, "name": "<timeout>", "state": "error", "status": str(exc)[:40], "image": ""}]


def _fetch_all_containers() -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=len(NODES)) as pool:
        futs = {pool.submit(_fetch_host_containers, h): h for h in NODES}
        by_host = {futs[f]: f.result() for f in futs}
    for h in NODES:
        results.extend(by_host[h])
    return results


class ConfirmModal(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.55);
    }
    #confirm-box {
        width: 54;
        height: auto;
        border: round #e0af68;
        background: #1a1b26;
        padding: 1 2;
    }
    #confirm-title {
        text-style: bold;
        color: #e0af68;
        margin-bottom: 1;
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

    def __init__(self, title: str, body: str, confirm_label: str = "Confirm [y]") -> None:
        super().__init__()
        self._title = title
        self._body = body
        self._confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-box"):
            yield Static(self._title, id="confirm-title")
            yield Static(self._body, id="confirm-body")
            with Horizontal(id="confirm-buttons"):
                yield Button("Cancel [n]", id="cancel")
                yield Button(self._confirm_label, variant="warning", id="confirm")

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
    #workspace {
        height: 1fr;
        margin: 0 1;
    }
    #left-pane {
        width: 44%;
        min-width: 38;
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
    #containers-table {
        height: 1fr;
        background: transparent;
        scrollbar-size: 1 1;
    }
    #containers-table > .datatable--header {
        background: transparent;
        color: #565f89;
        text-style: bold;
    }
    #containers-table > .datatable--cursor {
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
        Binding("q", "quit", "Quit", show=False),
        Binding("r", "refresh", "Refresh", show=False),
        Binding("/", "focus_search", "Search", show=False),
        Binding("escape", "clear_search", "Clear", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("g", "cursor_top", "Top", show=False),
        Binding("G", "cursor_bottom", "Bottom", show=False),
        Binding("0", "filter_host('all')", "All", show=False),
        Binding("1", "filter_host('dlco-1')", "DLCO-1", show=False),
        Binding("2", "filter_host('dlco-2')", "DLCO-2", show=False),
        Binding("3", "filter_host('dlco-3')", "DLCO-3", show=False),
        Binding("l", "logs", "Logs", show=False),
        Binding("R", "restart_container", "Restart", show=False),
        Binding("v", "validate", "Validate", show=False),
        Binding("s", "sync", "Sync", show=False),
        Binding("d", "deploy", "Deploy", show=False),
        Binding("a", "auth", "Auth", show=False),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._containers: list[dict[str, str]] = []
        self._host_filter = "all"
        self._search = ""
        self._busy = False
        self._last_status: dict[str, Any] | None = None
        self._vm_state = "?"
        self._auth_unlocked = False

    def compose(self) -> ComposeResult:
        yield Static("DLCO FLEET  loading...", id="topbar")
        with Horizontal(id="nodes-row"):
            yield NodeCard("dlco-1", 1)
            yield NodeCard("dlco-2", 2)
            yield NodeCard("dlco-3", 3)
        with Horizontal(id="workspace"):
            with Vertical(id="left-pane") as left:
                left.border_title = "Containers"
                yield Input(placeholder="filter containers (Esc to clear)...", id="search-input")
                yield DataTable(id="containers-table", cursor_type="row", zebra_stripes=False)
            with Vertical(id="right-pane") as right:
                right.border_title = "Logs & Output"
                yield RichLog(id="output-log", wrap=True, highlight=True, markup=False)
        yield Static(self._build_keybar(), id="keybar")

    def _build_keybar(self) -> Text:
        t = Text()
        items = [
            ("0-3", "host"),
            ("/", "search"),
            ("j/k", "move"),
            ("⏎", "logs"),
            ("R", "restart"),
            ("v", "validate"),
            ("s", "sync"),
            ("d", "deploy"),
            ("a", "auth"),
            ("r", "refresh"),
            ("q", "quit"),
        ]
        for idx, (key, label) in enumerate(items):
            if idx:
                t.append("  ", style="#3b4261")
            t.append(key, style="bold #7aa2f7")
            t.append(f" {label}", style="#9aa5ce")
        return t

    def on_mount(self) -> None:
        table = self.query_one("#containers-table", DataTable)
        table.add_columns("Host", "Container", "Status")
        table.focus()
        log_w = self.query_one("#output-log", RichLog)
        log_w.write("Select a container and press Enter for logs, or press v / s / d for fleet actions.")
        self.refresh_all()
        self.set_interval(30, self._auto_refresh)

    def _auto_refresh(self) -> None:
        if not self._busy:
            self.refresh_all()

    @work(thread=True, exclusive=True, group="refresh")
    def refresh_all(self) -> None:
        self.call_from_thread(self._render_topbar, refreshing=True)
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                f_status = pool.submit(_fetch_fleet_status)
                f_vm = pool.submit(_fetch_vm_summary)
                f_ctrs = pool.submit(_fetch_all_containers)
                f_auth = pool.submit(_fetch_auth_unlocked)
                status = f_status.result()
                vm_state = f_vm.result()
                containers = f_ctrs.result()
                auth_ok = f_auth.result()
            self.call_from_thread(self._apply_snapshot, status, vm_state, containers, auth_ok)
        except Exception as exc:
            self.call_from_thread(self._show_error, f"Refresh failed: {exc}")

    def _show_error(self, msg: str) -> None:
        bar = Text()
        bar.append(" DLCO FLEET ", style="bold #1a1b26 on #f7768e")
        bar.append(f"  {msg}", style="bold #f7768e")
        self.query_one("#topbar", Static).update(bar)

    def _render_topbar(self, refreshing: bool = False) -> None:
        bar = Text()
        bar.append(" DLCO FLEET ", style="bold #1a1b26 on #7aa2f7")

        if self._last_status:
            komodo = self._last_status.get("komodo", {})
            if komodo.get("available"):
                s_run = komodo.get("stacks_running", 0)
                s_tot = komodo.get("stacks_total", 0)
                alerts = len(komodo.get("open_alerts") or [])
                bar.append("  Komodo ", style="#565f89")
                bar.append(f"{s_run}/{s_tot}", style="#9ece6a" if s_run == s_tot else "bold #e0af68")
                if alerts:
                    bar.append(f"  {alerts} alerts", style="bold #f7768e")
            else:
                bar.append("  Komodo offline", style="bold #f7768e")

            infra = self._last_status.get("repos", {}).get("dlco_infra", {})
            ahead = infra.get("ahead_of_prod") or 0
            bar.append("  ·  infra ", style="#565f89")
            bar.append(f"{infra.get('branch', '?')}@{infra.get('sha', '?')}", style="#c0caf5")
            if ahead:
                bar.append(f" (+{ahead})", style="#e0af68")
            if infra.get("dirty"):
                bar.append(" dirty", style="bold #f7768e")

            bar.append("  ·  sudo ", style="#565f89")
            if self._auth_unlocked:
                bar.append("unlocked", style="#9ece6a")
            else:
                bar.append("locked", style="#565f89")

        if refreshing:
            bar.append("  ·  syncing…", style="italic #7dcfff")
        else:
            bar.append(f"  ·  {datetime.now().strftime('%H:%M:%S')}", style="#565f89")

        self.query_one("#topbar", Static).update(bar)

    def _apply_snapshot(
        self,
        status: dict[str, Any],
        vm_state: str,
        containers: list[dict[str, str]],
        auth_ok: bool,
    ) -> None:
        self._last_status = status
        self._vm_state = vm_state
        self._containers = containers
        self._auth_unlocked = auth_ok

        swarm_by_host = {n["hostname"].lower(): n for n in status.get("swarm", {}).get("nodes", [])}
        patroni_by_host = {p["node"].lower(): p for p in status.get("patroni", [])}

        for node in status.get("nodes", []):
            name = node["name"]
            card = self.query_one(f"#card-{name}", NodeCard)
            reachable = node.get("reachable", False)
            card.set_class(not reachable, "down")
            card.set_class(self._host_filter == name, "active-filter")

            dot = "●" if reachable else "○"
            card.border_title = f"[{card.index}] {name.upper()} {dot}"

            t = Text()
            if not reachable:
                t.append("UNREACHABLE\n", style="bold #f7768e")
                t.append(node.get("ip", ""), style="#565f89")
                card.update(t)
                continue

            up = _fmt_uptime(node.get("uptime_seconds"))
            load = node.get("load_avg")
            load_s = f"{load[0]:.1f}" if load else "-"
            disk = node.get("root_disk_pct")
            disk_s = f"{disk:.0f}%" if disk is not None else "-"
            disk_style = "bold #f7768e" if (disk or 0) >= 85 else ("#e0af68" if (disk or 0) >= 75 else "#c0caf5")

            t.append(f"up {up}", style="#9aa5ce")
            t.append(" · ", style="#3b4261")
            t.append(f"load {load_s}", style="#c0caf5")
            t.append(" · ", style="#3b4261")
            t.append(f"disk {disk_s}", style=disk_style)

            failed = len(node.get("failed_system_units") or []) + len(node.get("failed_user_units") or [])
            if failed:
                t.append(" · ", style="#3b4261")
                t.append(f"{failed} failed", style="#e0af68")
            t.append("\n")

            pt = patroni_by_host.get(name)
            if pt and pt.get("reachable"):
                role = "sync" if pt.get("sync_standby") else pt.get("role", "?")
                t.append(f"pg:{role}", style="bold #7dcfff" if role == "primary" else "#9ece6a")
            else:
                t.append("pg:down", style="bold #f7768e")

            sw = swarm_by_host.get(name)
            if sw:
                sw_tag = "leader" if sw.get("manager_status") == "Leader" else "swarm"
                t.append(" · ", style="#3b4261")
                t.append(sw_tag, style="#bb9af7" if sw_tag == "leader" else "#9aa5ce")

            if name == "dlco-2":
                t.append(" · ", style="#3b4261")
                t.append(f"vspc:{vm_state}", style="#9ece6a" if vm_state == "running" else "#e0af68")
            elif name == "dlco-1" and node.get("zfs"):
                zfs_ok = not node["zfs"].get("has_data_errors", False)
                t.append(" · ", style="#3b4261")
                t.append("zfs:ok" if zfs_ok else "zfs:err", style="#9ece6a" if zfs_ok else "bold #f7768e")

            if node.get("reboot_needed"):
                t.append(" · ", style="#3b4261")
                t.append("reboot", style="bold #e0af68")

            card.update(t)

        self._render_topbar(refreshing=False)
        self._render_containers()

    def _render_containers(self) -> None:
        table = self.query_one("#containers-table", DataTable)
        prev_key = None
        if table.row_count > 0 and table.cursor_row is not None:
            try:
                prev_row = table.get_row_at(table.cursor_row)
                prev_key = f"{prev_row[0]}:{prev_row[1]}"
            except Exception:
                prev_key = None

        table.clear()
        needle = self._search.lower().strip()
        shown = 0
        restore_idx = None
        for c in self._containers:
            if self._host_filter != "all" and c["host"] != self._host_filter:
                continue
            if needle and needle not in c["name"].lower() and needle not in c["host"].lower() and needle not in c["image"].lower():
                continue
            key = f"{c['host']}:{c['name']}"
            if key == prev_key:
                restore_idx = shown
            shown += 1

            state = c["state"]
            dot = Text("● ", style="#9ece6a" if state == "running" else ("bold #f7768e" if state == "error" else "#e0af68"))
            status_cell = dot + Text(_short_status(c["status"]), style="#9aa5ce" if state == "running" else "#e0af68")
            host_cell = Text(c["host"].replace("dlco-", "d"), style="#7aa2f7")
            table.add_row(host_cell, c["name"], status_cell, key=key)

        if restore_idx is not None:
            table.move_cursor(row=restore_idx)

        left = self.query_one("#left-pane")
        scope = self._host_filter if self._host_filter != "all" else "all"
        q_part = f'  "/{self._search}"' if self._search else ""
        left.border_title = f"Containers ({scope} · {shown}){q_part}"

        for h in NODES:
            self.query_one(f"#card-{h}", NodeCard).set_class(self._host_filter == h, "active-filter")

    def _selected_container(self) -> tuple[str, str] | None:
        table = self.query_one("#containers-table", DataTable)
        if table.row_count == 0 or table.cursor_row is None:
            return None
        row_key = table.coordinate_to_cell_key((table.cursor_row, 0)).row_key.value
        if not row_key or ":" not in str(row_key):
            return None
        host, name = str(row_key).split(":", 1)
        if name.startswith("<"):
            return None
        return host, name

    def action_refresh(self) -> None:
        self.refresh_all()

    def action_filter_host(self, host: str) -> None:
        self._host_filter = "all" if (host != "all" and self._host_filter == host) else host
        self._render_containers()

    def action_focus_search(self) -> None:
        inp = self.query_one("#search-input", Input)
        inp.add_class("visible")
        inp.focus()

    def action_clear_search(self) -> None:
        inp = self.query_one("#search-input", Input)
        if inp.has_focus or self._search:
            self._search = ""
            inp.value = ""
            inp.remove_class("visible")
            self._render_containers()
            self.query_one("#containers-table", DataTable).focus()

    @on(Input.Changed, "#search-input")
    def _on_search_changed(self, event: Input.Changed) -> None:
        self._search = event.value
        self._render_containers()

    @on(Input.Submitted, "#search-input")
    def _on_search_submitted(self) -> None:
        inp = self.query_one("#search-input", Input)
        if not self._search:
            inp.remove_class("visible")
        self.query_one("#containers-table", DataTable).focus()

    def action_cursor_down(self) -> None:
        if not self.query_one("#search-input", Input).has_focus:
            self.query_one("#containers-table", DataTable).action_cursor_down()

    def action_cursor_up(self) -> None:
        if not self.query_one("#search-input", Input).has_focus:
            self.query_one("#containers-table", DataTable).action_cursor_up()

    def action_cursor_top(self) -> None:
        if not self.query_one("#search-input", Input).has_focus:
            self.query_one("#containers-table", DataTable).move_cursor(row=0)

    def action_cursor_bottom(self) -> None:
        if not self.query_one("#search-input", Input).has_focus:
            table = self.query_one("#containers-table", DataTable)
            if table.row_count:
                table.move_cursor(row=table.row_count - 1)

    @on(DataTable.RowSelected, "#containers-table")
    def _on_container_selected(self) -> None:
        self.action_logs()

    def action_logs(self) -> None:
        sel = self._selected_container()
        if not sel:
            return
        host, name = sel
        self._run_streamed(f"{name} ({host})", [FLEET_BIN, "logs", name, "--host", host, "--tail", "150"])

    def action_restart_container(self) -> None:
        sel = self._selected_container()
        if not sel:
            return
        host, name = sel
        self.push_screen(
            ConfirmModal("Restart Container", f"Restart {name} on {host}?", "Restart [y]"),
            lambda ok: self._do_restart(host, name) if ok else None,
        )

    def _do_restart(self, host: str, name: str) -> None:
        cmd = ["docker"]
        ctx = DOCKER_CONTEXTS[host]
        if ctx:
            cmd.extend(["--context", ctx])
        cmd.extend(["restart", name])
        self._run_streamed(f"Restart {name} ({host})", cmd, refresh_after=True)

    def action_validate(self) -> None:
        self._run_streamed("Validate (dlco-infra + chezmoi)", [FLEET_BIN, "validate"])

    def action_sync(self) -> None:
        self._run_streamed("Sync chezmoi (DLCO-1/2/3)", [FLEET_BIN, "sync"], refresh_after=True)

    def action_auth(self) -> None:
        if self._auth_unlocked:
            self._run_streamed("Lock fleet sudo", [FLEET_BIN, "auth", "lock"], refresh_after=True)
        else:
            self._run_streamed("Unlock fleet sudo (15m)", [FLEET_BIN, "auth"], refresh_after=True)

    def action_deploy(self) -> None:
        ahead = ((self._last_status or {}).get("repos", {}).get("dlco_infra", {}).get("ahead_of_prod")) or 0
        self.push_screen(
            ConfirmModal(
                "Deploy dlco-infra",
                f"Validate, promote main -> prod, and watch Komodo?\nCommits ahead of prod: {ahead}",
                "Deploy [y]",
            ),
            lambda ok: self._run_streamed("Deploy (main -> prod)", [FLEET_BIN, "deploy"], refresh_after=True) if ok else None,
        )

    @work(thread=True, exclusive=True, group="action")
    def _run_streamed(self, label: str, cmd: list[str], refresh_after: bool = False) -> None:
        self._busy = True
        self.call_from_thread(self._begin_output, label, cmd)
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            assert proc.stdout is not None
            for line in proc.stdout:
                self.call_from_thread(self._append_output, line.rstrip("\n"))
            rc = proc.wait()
            tag = "ok" if rc == 0 else f"exit {rc}"
            self.call_from_thread(self._finish_output, f"{label} ({tag})", rc == 0)
        except Exception as exc:
            self.call_from_thread(self._append_output, f"ERROR: {exc}")
            self.call_from_thread(self._finish_output, f"{label} (error)", False)
        finally:
            self._busy = False
        if refresh_after:
            self.refresh_all()

    def _begin_output(self, label: str, cmd: list[str]) -> None:
        right = self.query_one("#right-pane")
        right.border_title = f"{label}  running…"
        log_w = self.query_one("#output-log", RichLog)
        log_w.clear()
        log_w.write(Text(f"$ {' '.join(cmd)}", style="#565f89"))

    def _append_output(self, line: str) -> None:
        self.query_one("#output-log", RichLog).write(line)

    def _finish_output(self, title: str, ok: bool) -> None:
        right = self.query_one("#right-pane")
        right.border_title = title
        log_w = self.query_one("#output-log", RichLog)
        log_w.write(Text(f"── {title} ──", style="#9ece6a" if ok else "bold #f7768e"))


if __name__ == "__main__":
    FleetApp().run()
