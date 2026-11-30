"""Runs inside ops-backend (ops-center) via `manage.py shell`, appended with a `run(json)` or
`readback(json)` call by svb.py. Read-only. Prints one '@@JSON@@' line.

Customer: the FC task's company -> its one FC customer mirror (as
billing/services/service_visits.py resolves it). Drafts and existing lines: ops-center
billing.Invoice / InvoiceLineItem. Hardware evidence: the platform DB copy (nightly,
read-only alias KB_PLATFORM_SQL_DATABASE_ALIAS; its as_of is reported). Install status:
billing.services.all_billable_items(billed_status="pending"); when the backend endpoint is
unavailable, evidence continues without it and says so.

Evidence per task, in the task's window: hardware installs and removals (re-saved install rows
and same-hour swaps filtered out), trackers whose data resumed after SILENCE with no install
(a plug-in or wiring fix leaves no install record), and vehicles created.

Each vehicle is then classified with Dmitry's service-fee rules ($ per vehicle worked on):
new tracker/camera install (including hardware moved from a sold truck) and tracker repairs
count; camera swaps, SIM swaps and removals do not; a repair of hardware installed less than
WARRANTY ago is free; installs under a customer's own (non-staff) login are self-installs.
The sum is the item's `quantity`, and `work_performed` lists only billable vehicles.
"""

import datetime
import json
import re
import uuid
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connections
from django.utils import timezone

from billing.models import Invoice, InvoiceLineItem
from crm.models import FCCustomer, FCTask

# The backend's billing wait: hardware is billable this many days after install.
BILLING_WAIT_DAYS = 5
MAX_ROWS_PER_KIND = 200
# A re-saved install (same hardware, same vehicle, new row) ends and restarts within seconds;
# a swap puts other hardware of the same class on the vehicle within the hour. Neither is a
# removal or a new install.
RESAVE_GAP = datetime.timedelta(minutes=5)
SWAP_GAP = datetime.timedelta(hours=1)
# "Tracker came back online" = a tracker_vehiclestate start after this long with none. Weekends
# and idle equipment produce up to ~7 day gaps fleet-wide, so unnamed vehicles need a long
# silence and a resume within ONLINE_NEAR of the visit; vehicles named in the task text get a
# shorter silence and NAMED_LOOKBACK, since completed_at often lags the real visit by days.
SILENCE_NAMED = datetime.timedelta(days=4)
SILENCE_OTHER = datetime.timedelta(days=7)
ONLINE_NEAR = datetime.timedelta(days=1)
NAMED_LOOKBACK = datetime.timedelta(days=14)
# Per-hardware warranty: replacing or restoring hardware installed less than a year earlier is free.
WARRANTY = datetime.timedelta(days=365)
# An INST task whose "replaced" hardware is this young usually means a reused vehicle record
# (an old vehicle renamed for a new truck), which Dmitry treats as a move, not a warranty repair.
REUSED_RECORD_HINT = datetime.timedelta(days=60)

# (label, hardware class, install table, device column, device table)
INSTALL_TABLES = (
    ("tracker", "tracker", "tracker_trackerinstall", "tracker_id", "tracker_tracker"),
    ("camera", "camera", "ng_dvr_camerainstall", "camera_id", "ng_dvr_camera"),
    ("legacy_cam", "camera", "dvr_camerainstall", "camera_id", "dvr_camera"),
)

ONLINE_SQL = """
WITH w AS (
    SELECT vehicle_id, duration d, lower(duration) lo,
           lag(lower(duration)) OVER (PARTITION BY vehicle_id ORDER BY duration) prev
    FROM tracker_vehiclestate
    WHERE vehicle_id = ANY(%s) AND duration >= tstzrange(%s, %s, '[]') AND lower(duration) < %s
), p AS (
    SELECT vehicle_id, lo, coalesce(prev, (
        SELECT lower(t.duration) FROM tracker_vehiclestate t
        WHERE t.vehicle_id = w.vehicle_id AND t.duration < w.d ORDER BY t.duration DESC LIMIT 1)) prev
    FROM w
)
SELECT vehicle_id, lo, prev FROM p WHERE prev IS NULL OR lo - prev >= %s ORDER BY lo
"""


def _platform():
    return connections[settings.KB_PLATFORM_SQL_DATABASE_ALIAS].cursor()


def _rows(cur, sql, params):
    cur.execute(sql, params)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _as_of(cur):
    try:
        cur.execute("SELECT max(snapshot_taken_at) FROM ops_meta.refresh")
        value = cur.fetchone()[0]
        return value.isoformat() if value else None
    except Exception as exc:
        return f"unknown ({type(exc).__name__})"


def _customer(task_id):
    """((mirror, company, warnings), None) or (None, error), as service_visits resolves it."""
    task = FCTask.objects.select_related("company").filter(fc_task_id=str(task_id)).first()
    if task is None:
        return None, "task is not in the FC task mirror"
    company = task.company
    if company is None:
        return None, "task has no company; fix its attribution in ops-center first"
    mirrors = list(FCCustomer.objects.filter(company=company)[:2])
    if len(mirrors) != 1:
        return None, f"company {company.name!r} has {len(mirrors) or 'no'} FC customer mirrors; it needs exactly one"
    mirror = mirrors[0]
    warnings = []
    if not task.fc_company_id or task.fc_company_id != company.fc_company_id:
        warnings.append(f"task's company {company.name!r} was matched by name, not FC company id; "
                        "customer_id is sent to confirm it, so check the customer is right")
    if mirror.archived or company.is_former_customer:
        warnings.append("customer is archived (service_visit_lines will refuse)")
    if company.is_billable is not True:
        warnings.append("customer is not billable (service_visit_lines will refuse)")
    return (mirror, company, warnings), None


def _install_status():
    try:
        from billing.services import all_billable_items

        items = all_billable_items(billed_status="pending")
    except Exception as exc:
        first_line = (str(exc).strip().splitlines() or [""])[0]
        return {}, f"{type(exc).__name__}: {first_line[:300]}"
    return {i.serial: i.install_status for i in items if i.serial}, None


def _named_in(text, identifier):
    if not identifier or not text:
        return False
    return re.search(rf"(?<![\w-]){re.escape(identifier.strip())}(?![\w-])", text, re.I) is not None


def _install_facts(cur, o, hw_class, table, hw, tz):
    """Who installed it, what it replaced on the vehicle, and where the unit came from."""
    before = o["created"] - RESAVE_GAP
    prior = None
    for _, cls, other, other_hw, _ in INSTALL_TABLES:
        if cls != hw_class:
            continue
        found = _rows(cur, f"SELECT id, created, {other_hw} AS device FROM {other} "
                           "WHERE vehicle_id = %s AND created < %s ORDER BY created DESC LIMIT 1",
                      [o["vehicle_id"], before])
        if found and (prior is None or found[0]["created"] > prior["created"]):
            prior = {**found[0], "table": other}
    moved = _rows(cur, f"SELECT v.identifier FROM {table} i JOIN vehicle_vehicle v ON v.id = i.vehicle_id "
                       f"WHERE i.{hw} = %s AND i.created < %s AND i.vehicle_id <> %s "
                       "ORDER BY i.created DESC LIMIT 1",
                  [o["device"], before, o["vehicle_id"]])
    return {
        "hw": hw_class, "vehicle_id": o["vehicle_id"], "serial": o["serial"],
        "installer": o["installer"], "installer_staff": o["installer_staff"],
        "replaced_installed": prior["created"].astimezone(tz).date().isoformat() if prior else None,
        "replaced_age_days": (o["created"] - prior["created"]).days if prior else None,
        "same_unit_reinstalled": bool(prior and prior["table"] == table and prior["device"] == o["device"]),
        "moved_from": moved[0]["identifier"] if moved else None,
        "installed_at": o["created"].isoformat(),
    }


def _evidence(cur, customer_id, day, before, after, tz, text):
    lo = datetime.datetime.combine(day - datetime.timedelta(days=before), datetime.time.min, tz)
    hi = datetime.datetime.combine(day + datetime.timedelta(days=after + 1), datetime.time.min, tz)
    rows, warnings = [], []

    def row(kind, when, vehicle, rid, detail="", **extra):
        rows.append({"kind": kind, "date": when.astimezone(tz).date().isoformat(),
                     "vehicle": vehicle or "?", "id": f"{kind}:{rid}", "detail": detail, **extra})

    def capped(kind, found):
        if len(found) > MAX_ROWS_PER_KIND:
            warnings.append(f"more than {MAX_ROWS_PER_KIND} {kind} records; list truncated")
        return found[:MAX_ROWS_PER_KIND]

    for label, hw_class, table, hw, device_table in INSTALL_TABLES:
        started = _rows(cur, f"""
            SELECT i.id, i.created, i.vehicle_id, i.{hw} AS device, v.identifier, d.serial,
                   u.email AS installer, u.is_staff AS installer_staff
            FROM {table} i JOIN vehicle_vehicle v ON v.id = i.vehicle_id
            LEFT JOIN {device_table} d ON d.id = i.{hw}
            LEFT JOIN authentication_user u ON u.id = i.created_by_user_id
            WHERE v.customer_id = %s AND i.created >= %s AND i.created < %s
            ORDER BY i.created LIMIT %s""", [customer_id, lo, hi, MAX_ROWS_PER_KIND + 1])
        for o in capped(f"{label}_install", started):
            resaved = _rows(cur, f"""
                SELECT 1 FROM {table} WHERE vehicle_id = %s AND {hw} = %s AND id <> %s
                AND upper(duration) BETWEEN %s AND %s LIMIT 1""",
                            [o["vehicle_id"], o["device"], o["id"],
                             o["created"] - RESAVE_GAP, o["created"] + RESAVE_GAP])
            if not resaved:
                row(f"{label}_install", o["created"], o["identifier"], o["id"],
                    **_install_facts(cur, o, hw_class, table, hw, tz))
        ended = _rows(cur, f"""
            SELECT i.id, upper(i.duration) AS ended, i.vehicle_id, v.identifier
            FROM {table} i JOIN vehicle_vehicle v ON v.id = i.vehicle_id
            WHERE v.customer_id = %s AND upper(i.duration) >= %s AND upper(i.duration) < %s
            ORDER BY i.modified LIMIT %s""", [customer_id, lo, hi, MAX_ROWS_PER_KIND + 1])
        for o in capped(f"{label}_removed", ended):
            end = o["ended"]
            replaced = any(
                _rows(cur, f"""
                    SELECT 1 FROM {other} WHERE vehicle_id = %s AND created <= %s
                    AND (upper_inf(duration) OR upper(duration) > %s)
                    AND NOT (%s AND id = %s) LIMIT 1""",
                      [o["vehicle_id"], end + SWAP_GAP, end, other == table, o["id"]])
                for _, cls, other, _, _ in INSTALL_TABLES if cls == hw_class
            )
            if not replaced:
                row(f"{label}_removed", end, o["identifier"], o["id"])

    installed = {r["vehicle"] for r in rows if r["kind"] == "tracker_install"}
    vehicles = {r["id"]: r["identifier"] for r in _rows(
        cur, "SELECT id, identifier FROM vehicle_vehicle WHERE customer_id = %s", [customer_id])}
    named = [pk for pk, ident in vehicles.items() if _named_in(text, ident)]
    others = [pk for pk in vehicles if pk not in named]
    visit = datetime.datetime.combine(day, datetime.time.min, tz)
    found = []
    for ids, start, stop, silence in (
        (named, visit - NAMED_LOOKBACK, hi, SILENCE_NAMED),
        (others, visit - ONLINE_NEAR, visit + datetime.timedelta(days=1) + ONLINE_NEAR, SILENCE_OTHER),
    ):
        if ids:
            cur.execute(ONLINE_SQL, [ids, start, start, stop, silence])
            found += cur.fetchall()
    for vehicle_id, resumed, prev in sorted(found, key=lambda r: r[1]):
        ident = vehicles[vehicle_id]
        if ident in installed:
            continue
        detail = (f"tracker data back {resumed.astimezone(tz):%m-%d %H:%M} after "
                  f"{(resumed - prev).days}d silent" if prev else
                  f"first tracker data {resumed.astimezone(tz):%m-%d %H:%M}")
        is_named = vehicle_id in named
        detail += "; named in task" if is_named else "; not named in task, not in draft"
        current = _rows(cur, "SELECT created FROM tracker_trackerinstall WHERE vehicle_id = %s "
                             "AND created <= %s ORDER BY created DESC LIMIT 1", [vehicle_id, resumed])
        current = current[0]["created"] if current else None
        row("tracker_online", resumed, ident, f"{vehicle_id}:{resumed.isoformat()}", detail,
            named=is_named, vehicle_id=vehicle_id,
            unit_installed=current.astimezone(tz).date().isoformat() if current else None,
            unit_age_days=(resumed - current).days if current else None)

    created = _rows(cur, "SELECT id, created, identifier FROM vehicle_vehicle WHERE customer_id = %s "
                         "AND created >= %s AND created < %s ORDER BY created LIMIT %s",
                    [customer_id, lo, hi, MAX_ROWS_PER_KIND + 1])
    for v in capped("vehicle_created", created):
        row("vehicle_created", v["created"], v["identifier"], v["id"])
    return rows, warnings


def _join(names):
    names = list(dict.fromkeys(names))
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + (", and " if len(names) > 2 else " and ") + names[-1]


def _classify(evidence, app_status):
    """Per-vehicle service-fee verdicts from the evidence rows (see module docstring)."""
    by_vehicle = {}
    for e in evidence:
        if e["kind"] in ("vehicle_created",) or (e["kind"] == "tracker_online" and not e.get("named")):
            continue
        by_vehicle.setdefault(e["vehicle"], []).append(e)

    vehicles = []
    for name, rows in by_vehicle.items():
        actions, notes, installers = set(), [], set()
        self_install = False
        for e in rows:
            kind = e["kind"]
            if kind.endswith("_removed"):
                notes.append(f"{kind[:-len('_removed')].replace('legacy_cam', 'camera')} removed (not billed)")
                continue
            if kind == "tracker_online":
                age = e.get("unit_age_days")
                if age is not None and age < WARRANTY.days:
                    notes.append(f"warranty: tracking restored on a tracker from {e['unit_installed']}")
                else:
                    actions.add("restored")
                    notes.append("tracking restored")
                continue
            hw = e["hw"]
            if e.get("installer"):
                installers.add(e["installer"])
            if e.get("installer_staff") is False:
                self_install = True
            app = app_status.get(e.get("serial") or "")
            tag = f" [app: {app}]" if app else ""
            if e.get("same_unit_reinstalled"):
                notes.append(f"same {hw} re-installed (not billed){tag}")
            elif e.get("replaced_installed") is None:
                actions.add(f"new_{hw}")
                moved = f", moved from {e['moved_from']}" if e.get("moved_from") else ""
                notes.append(f"new {hw}{moved}{tag}")
            elif hw == "camera":
                notes.append(f"camera swap, old unit from {e['replaced_installed']} (not billed){tag}")
            elif e["replaced_age_days"] < WARRANTY.days:
                notes.append(f"warranty: tracker replaced, old unit from {e['replaced_installed']}{tag}")
            else:
                actions.add("replaced_tracker")
                notes.append(f"tracker replaced, old unit from {e['replaced_installed']}{tag}")
        if self_install:
            notes.append(f"self-install by {', '.join(sorted(installers))} (not billed)")
            actions = set()
        vehicles.append({"vehicle": name, "billable": bool(actions), "actions": sorted(actions),
                         "notes": list(dict.fromkeys(notes)), "installers": sorted(installers)})
    return vehicles


PHRASES = {
    "both": ("installed a camera and tracker on", "installed a camera and tracker on"),
    "new_tracker": ("installed a tracker on", "installed trackers on"),
    "new_camera": ("installed a camera on", "installed cameras on"),
    "replaced_tracker": ("replaced the tracker on", "replaced the trackers on"),
    "restored": ("restored tracking on", "restored tracking on"),
}


def _describe(vehicles):
    groups = {}
    for v in vehicles:
        a = set(v["actions"])
        if {"new_tracker", "new_camera"} <= a:
            groups.setdefault("both", []).append(v["vehicle"])
        elif a & {"new_tracker", "new_camera"}:
            groups.setdefault(next(iter(a & {"new_tracker", "new_camera"})), []).append(v["vehicle"])
        if "replaced_tracker" in a:
            groups.setdefault("replaced_tracker", []).append(v["vehicle"])
        if "restored" in a and not a & {"new_tracker", "replaced_tracker"}:
            groups.setdefault("restored", []).append(v["vehicle"])
    parts = [f"{PHRASES[k][len(names) > 1]} {_join(names)}" for k, names in groups.items()]
    if not parts:
        return ""
    text = _join(parts)
    return text[0].upper() + text[1:] + "."


def _exemption(customer_id, name, exemptions):
    for key, reason in exemptions.items():
        if key == customer_id or key.strip().lower() == (name or "").strip().lower():
            return reason
    return None


def _task_text(desc):
    text = re.sub(r"<[^>]+>", " ", desc or "")
    return " ".join(text.split())


def run(raw):
    p = json.loads(raw)
    tz = ZoneInfo(p["tz"])
    app_status, app_error = _install_status()
    items = []
    with _platform() as cur:
        as_of = _as_of(cur)
        for task in p["tasks"]:
            key = f"fc-task:{task['task_id']}"
            item = {"source_task_key": key, "task_id": task["task_id"], "number": task["number"],
                    "name": task["name"], "company_name": task["company_name"],
                    "task_text": _task_text(task["description"]), "unit_price": p["unit_price"],
                    "warnings": [], "evidence": [], "vehicles": [], "customer_id": None}
            if not task["completed_at"]:
                item["warnings"].append("task has no completed_at")
                item["service_date"] = None
            else:
                completed = datetime.datetime.fromisoformat(task["completed_at"]).astimezone(tz)
                item["service_date"] = completed.date().isoformat()
            resolved, err = _customer(task["task_id"])
            if resolved is None:
                item["match_error"] = err
                item["work_performed"] = ""
                item["quantity"] = 0
                items.append(item)
                continue
            mirror, company, cust_warnings = resolved
            customer_id = str(uuid.UUID(mirror.source_id))
            item.update(customer_id=customer_id, customer_name=mirror.name,
                        customer_number=mirror.number)
            item["warnings"] += cust_warnings
            drafts = list(Invoice.objects.filter(fc_customer_id=customer_id,
                                                 status__in=Invoice.OPEN_STATUSES).order_by("created_at"))
            item["draft_external_key"] = drafts[0].external_key if drafts else None
            item["draft_status"] = drafts[0].status if drafts else None
            if drafts and drafts[0].status != Invoice.Status.DRAFT:
                item["warnings"].append(f"invoice {drafts[0].external_key} is {drafts[0].status}, not editable")
            existing = InvoiceLineItem.objects.filter(source_task_key=key).select_related("invoice").first()
            if existing:
                item["warnings"].append(f"line already exists on invoice {existing.invoice.external_key}")
            if item["service_date"]:
                day = datetime.date.fromisoformat(item["service_date"])
                item["evidence"], ev_warnings = _evidence(cur, customer_id, day, p["window_before"],
                                                          p["window_after"], tz, item["task_text"])
                item["warnings"] += ev_warnings
                dates = {e["date"] for e in item["evidence"] if e["kind"] != "vehicle_created"}
                if dates and item["service_date"] not in dates:
                    item["warnings"].append(f"completed {item['service_date']} but hardware records are on {sorted(dates)}")
            if not item["evidence"]:
                item["warnings"].append(f"no hardware records in window (platform copy as of {as_of})")
            item["vehicles"] = _classify(item["evidence"], app_status)
            item["quantity"] = sum(v["billable"] for v in item["vehicles"])
            item["work_performed"] = _describe(item["vehicles"])
            if reason := _exemption(customer_id, mirror.name, p.get("exemptions", {})):
                item["skip_reason"] = f"customer exempt: {reason}"
                item["quantity"] = 0
            elif not item["quantity"]:
                item["skip_reason"] = "no billable vehicle (see notes)"
            cutoff = timezone.now() - datetime.timedelta(days=BILLING_WAIT_DAYS)
            if any(e.get("installed_at") and datetime.datetime.fromisoformat(e["installed_at"]) > cutoff
                   for e in item["evidence"] if e["kind"].endswith("_install")):
                item["warnings"].append(f"hardware installed within the {BILLING_WAIT_DAYS}-day billing wait; hold so fee and hardware go out together")
            for e in item["evidence"]:
                age = e.get("replaced_age_days")
                if (age is not None and age < REUSED_RECORD_HINT.days and not e.get("same_unit_reinstalled")
                        and (task["name"] or "").upper().startswith("INST")):
                    item["warnings"].append(f"{e['vehicle']}: replaced {e['hw']} was only {age} days old on an install task; reused vehicle record? (treat as a move)")
            items.append(item)

    seen = {}
    for it in items:
        for e in it["evidence"]:
            if e["kind"] != "vehicle_created":
                seen.setdefault((it.get("customer_id"), e["id"]), []).append(it["source_task_key"])
    for it in items:
        dup = sorted({k for e in it["evidence"] for k in seen.get((it.get("customer_id"), e["id"]), []) if k != it["source_task_key"]})
        if dup:
            it["warnings"].append(f"shares hardware records with {', '.join(dup)}; likely one visit")
    print("@@JSON@@" + json.dumps({"items": items, "platform_as_of": as_of,
                                   "install_status_error": app_error}, default=str))


def readback(raw):
    keys = json.loads(raw)
    rows = []
    for l in InvoiceLineItem.objects.filter(source_task_key__in=keys).select_related("invoice", "product"):
        rows.append({"source_task_key": l.source_task_key, "customer": l.invoice.customer_name,
                     "invoice": l.invoice.external_key, "invoice_status": l.invoice.status,
                     "invoice_total": str(l.invoice.total_amount), "product": l.product.external_key,
                     "quantity": l.quantity, "unit_price": str(l.unit_price), "amount": str(l.total_price),
                     "actor": l.source_actor, "description": l.description})
    print("@@JSON@@" + json.dumps(rows))
