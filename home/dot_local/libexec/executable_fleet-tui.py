#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "textual>=1.0.0",
# ]
# ///
"""fleet-tui — Simple interactive TUI for the DLCO 3-node homelab portal (DLCO-1/2/3).

Usage:
  fleet          (no arguments on an interactive TTY)
  fleet tui
  ~/.local/libexec/fleet-tui.py

Preconditions:
  - ~/.local/bin/fleet installed and working on DLCO-1
  - Docker contexts dlco-2 and dlco-3 configured
  - uv available in PATH
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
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
from textual.widgets import Button, DataTable, Footer, Header, RichLog, Static, TabbedContent, TabPane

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
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def _fetch_fleet_status() -> dict[str, Any]:
    proc = subprocess.run(
        [FLEET_BIN, "status", "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"fleet status exited {proc.returncode}")
    return json.loads(proc.stdout)


def _fetch_vm_summary() -> str:
    try:
        proc = subprocess.run(
            [FLEET_BIN, "vm", "status"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return "unknown"
        for line in proc.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[1] == "vspc":
                return " ".join(parts[2:])
        return "not found"
    except Exception:
        return "unreachable"


def _fetch_host_containers(host: str) -> list[dict[str, str]]:
    cmd = ["docker"]
    ctx = DOCKER_CONTEXTS[host]
    if ctx:
        cmd.extend(["--context", ctx])
    cmd.extend(["ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}\t{{.Image}}"])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
        if proc.returncode != 0:
            return [{"host": host, "name": "<error>", "state": "error", "status": proc.stderr.strip()[:60], "image": ""}]
        rows = []
        for line in proc.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 4:
                rows.append({"host": host, "name": parts[0], "state": parts[1], "status": parts[2], "image": parts[3]})
        rows.sort(key=lambda r: (0 if r["state"] != "running" else 1, r["name"]))
        return rows
    except Exception as exc:
        return [{"host": host, "name": "<timeout>", "state": "error", "status": str(exc)[:60], "image": ""}]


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
    }
    #confirm-box {
        width: 56;
        height: auto;
        border: heavy $warning;
        background: $surface;
        padding: 1 2;
    }
    #confirm-title {
        text-style: bold;
        margin-bottom: 1;
    }
    #confirm-buttons {
        margin-top: 1;
        height: auto;
        align-horizontal: right;
    }
    #confirm-buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS = [
        Binding("y", "confirm", "Yes", show=False),
        Binding("n", "cancel", "No", show=False),
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(self, title: str, body: str) -> None:
        super().__init__()
        self._title = title
        self._body = body

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-box"):
            yield Static(self._title, id="confirm-title")
            yield Static(self._body)
            with Horizontal(id="confirm-buttons"):
                yield Button("Cancel [n]", id="cancel")
                yield Button("Deploy [y]", variant="warning", id="confirm")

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


class FleetApp(App[None]):
    TITLE = "DLCO Fleet Portal"
    SUB_TITLE = "DLCO-1 / DLCO-2 / DLCO-3"

    CSS = """
    #nodes-table {
        height: 6;
        border: round $primary;
    }
    #summary-bar {
        height: auto;
        padding: 0 1;
        background: $panel;
        border: round $secondary;
    }
    #main-tabs {
        height: 1fr;
    }
    #filter-bar {
        height: 1;
        padding: 0 1;
        color: $text-muted;
    }
    #containers-table {
        height: 1fr;
    }
    #output-log {
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
        Binding("l", "logs", "Logs"),
        Binding("v", "validate", "Validate"),
        Binding("s", "sync", "Sync"),
        Binding("d", "deploy", "Deploy"),
        Binding("0", "filter_host('all')", "All", show=False),
        Binding("1", "filter_host('dlco-1')", "DLCO-1", show=False),
        Binding("2", "filter_host('dlco-2')", "DLCO-2", show=False),
        Binding("3", "filter_host('dlco-3')", "DLCO-3", show=False),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._containers: list[dict[str, str]] = []
        self._host_filter = "all"
        self._busy = False
        self._last_status: dict[str, Any] | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield DataTable(id="nodes-table", cursor_type="row")
        yield Static("Loading fleet status...", id="summary-bar")
        with TabbedContent(id="main-tabs"):
            with TabPane("Containers", id="tab-containers"):
                yield Static("Filter: [0] all  [1] dlco-1  [2] dlco-2  [3] dlco-3  |  [Enter/l] view logs", id="filter-bar")
                yield DataTable(id="containers-table", cursor_type="row")
            with TabPane("Output / Logs", id="tab-output"):
                yield RichLog(id="output-log", wrap=True, highlight=True, markup=False)
        yield Footer()

    def on_mount(self) -> None:
        nodes = self.query_one("#nodes-table", DataTable)
        nodes.add_columns("Host", "State", "Uptime", "Load", "Disk", "Kernel", "Failed", "Swarm", "Patroni", "Chezmoi")
        containers = self.query_one("#containers-table", DataTable)
        containers.add_columns("Host", "Container", "State", "Status", "Image")
        self.refresh_all()
        self.set_interval(30, self._auto_refresh)

    def _auto_refresh(self) -> None:
        if not self._busy:
            self.refresh_all()

    @work(thread=True, exclusive=True, group="refresh")
    def refresh_all(self) -> None:
        self.call_from_thread(self._set_subtitle, "Refreshing...")
        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                f_status = pool.submit(_fetch_fleet_status)
                f_vm = pool.submit(_fetch_vm_summary)
                f_ctrs = pool.submit(_fetch_all_containers)
                status = f_status.result()
                vm_state = f_vm.result()
                containers = f_ctrs.result()
            self.call_from_thread(self._apply_snapshot, status, vm_state, containers)
        except Exception as exc:
            self.call_from_thread(self._show_error, f"Refresh failed: {exc}")

    def _set_subtitle(self, text: str) -> None:
        self.sub_title = text

    def _show_error(self, msg: str) -> None:
        self.sub_title = "Error"
        self.query_one("#summary-bar", Static).update(Text(msg, style="bold red"))

    def _apply_snapshot(self, status: dict[str, Any], vm_state: str, containers: list[dict[str, str]]) -> None:
        self._last_status = status
        self._containers = containers

        swarm_by_host = {
            n["hostname"].lower(): n
            for n in status.get("swarm", {}).get("nodes", [])
        }
        patroni_by_host = {
            p["node"].lower(): p
            for p in status.get("patroni", [])
        }

        table = self.query_one("#nodes-table", DataTable)
        table.clear()
        for node in status.get("nodes", []):
            name = node["name"]
            reachable = node.get("reachable", False)
            state_txt = Text("UP", style="bold green") if reachable else Text("DOWN", style="bold red")
            load = node.get("load_avg")
            load_str = f"{load[0]:.2f}" if load else "-"
            disk_pct = node.get("root_disk_pct")
            disk_str = f"{disk_pct:.0f}%" if disk_pct is not None else "-"
            if disk_pct is not None and disk_pct >= 85:
                disk_cell: Any = Text(disk_str, style="bold red")
            elif disk_pct is not None and disk_pct >= 75:
                disk_cell = Text(disk_str, style="yellow")
            else:
                disk_cell = disk_str

            kernel = node.get("kernel_running") or "-"
            kernel_cell: Any = Text(f"{kernel} [reboot]", style="yellow") if node.get("reboot_needed") else kernel

            failed = len(node.get("failed_system_units") or []) + len(node.get("failed_user_units") or [])
            failed_cell: Any = Text(str(failed), style="yellow") if failed else Text("0", style="green")

            sw = swarm_by_host.get(name)
            sw_str = f"{sw['status']}/{sw['manager_status']}" if sw else "-"

            pt = patroni_by_host.get(name)
            if pt and pt.get("reachable"):
                role = "sync-replica" if pt.get("sync_standby") else pt.get("role", "?")
                pt_cell: Any = Text(role, style="bold cyan" if role == "primary" else "green")
            else:
                pt_cell = Text("down", style="red")

            table.add_row(
                name.upper(),
                state_txt,
                _fmt_uptime(node.get("uptime_seconds")),
                load_str,
                disk_cell,
                kernel_cell,
                failed_cell,
                sw_str,
                pt_cell,
                node.get("chezmoi_sha") or "-",
            )

        komodo = status.get("komodo", {})
        if komodo.get("available"):
            s_run = komodo.get("stacks_running", 0)
            s_tot = komodo.get("stacks_total", 0)
            alerts = len(komodo.get("open_alerts") or [])
            komodo_part = f"Komodo: {s_run}/{s_tot} stacks, {alerts} alerts"
        else:
            komodo_part = "Komodo: unavailable"

        repos = status.get("repos", {})
        cz = repos.get("chezmoi", {})
        infra = repos.get("dlco_infra", {})
        ahead = infra.get("ahead_of_prod") or 0
        infra_part = f"dlco-infra: {infra.get('branch', '?')}@{infra.get('sha', '?')}"
        if ahead:
            infra_part += f" (+{ahead} ahead of prod)"
        if infra.get("dirty"):
            infra_part += " [dirty]"
        cz_part = f"chezmoi: {cz.get('branch', '?')}@{cz.get('sha', '?')}"

        summary = f"{komodo_part}  |  {infra_part}  |  {cz_part}  |  vspc: {vm_state}"
        self.query_one("#summary-bar", Static).update(summary)
        self._render_containers()
        self.sub_title = f"Updated {datetime.now().strftime('%H:%M:%S')}"

    def _render_containers(self) -> None:
        table = self.query_one("#containers-table", DataTable)
        table.clear()
        shown = 0
        for c in self._containers:
            if self._host_filter != "all" and c["host"] != self._host_filter:
                continue
            shown += 1
            state = c["state"]
            if state == "running":
                state_cell = Text(state, style="green")
            elif state == "error":
                state_cell = Text(state, style="bold red")
            else:
                state_cell = Text(state, style="yellow")
            table.add_row(c["host"], c["name"], state_cell, c["status"], c["image"], key=f"{c['host']}:{c['name']}")

        filter_label = f"Filter: {self._host_filter} ({shown} containers)  |  [0] all  [1] dlco-1  [2] dlco-2  [3] dlco-3  |  [Enter/l] logs"
        self.query_one("#filter-bar", Static).update(filter_label)

    def action_refresh(self) -> None:
        self.refresh_all()

    def action_filter_host(self, host: str) -> None:
        self._host_filter = host
        self._render_containers()

    @on(DataTable.RowSelected, "#containers-table")
    def _on_container_selected(self) -> None:
        self.action_logs()

    def action_logs(self) -> None:
        table = self.query_one("#containers-table", DataTable)
        if table.row_count == 0 or table.cursor_row is None:
            self.notify("Select a container first.", severity="warning")
            return
        row = table.get_row_at(table.cursor_row)
        host, name = str(row[0]), str(row[1])
        if name.startswith("<"):
            return
        self._run_streamed(f"Logs: {host}/{name}", [FLEET_BIN, "logs", name, "--host", host, "--tail", "150"])

    def action_validate(self) -> None:
        self._run_streamed("Validate (dlco-infra + chezmoi)", [FLEET_BIN, "validate"])

    def action_sync(self) -> None:
        self._run_streamed("Sync chezmoi across DLCO-1/2/3", [FLEET_BIN, "sync"])

    def action_deploy(self) -> None:
        ahead = ((self._last_status or {}).get("repos", {}).get("dlco_infra", {}).get("ahead_of_prod")) or 0
        body = (
            f"Run `fleet deploy` (validate, promote main -> prod, wait for Komodo)?\n"
            f"Commits currently ahead of prod: {ahead}"
        )
        self.push_screen(ConfirmModal("Confirm Fleet Deploy", body), self._handle_deploy_confirm)

    def _handle_deploy_confirm(self, confirmed: bool | None) -> None:
        if confirmed:
            self._run_streamed("Deploy dlco-infra (main -> prod)", [FLEET_BIN, "deploy"], refresh_after=True)

    @work(thread=True, exclusive=True, group="action")
    def _run_streamed(self, label: str, cmd: list[str], refresh_after: bool = False) -> None:
        self._busy = True
        self.call_from_thread(self._begin_output, label, cmd)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                self.call_from_thread(self._append_output, line.rstrip("\n"))
            rc = proc.wait()
            status = f"Done (exit {rc})"
            self.call_from_thread(self._append_output, f"\n--- {status} ---")
            self.call_from_thread(self._set_subtitle, f"{label}: {status}")
        except Exception as exc:
            self.call_from_thread(self._append_output, f"ERROR: {exc}")
            self.call_from_thread(self._set_subtitle, f"{label}: failed")
        finally:
            self._busy = False
        if refresh_after:
            self.refresh_all()

    def _begin_output(self, label: str, cmd: list[str]) -> None:
        self.query_one("#main-tabs", TabbedContent).active = "tab-output"
        log_widget = self.query_one("#output-log", RichLog)
        log_widget.clear()
        log_widget.write(f"=== {label} ===")
        log_widget.write(f"$ {' '.join(cmd)}\n")
        self.sub_title = f"Running: {label}..."

    def _append_output(self, line: str) -> None:
        self.query_one("#output-log", RichLog).write(line)


if __name__ == "__main__":
    FleetApp().run()
