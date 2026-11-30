#!/usr/bin/env python3
"""Service-visit billing driver for the bill-service-visits skill (ops-center billing app).

Runs from any cwd; stdlib only. Each step writes to an artifact dir
(~/.local/state/service-visit-billing/<date>/, chmod 700) and later steps read it.

  svb.py discover                      live Installs/Bill tasks from the ops-center mirror -> tasks.json
  svb.py evidence                      customer (task company -> FC customer mirror), ops drafts,
                                       platform-copy hardware evidence, per-vehicle verdicts and
                                       quantity                                 -> manifest.json
  svb.py preview  [--keys k,k]         manage.py service_visit_lines (dry run)  -> preview-*.json
  svb.py apply    --keys k,k           make manage ... service_visit_lines --apply (DB snapshot
                                       first), then readback of the lines        -> apply-*.json
  svb.py move-tasks --keys k,k         Bill -> Completed (status 4) via ops-backend
                                       workboard.move_task (validated, before/after kept)
  svb.py preflight [--invoices k,k]    read-only ChargeOver prod checks on exportable drafts
  svb.py export (--invoices k,k | --all-drafts) --yes
                                       queue billing.tasks.export_invoices_to_chargeover (prod),
                                       the admin action's task; wait; read back invoices + schedules

State files in ~/.local/state/service-visit-billing/: exemptions.json (customer name or uuid
-> reason; quantity forced to 0).

Preconditions
  - docker container ops-backend (ops-center prod) running master with the billing app;
    `make -C ~/Projects/ops-center manage` works from this user (apply uses it).
  - hardware evidence comes from the nightly platform DB copy, so work finished today has no
    install records yet; install status comes from the backend billable-items API and is
    skipped with a note while that endpoint is unavailable.
Keys are source task keys, e.g. fc-task:4037. Nothing is written until `apply`; nothing
reaches ChargeOver until `export --yes`.
"""

import argparse
import getpass
import json
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = Path.home() / ".local/state/service-visit-billing"
OPS_CENTER = Path.home() / "Projects/ops-center"
OPS_CONTAINER = "ops-backend"
ADMIN_INVOICES_URL = "https://ops.dlco.us/admin/billing/invoice/"
DEFAULT_PRICE = "75.00"
COMPLETED_STATUS_ID = 4
EXPORT_TIMEOUT_SECONDS = 900
EXPORT_POLL_SECONDS = 10

OPS_DUMP = r"""
import json
from crm.models import FCTask
rows = []
for t in FCTask.objects.filter(workflow_name=%(workflow)r, status_name=%(status)r, archived=False).select_related('company').order_by('fc_task_id'):
    rows.append({
        'task_id': int(t.fc_task_id), 'number': t.display_number, 'name': t.name,
        'company_id': t.company_id, 'company_name': t.company.name if t.company_id else None,
        'fc_company_id': t.fc_company_id, 'completed_at': t.completed_at.isoformat() if t.completed_at else None,
        'description': t.description or '',
    })
print('@@JSON@@' + json.dumps(rows))
"""

OPS_MOVE = r"""
import json
from crm.models import FCTask
from crm.services.fc_tasks import move_task
out = []
for tid in %(ids)r:
    try:
        r = move_task(tid, status_id=%(status_id)r)
    except Exception as exc:
        out.append({'task_id': tid, 'error': f'{type(exc).__name__}: {exc}'})
        continue
    t = FCTask.objects.filter(fc_task_id=tid).first()
    out.append({
        'task_id': tid,
        'status_name': t.status_name if t else None,
        'workflow_id': (r['change'].get('after') or {}).get('workflow'),
        'change': r['change'],
        'warnings': r.get('warnings', []),
        'follow_up_errors': r.get('follow_up_errors', []),
    })
print('@@JSON@@' + json.dumps(out, default=str))
"""


def art_dir(args) -> Path:
    d = STATE / args.date
    STATE.mkdir(parents=True, exist_ok=True)
    d.mkdir(exist_ok=True)
    os.chmod(STATE, 0o700)
    os.chmod(d, 0o700)
    return d


def load(path: Path):
    return json.loads(path.read_text())


def save(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, default=str))


def extract_json(stdout: str):
    for line in stdout.splitlines():
        if line.startswith("@@JSON@@"):
            return json.loads(line[len("@@JSON@@"):])
    sys.exit(f"no JSON marker in output:\n{stdout[-3000:]}")


def ops_shell(code: str):
    # The script goes on stdin and is exec'd by -c: shell's own stdin detection races.
    proc = subprocess.run(
        ["docker", "exec", "-i", OPS_CONTAINER, "python", "manage.py", "shell", "-c",
         "import sys; exec(sys.stdin.read())"],
        input=code, capture_output=True, text=True,
    )
    if proc.returncode:
        sys.exit(proc.stderr[-3000:])
    return extract_json(proc.stdout)


def helper(name: str, call: str, payload):
    return ops_shell((HERE / name).read_text() + f"\n{call}({json.dumps(payload)!r})\n")


def results_json(stdout: str) -> dict:
    start = stdout.find('{\n "results"')
    if start < 0:
        sys.exit(f"no results in output:\n{stdout[-3000:]}")
    return json.JSONDecoder().raw_decode(stdout[start:])[0]


def service_visit_lines(payload: dict, apply: bool, actor: str) -> dict:
    if apply:
        cmd = ["make", "-s", "-C", str(OPS_CENTER), "manage",
               f"ARGS=service_visit_lines --actor {actor} --apply"]
    else:
        cmd = ["docker", "exec", "-i", OPS_CONTAINER, "python", "manage.py", "service_visit_lines",
               "--actor", actor]
    proc = subprocess.run(cmd, input=json.dumps(payload), capture_output=True, text=True)
    if proc.returncode:
        sys.exit(f"service_visit_lines failed ({proc.returncode}):\n{proc.stderr[-3000:]}{proc.stdout[-2000:]}")
    return results_json(proc.stdout)


def actor() -> str:
    return f"svb:{getpass.getuser()}"


def selected(manifest, keys):
    items = [m for m in manifest["items"] if m.get("customer_id")]
    if not keys:
        items = [m for m in items if int(m.get("quantity", 0)) > 0]
    if keys:
        wanted = set(keys)
        items = [m for m in items if m["source_task_key"] in wanted]
        missing = wanted - {m["source_task_key"] for m in items}
        if missing:
            sys.exit(f"keys not in manifest or unresolved customer: {sorted(missing)}")
    return items


def as_payload_items(items):
    return [{
        "source_task_key": m["source_task_key"],
        "customer_id": m["customer_id"],
        "service_date": m["service_date"],
        "work_performed": m["work_performed"],
        "unit_price": m["unit_price"],
        "quantity": int(m.get("quantity", 1)),
    } for m in items]


def print_results(rows):
    for r in rows:
        print(f"{r.get('source_task_key'):14} {r.get('status'):15} {str(r.get('customer_name'))[:34]:34} "
              f"inv={r.get('invoice_external_key') or 'NEW'} q={r.get('quantity', 1)} "
              f"${r.get('total_price') or r.get('unit_price')} {r.get('error') or ''}")


def cmd_discover(args):
    d = art_dir(args)
    rows = ops_shell(OPS_DUMP % {"workflow": args.workflow, "status": args.status})
    save(d / "tasks.json", rows)
    for r in rows:
        print(f"{r['task_id']:5} #{r['number']} {str(r['company_name'])[:34]:34} {str(r['completed_at'])[:10]} {r['name']}")
    print(f"\n{len(rows)} tasks -> {d / 'tasks.json'}")


def cmd_evidence(args):
    d = art_dir(args)
    tasks = load(d / "tasks.json")
    exempt_path = STATE / "exemptions.json"
    if not exempt_path.exists():
        save(exempt_path, {})
    payload = {
        "tasks": tasks, "unit_price": args.unit_price, "tz": args.tz,
        "window_before": 4, "window_after": 3, "exemptions": load(exempt_path),
    }
    manifest = helper("django_evidence.py", "run", payload)
    manifest["environment"] = {"date": args.date}
    save(d / "manifest.json", manifest)
    print(f"platform copy as of {manifest.get('platform_as_of')}")
    if manifest.get("install_status_error"):
        print(f"(backend billable-items unavailable: {manifest['install_status_error']}; "
              "continuing without [app: …] install status)")
    for m in manifest["items"]:
        target = f"append {m['draft_external_key']}" if m.get("draft_external_key") else "NEW draft"
        cust = m.get("customer_name")
        if not m.get("customer_id"):
            cust = f"UNRESOLVED ({m.get('match_error')})"
            target = "?"
        print(f"\n{m['source_task_key']} #{m['number']} {m['name']}")
        print(f"   customer: {cust}   target: {target}   date: {m['service_date']}")
        for v in m.get("vehicles", []):
            mark = "✔" if v["billable"] else "✘"
            print(f"   {mark} {v['vehicle']}: {'; '.join(v['notes'])}")
        unnamed = [e["vehicle"] for e in m["evidence"] if e["kind"] == "tracker_online" and not e.get("named")]
        if unnamed:
            print(f"   (back online, not named in task, not counted: {', '.join(unnamed)})")
        for w in m["warnings"]:
            print(f"   ⚠ {w}")
        qty = int(m.get("quantity", 0))
        if qty:
            amount = qty * float(m["unit_price"])
            print(f"   => {qty} vehicle(s) x ${m['unit_price']} = ${amount:.2f}: {m['work_performed']}")
        else:
            print(f"   => no line: {m.get('skip_reason') or m.get('match_error')}")
    print(f"\n-> {d / 'manifest.json'}  (override quantity / work_performed there before preview)")


def cmd_preview(args):
    d = art_dir(args)
    items = selected(load(d / "manifest.json"), args.keys)
    if not items:
        sys.exit("nothing to preview: no item with quantity > 0")
    payload = {"apply": False, "items": as_payload_items(items)}
    save(d / "preview-payload.json", payload)
    res = service_visit_lines(payload, apply=False, actor=actor())
    save(d / "preview-response.json", res)
    print_results(res["results"])


def cmd_apply(args):
    d = art_dir(args)
    if not args.keys:
        sys.exit("--keys is required for apply")
    items = selected(load(d / "manifest.json"), args.keys)
    prev = load(d / "preview-payload.json")["items"] if (d / "preview-payload.json").exists() else []
    prev_by_key = {p["source_task_key"]: p for p in prev}
    for it in as_payload_items(items):
        if prev_by_key.get(it["source_task_key"]) != it:
            sys.exit(f"{it['source_task_key']} differs from the previewed item; rerun preview first")
    payload = {"apply": True, "items": as_payload_items(items)}
    save(d / "apply-payload.json", payload)
    res = service_visit_lines(payload, apply=True, actor=actor())
    save(d / "apply-response.json", res)
    print_results(res["results"])
    keys = [i["source_task_key"] for i in payload["items"]]
    rb = helper("django_evidence.py", "readback", keys)
    save(d / "apply-readback.json", rb)
    print("\nreadback:")
    for r in rb:
        print(f"{r['source_task_key']:14} inv={r['invoice']} {r['invoice_status']} total={r['invoice_total']} "
              f"{r['product']} q={r['quantity']} ${r['unit_price']} actor={r['actor']}")
    missing = set(keys) - {r["source_task_key"] for r in rb}
    if missing:
        sys.exit(f"lines missing after apply: {sorted(missing)}")


def cmd_move(args):
    d = art_dir(args)
    if not args.keys:
        sys.exit("--keys is required")
    ids = [int(k.split(":", 1)[1]) for k in args.keys]
    out = ops_shell(OPS_MOVE % {"ids": ids, "status_id": args.status_id})
    save(d / "move-tasks-response.json", out)
    failed = [r for r in out if r.get("error")]
    for r in out:
        if r.get("error"):
            print(f"{r['task_id']} FAILED: {r['error']}")
            continue
        notes = r["warnings"] + [e["error"] for e in r["follow_up_errors"]]
        suffix = f"  ⚠ {'; '.join(notes)}" if notes else ""
        print(f"{r['task_id']} -> {r['status_name']} (workflow {r['workflow_id']}){suffix}")
    if failed:
        sys.exit(f"{len(failed)} task(s) not moved; see move-tasks-response.json")


def print_preflight(rows):
    for r in rows:
        flag = "⚠ " + "; ".join(r["problems"]) if r["problems"] else "ok"
        print(f"{r['invoice']} {r['status']:7} {r['customer'][:32]:32} ${r['total']:>9} lines={r['lines']:<3} "
              f"charge={r['charge'] or '-':10} {flag}")


def cmd_preflight(args):
    d = art_dir(args)
    rows = helper("django_billing_ops.py", "preflight", {"keys": args.invoices})
    save(d / "preflight.json", rows)
    print_preflight(rows)
    print(f"\nadmin: {ADMIN_INVOICES_URL}")


def cmd_export(args):
    d = art_dir(args)
    if not (args.invoices or args.all_drafts):
        sys.exit("pass --invoices k,k or --all-drafts")
    rows = helper("django_billing_ops.py", "preflight", {"keys": args.invoices})
    save(d / "export-preflight.json", rows)
    print_preflight(rows)
    blocked = [r["invoice"] for r in rows if any("export will fail" in p for p in r["problems"])]
    keys = [r["invoice"] for r in rows if r["invoice"] not in blocked]
    if blocked:
        print(f"skipping (export would fail): {', '.join(blocked)}")
    if not keys:
        sys.exit("nothing to export")
    if not args.yes:
        sys.exit(f"dry run: would export {len(keys)} invoice(s) to ChargeOver prod; rerun with --yes")
    queued = helper("django_billing_ops.py", "export_queue", {"keys": keys})
    save(d / "export-queued.json", queued)
    print(f"queued {len(queued['queued'])}")
    deadline = time.monotonic() + args.timeout
    while True:
        status = helper("django_billing_ops.py", "export_status", queued["queued"])
        pending = [k for k, s in status.items() if s in ("draft", "exporting")]
        if not pending:
            break
        if time.monotonic() > deadline:
            sys.exit(f"timed out after {args.timeout}s; still pending: {pending} (see {ADMIN_INVOICES_URL})")
        time.sleep(EXPORT_POLL_SECONDS)
    rb = helper("django_billing_ops.py", "export_readback", queued["queued"])
    save(d / "export-readback.json", rb)
    for r in rb:
        steps = " | ".join(f"{s['paymethod']}{'#' + str(s['id']) if s['id'] else ''} {s['date']} {s['share']}" for s in r["schedule"])
        problems = [p for p in (r["export_error"], r["schedule_error"], r["backend_mark_error"]) if p]
        mismatch = r["co_total"] is not None and float(r["co_total"]) != float(r["total"])
        print(f"{r['invoice']} {r['status']:7} co={r['co_invoice'] or '-':6} ref={r['refnumber'] or '-'} ${r['total']:>9} "
              f"{'⚠ CO total ' + str(r['co_total']) + ' ' if mismatch else ''}{steps} "
              f"marked={'yes' if r['backend_marked_at'] else 'no'} {('⚠ ' + '; '.join(problems)) if problems else ''}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--date", default=date.today().isoformat(), help="artifact dir name")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("discover")
    s.add_argument("--workflow", default="Installs")
    s.add_argument("--status", default="Bill")
    s.set_defaults(fn=cmd_discover)

    s = sub.add_parser("evidence")
    s.add_argument("--unit-price", default=DEFAULT_PRICE)
    s.add_argument("--tz", default="America/New_York")
    s.set_defaults(fn=cmd_evidence)

    keys_type = lambda v: [k.strip() for k in v.split(",") if k.strip()]  # noqa: E731
    for name, fn in (("preview", cmd_preview), ("apply", cmd_apply), ("move-tasks", cmd_move)):
        s = sub.add_parser(name)
        s.add_argument("--keys", type=keys_type)
        if name == "move-tasks":
            s.add_argument("--status-id", type=int, default=COMPLETED_STATUS_ID)
        s.set_defaults(fn=fn)

    s = sub.add_parser("preflight")
    s.add_argument("--invoices", type=keys_type)
    s.set_defaults(fn=cmd_preflight)

    s = sub.add_parser("export")
    s.add_argument("--invoices", type=keys_type)
    s.add_argument("--all-drafts", action="store_true")
    s.add_argument("--yes", action="store_true", help="actually queue the export")
    s.add_argument("--timeout", type=int, default=EXPORT_TIMEOUT_SECONDS)
    s.set_defaults(fn=cmd_export)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
