---
name: bill-service-visits
description: Bill Fleet Chaser service visits (Installs/Bill workboard tasks and staff installs with no task) through ops-center's Service visits admin page, then export the drafts to ChargeOver. Use when asked to "do the service billing", "bill the tasks", "run service visit billing", "bill the Bill column", or "export the invoices to ChargeOver".
---

# Bill service visits

Service fees are billed only on ops-center's **Service visits** page,
<https://ops.dlco.us/admin/billing/review/service-visits/> (Dmitry, 2026-12-03). The old
per-task scripts (`svb.py`) and the `service_visit_lines` command / KB MCP tool are gone:
nothing else can bill an FC task. Rules and mechanics: `~/Projects/ops-center/docs/billing.md`,
section "Service billing"; decisions in its `docs/decisions.md` (2026-12-03).

## What the page does

- One item per Installs task in Bill, ready 5 days after it moved into Bill; $75 per billable
  vehicle, reconciled against staff installs (platform copy). Staff installs no task covers
  are one item per customer, from the oldest tracker on a draft invoice onward.
- Clean items are pre-selected and collapsed; items with warnings are listed first.
  **Bill selected** adds the lines to the customers' drafts and moves billed tasks
  Bill → Completed. An unselected task stays in Bill.
- Warranty (tracker under a year old), unknown installers and no-install-record fixes are
  flagged for Dmitry to set the quantity; the page never decides warranty.

## Running it for Dmitry

- Read the page state without billing: `docker exec -i ops-backend python manage.py shell`
  with `review_service_billing()` from `billing.services.service_visits.task_billing`
  (read-only). Summarize ready / needs-a-look / waiting, and the orphan cutoff.
- Billing is Dmitry's click on the page unless he explicitly asks an agent to bill.
- Export: admin action **Send reviewed drafts to ChargeOver (prod)** at
  <https://ops.dlco.us/admin/billing/invoice/>; its confirmation page runs the ChargeOver
  preflight. Export needs his explicit OK.
