---
name: bill-service-visits
description: Audit the ops-center Service visits billing page (Installs/Bill tasks and staff installs with no task) against Fleet Chaser evidence and fill it out with proposals for Dmitry to review; he bills from the page. Use when asked to "do the service billing", "audit the service page", "fill out the service visits", "bill the tasks", "run service visit billing", or "bill the Bill column".
---

# Bill service visits — audit and fill out the page

Service fees bill only on ops-center's **Service visits** page,
<https://ops.dlco.us/admin/billing/review/service-visits/> (Dmitry, 2026-12-03). This skill
audits that page and writes **proposals** into its saved state. It never bills, never moves
FC tasks and never exports. Dmitry reviews the proposals on the page, saves what he agrees
with and clicks **Bill selected** himself. Rules: `~/Projects/ops-center/docs/billing.md`
"Service billing"; decisions in its `docs/decisions.md` (2026-12-03).

Tools (fleetchaser-kb MCP): `service_billing_review` (read) and
`service_billing_propose` (write, preview by default). Evidence: `company_timeline`,
`list_tasks`, `fc_get_task`, `search`, `get_document`, and the Fleet Chaser Admin MCP
(`get_vehicle_device_history`, `list_customer_devices`, `get_tracker_diagnostics`) when the
session has it, else `run_sql(database="platform")`.

## Fixed rules (do not re-ask)

- $75 per billable vehicle; a vehicle counts once (the page's overlap rule).
- Not billed: camera swaps/repairs, SIM swaps, SD card pulls, same unit re-installed,
  self-installs, drop-offs, exempt customers.
- Warranty (tracker under a year old) is Dmitry's call each time: never decide it. Say what
  the evidence shows (unit age, what failed, whether we caused it) and leave the quantity as
  the review counted unless the evidence clearly says otherwise.
- Installs with no recorded installer show at $0 for Dmitry to change.
- "No install record" = plug-in or wiring fix; it bills if the task really did that work on
  that vehicle.

## Procedure

1. `service_billing_review(section="problems")`, then `section="clean"`; page with
   `offset` while `more`. Note the header: `platform_as_of`, `orphans_since` and its source,
   `blockers` (any blocker: stop and report it, nothing can bill).
2. For every **problems** item, check the evidence at company scope (ops-center AGENTS.md
   §10: all contacts, events after the visit, FC tasks):
   - *no install record*: did the visit work on that vehicle? Subtasks, task notes, tech
     chat, calls/texts around `in_bill_at`; did the tracker resume checking in after it?
   - *overlap* ("also billed on <key>"): the same work twice (duplicate or follow-up task)
     → hold at 0; a genuinely separate visit → propose the vehicles back, with the reason.
   - *warranty*: unit install date, what failed, cause → a note for Dmitry.
   - *reused record*, *name-matched customer*, *unknown installer*, *installs with no
     task* (was it billed some other way, e.g. a fleet install on a hardware invoice?).
   - not billable / exempt customer → hold with that reason.
3. For **clean** items, spot-check that the work text matches the evidence; propose bill.
4. `service_billing_propose(entries, apply=false)` first. Per item: `key`, `proposal`
   (`bill`|`hold`), `note` (the evidence, short, with refs like `call:123`, `task #4713`),
   and `quantity` / `work_performed` only when changing them. Pass `reviewed_quantity` and
   `reviewed_install_records` from the read so a moved review refuses the entry. Fix the
   preview's error rows, then repeat with `apply=true`.
   - Dmitry's own saved entries are refused; put disagreements in the report instead.
   - Work text describes evidenced work only; ops-center prefixes
     "Service fee for site visit on <date>: ".
5. Report: page link; counts (proposed bill / hold, $ proposed); every hold and every
   changed quantity with its one-line reason; decisions waiting on him (warranty, overlaps
   that may be separate visits, installs with no task); anything unverified.

## After he bills

Export is his: admin action **Send reviewed drafts to ChargeOver (prod)** at
<https://ops.dlco.us/admin/billing/invoice/> (its confirmation page runs the ChargeOver
preflight). Run it only on his explicit OK.
