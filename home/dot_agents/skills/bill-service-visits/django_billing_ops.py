"""Runs inside ops-backend (ops-center) via `manage.py shell`, appended with one call by svb.py:
preflight / export_queue / export_status / export_readback. Prints one '@@JSON@@' line.

Only export_queue writes anything: it queues billing.tasks.export_invoices_to_chargeover for
the exportable invoices (billing.services.chargeover.runs.exportable), the same task the
admin action "Send reviewed drafts to ChargeOver (prod)" queues. Everything else reads
ops-center and ChargeOver only. ChargeOver credentials come from ops-center's CO_PROD_*.
"""

import datetime
import json

from billing.models import Invoice
from billing.services.chargeover.client import ChargeOverClient
from billing.services.chargeover.common import co_value
from billing.services.chargeover.runs import exportable


def _exportable(keys):
    qs = exportable(Invoice.objects.all())
    if keys:
        qs = qs.filter(external_key__in=keys)
    return list(qs.order_by("customer_name"))


def _card_expired(card, today):
    try:
        year, month = int(card.get("expdate_year")), int(card.get("expdate_month"))
    except (TypeError, ValueError):
        return False
    return (year, month) < (today.year, today.month)


def preflight(raw):
    p = json.loads(raw)
    client = ChargeOverClient("prod")
    today = datetime.date.today()
    rows = []
    try:
        for inv in _exportable(p.get("keys")):
            row = {"invoice": inv.external_key, "status": inv.status, "customer": inv.customer_name,
                   "number": inv.customer_number, "total": str(inv.total_amount),
                   "lines": inv.lines.count(), "problems": [], "charge": None}
            co_id = inv.chargeover_customer_id or co_value(
                client.get_customer(inv.customer_number) if inv.customer_number else None,
                "customer_id", "id")
            if not co_id:
                row["problems"].append("no ChargeOver customer: export will fail "
                                       "(create it in the backend admin)")
                rows.append(row)
                continue
            co_id = str(co_id)
            row["co_customer_id"] = co_id
            co = client._get_record(f"/customer/{co_id}") or {}
            if co.get("customer_status_state") == "i":
                row["problems"].append(f"ChargeOver customer {co_id} is {co.get('customer_status_name')}: export will fail")
            ach = client.list_ach_accounts(co_id)
            cards = client.list_creditcards(co_id)
            if ach:
                row["charge"] = f"ach#{max(int(a['ach_id']) for a in ach)}"
            elif cards:
                newest = max(cards, key=lambda c: (c.get("write_datetime") or "", int(c["creditcard_id"])))
                row["charge"] = f"card#{newest['creditcard_id']}"
                if _card_expired(newest, today):
                    row["problems"].append(
                        f"card#{newest['creditcard_id']} expired {newest.get('expdate_month')}/{newest.get('expdate_year')}: 30-day charge will fail")
            else:
                row["problems"].append("no ACH or card: email only, no auto-charge")
            if inv.status == Invoice.Status.FAILED:
                row["problems"].append(f"failed earlier: {inv.export_error[:160]}")
            if inv.unconfirmed_create_at:
                row["problems"].append("unconfirmed earlier create: check ChargeOver before exporting")
            rows.append(row)
    finally:
        client.close()
    print("@@JSON@@" + json.dumps(rows))


def export_queue(raw):
    from billing.tasks import export_invoices_to_chargeover

    p = json.loads(raw)
    invoices = _exportable(p["keys"])
    ids = [str(i.pk) for i in invoices]
    if ids:
        export_invoices_to_chargeover.delay(ids, "prod")
    print("@@JSON@@" + json.dumps({"queued": [i.external_key for i in invoices]}))


def export_status(raw):
    keys = json.loads(raw)
    print("@@JSON@@" + json.dumps({i.external_key: i.status for i in Invoice.objects.filter(external_key__in=keys)}))


def export_readback(raw):
    keys = json.loads(raw)
    client = ChargeOverClient("prod")
    rows = []
    try:
        for inv in Invoice.objects.filter(external_key__in=keys).order_by("customer_name"):
            row = {"invoice": inv.external_key, "status": inv.status, "customer": inv.customer_name,
                   "total": str(inv.total_amount), "co_invoice": inv.chargeover_invoice_id,
                   "refnumber": inv.chargeover_refnumber,
                   "export_error": inv.export_error[:300], "schedule_error": inv.payment_schedule_error[:300],
                   "payment_scheduled_at": inv.payment_scheduled_at,
                   "backend_marked_at": inv.backend_marked_at,
                   "backend_mark_error": inv.backend_mark_error[:300],
                   "co_total": None, "schedule": []}
            if inv.chargeover_invoice_id:
                co = client.get_invoice_by_id(inv.chargeover_invoice_id) or {}
                row["co_total"] = co.get("total")
                row["co_url"] = co.get("url_self")
                row["schedule"] = [
                    {"paymethod": e.get("paymethod"), "id": e.get("ach_id") or e.get("creditcard_id"),
                     "date": e.get("date"), "share": e.get("amount_or_percent_formatted")}
                    for e in co.get("schedule", [])]
            rows.append(row)
    finally:
        client.close()
    print("@@JSON@@" + json.dumps(rows, default=str))
