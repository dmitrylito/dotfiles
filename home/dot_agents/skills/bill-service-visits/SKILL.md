---
name: bill-service-visits
description: Bill Fleet Chaser service visits from the Installs/Bill workboard column through ops-center's billing app - discover live tasks, classify each vehicle with the service-fee rules, dry-run service_visit_lines, ask Dmitry which tasks to bill via a selection prompt, apply to the ops-center drafts, verify, move billed tasks to Completed, then preflight and export the drafts to ChargeOver prod. Use when asked to "do the service billing", "bill the tasks", "run service visit billing", "bill the Bill column", or "export the invoices to ChargeOver".
---

# Bill service visits

One invocation, one selection prompt, then apply; export is a second, explicit OK. Agent-agnostic:
lives in `~/.agents/skills/bill-service-visits/` (symlinked from `~/.claude/skills` and
`~/.codex/skills`). Driver: `~/.agents/skills/bill-service-visits/svb.py` (stdlib, run from any
cwd, `--help` for flags). Artifacts land in `~/.local/state/service-visit-billing/<date>/`;
nothing is written to ops-center until `apply`, and nothing reaches ChargeOver until
`export --yes`.

ops-center owns invoice drafts, service-visit lines and the ChargeOver export (Dmitry,
2026-11-30; backend PR #621 dropped). Reference: `~/Projects/ops-center/docs/billing.md`.

## Requirements (read before running)

- Container `ops-backend` (ops-center prod, deployed `master` with the `billing` app). Every
  step runs `manage.py` there; `apply` goes through `make -C ~/Projects/ops-center manage …
  --apply`, which snapshots the ops DB first.
- Customer = the FC task's company → its one FC customer mirror (`mirror_fc_customer`), the
  same resolution `service_visit_lines` uses. A task with no company or not exactly one mirror
  is unresolved: fix the attribution in ops-center, then rerun `evidence`. Never guess.
- Hardware evidence reads the **platform DB copy** (nightly; `evidence` prints its `as_of`), so
  work finished today has no install records yet.
- Install status (`[app: new_vehicle|replacement]`) comes from the backend billable-items API
  via `all_billable_items`. As of 2026-11-30 that endpoint is not deployed (404); `evidence`
  prints a note and continues without it.
- ChargeOver prod credentials are ops-center's `CO_PROD_*`. The admin export needs the
  `billing.export_invoice_to_chargeover` permission; `svb.py export` runs the same task from
  the container shell.

## Decisions already made (do not re-ask)

- Service fee is **$75.00 per vehicle worked on**: one line per task, `quantity` = billable
  vehicles. `evidence` computes it per vehicle:
  - counts: new tracker/camera install (a vehicle getting both counts once), hardware moved
    from a sold truck into a replacement truck (Toro 715), tracker replaced when the old unit
    is a year old or more, tracking restored on a tracker a year old or more (vehicle named in
    the task).
  - does not count: camera swaps/repairs, SIM swaps, removals, warranty work (the replaced or
    restored unit is under a year old, whatever the vehicle's age), customer self-installs
    (install row created by a non-staff login, e.g. Charlotte Steel TK11, Wood Harvest).
- Exemptions live in `~/.local/state/service-visit-billing/exemptions.json`
  (`{"<customer name or uuid>": "<reason>"}`); Heaven and Earth Landscaping is exempt.
  One-off calls (United's PT-53 install, ELS's 10-21 move, Helms, EGC on 2026-10-27) are made
  in the selection prompt, not added to the file.
- Hold a visit whose hardware is still inside the 5-day billing wait; evidence warns.
- Service date = task `completed_at` in `America/New_York`. Show install-date mismatches as
  warnings; don't silently substitute.
- Every item sends `customer_id` (always known from the mirror), so tasks whose company was
  matched by name pass; `evidence` warns on those so the customer gets a look in the prompt.
- Every task that receives a line moves **Bill → Completed** (Installs status id 4) right after
  apply. Not "Billed" (5). Skipped tasks stay in Bill; never move a task that got no line.
- Customers with `telemetry_unit_price = 0` (e.g. Carolina Curb & Gutter) have free tracker
  hardware by design.
- Export schedule = ChargeOver's "Invoice now, charge in 30 days": an `inv` step tomorrow
  (Eastern; ChargeOver rejects same-day dates) that makes ChargeOver email the invoice, then
  100% on the newest ACH (else newest card) at invoice date + 30. No ACH/card → email step only.
  Never call ChargeOver's `_action/email` (Dmitry, 2026-10-27). ops-center's export does this.

## Procedure

1. `svb.py discover` - live Installs/Bill tasks from the ops-center task mirror → `tasks.json`.
   If empty, stop.
2. `svb.py evidence` → `manifest.json` + per task: customer, target draft (`append <key>` or
   `NEW draft`), one line per vehicle (`✔`/`✘` with the reason: new, moved from X, warranty
   with old-unit date, camera swap, self-install by <login>, `[app: …]` when available),
   warnings, and `=> N vehicle(s) x $75 = $… : <work_performed>` or `=> no line: <reason>`.
   - Unnamed `tracker_online` vehicles are listed but never counted; add one only if Dmitry
     confirms (edit `quantity` and `work_performed` in `manifest.json`).
   - Overrides go in `manifest.json` (`quantity`, `work_performed`). Descriptions describe
     evidenced work only; ops-center prefixes `Service fee for site visit on <date>: `.
3. `svb.py preview` - `manage.py service_visit_lines` dry run of every item with quantity > 0.
   All rows `ready` or `already_exists`; fix `error` rows first.
4. **Selection prompt**, multi-select, one task per option (Dmitry prefers individual options
   over groups): `AskUserQuestion`, 4 questions × 4 options per call, more calls as needed.
   Label `#4037 Axtraction → append 20000006` / `→ NEW draft`; description = vehicles, $ and
   the reasons/warnings. List the no-line tasks with their reasons in the question text so
   skips are visible. Unselected = skip.
5. `svb.py apply --keys fc-task:…` (actor `svb:$USER`; refuses keys whose item changed since
   preview), then check the readback (service-fee, qty, $75, invoice).
6. `svb.py move-tasks --keys <same keys>`; confirm each prints `Completed`.
7. Drafts can also get hardware lines from the review pages (`/admin/billing/review/`) before
   export; that is Dmitry's call, not part of this skill.
8. `svb.py preflight` - read-only ChargeOver prod checks on every exportable draft: no
   ChargeOver customer or inactive customer (export would fail; create/reactivate in the
   backend admin or ChargeOver only if Dmitry says so), no ACH/card (email only), newest card
   expired (30-day charge will fail), an earlier failure or unconfirmed create. Show the list
   and totals and get an explicit OK.
9. `svb.py export --all-drafts --yes` (or `--invoices k,k`): reruns preflight, skips invoices
   whose export would fail, queues `billing.tasks.export_invoices_to_chargeover(ids, "prod")` -
   the task behind the admin action **Send reviewed drafts to ChargeOver (prod)** at
   <https://ops.dlco.us/admin/billing/invoice/> - waits, then reads back each invoice: status,
   ChargeOver id and refnumber, CO total, schedule, backend mark-billed. Without `--yes` it is a
   dry run. Dmitry may instead run the admin action himself; then read back with `preflight`
   (still listed = not sent) or the admin.
10. Report: lines added (task → invoice), skipped tasks and why, exported invoices with
    schedule, anything flagged (no pay method, expired card, failed export, schedule or
    mark-billed error).

## Gotchas

- Vehicle records are sometimes reused (an old vehicle renamed for a new truck, e.g. Stronghold
  "17 Volvo Jacob Trans"). Evidence then reads earlier installs as a replacement and warns
  "reused vehicle record?"; Dmitry treats it as a move, so override to billable.
- Two tasks sharing install records is one visit billed twice; the warning names the pair and
  each task counts every shared vehicle. Split them by task text or offer one.
- FC app forms (Install Form 46, Device Repair 30, Service Visit 43) were barely used as of
  2026-10-27; extra evidence at most.
- `already_exists` with identical values is safe; a reused key with different values fails
  closed. Never bypass by changing the key. To change a line already applied, edit it in the
  ops-center admin (the total is recalculated on save).
- `service_visit_lines` refuses a customer whose open invoice is `exporting` or `failed`, an
  archived customer, and one whose `Company.is_billable` is not true; evidence warns first.
- A failed export leaves the invoice `failed` with `export_error`; fix the cause and export
  again (adding a line returns it to draft). An invoice with `unconfirmed_create_at` set is
  refused until someone checks ChargeOver and clears it (docs/billing.md).
- ChargeOver staging (`fleetchaser-staging2`) returned "Trial Expired" (HTTP 402) on
  2026-10-27; there is no safe sandbox.
