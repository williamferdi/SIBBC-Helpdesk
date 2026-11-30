# Technical documentation

## 1. Architecture

Separate Frappe app `sibbc_servicedesk`, installed only on erp.sibbc.org, on top of standard
Frappe Helpdesk. **No Helpdesk core code is modified**; integration is through:

| Mechanism | Used for |
|---|---|
| Custom fields on HD Ticket (`sd_*`, "Service Desk" tab) | requester, routing, stage pointer, SLA figures, counters |
| `doc_events` HD Ticket | routing, SLA planning, stage creation, metrics, reopen, closure guard |
| `doc_events` Communication | requester replies answer pending clarifications |
| `doc_events` Assignment Rule | keep auto-assignment of empty teams disabled |
| HD Ticket Status records | Awaiting Requester / Approval / Confirmation (category Paused) |
| HD Ticket Template rows | category picker on the portal form, fields in agent sidebar |
| HD Form Scripts (managed) | agent "Workflow" dropdown; portal "Confirm completion" |
| Helpdesk SLA sync | Helpdesk's own default SLA follows our calendar and priority targets |
| `permission_query_conditions` / `has_permission` | department scope of Service Desk records |
| `scheduler_events` (cron */15) | refresh running timers, reminders, escalations, automatic delays |

```
sibbc_servicedesk/
  engine/        working_hours.py, intervals.py (pure Python) · calendar_loader.py (Frappe adapter)
  services/      ticket, stage, activity, approval, clarification, waits, timers, timing,
                 ticket_state, escalation, closure, authz, guard, notify, hd_sla_sync, assignment
  reports/       common (scope, filters) · tickets · workflow · people · approvals · clarifications · registry
  service_desk/  doctype/ (22) · report/ (42) · number_card/ (29) · dashboard_chart/ (7) · workspace/ (3)
  setup/         install (seeding), ticket_setup (fields, statuses, template, form scripts, HD Settings)
  api.py · dashboard.py · permissions.py · demo.py · patches/ · tests/
tools/           gen_doctypes.py · gen_reports.py (generators, stdlib only)
deploy/admin/    setup script, nginx, sudoers, installer SQL
```

## 2. Data model

| DocType | Spec | Key points |
|---|---|---|
| HD Ticket (Helpdesk) | §4 | one ID for life; `sd_current_stage`, counts, due dates, metrics |
| Helpdesk Department Workflow Stage | §5.1 | one per department visit; timestamps + minutes; mandatory flag |
| Helpdesk Department Handover Log | §5.2 | Initial / Transfer / Return / Reassignment / Reopen |
| Helpdesk Activity Log | §8 | parallel allowed; own holds; overrun flag |
| Helpdesk Delay Log | §9 | category, responsibility, internal/external, source (manual/automatic) |
| Helpdesk Approval Log | §6 | per request and level; resubmission chain `previous_approval`; amount permlevel 1 |
| Helpdesk Clarification Log | §7 | per request; response linked to the Communication |
| Helpdesk Timer Event | §3, §7.4 | Pause / Resume, reason, source reference; never edited |
| Helpdesk Escalation Rule / Log | §5.4, §11 | configurable triggers; idempotent log |
| Helpdesk Ticket Reopen Log, Closure Exception | §4, §10 | reopen history; authorised closure |
| Working Calendar (+5 child tables), Department (+members), Employee Profile, Service Category (+route), SLA Rule, Service Desk Settings | §3, §11, Phase 1 | configuration |

All records have `track_changes` (Version history). Workflow-maintained fields are protected
server-side (`services/guard.py`); history records cannot be deleted except by System Manager.

## 3. Lifecycle

1. **Insert** (`services/ticket.before_insert`): portal-supplied routing fields are discarded;
   requester profile → employee ID, requesting department; category → service department →
   HD Team; priority / type defaults; SLA rule; first-response / resolution due (working hours).
2. **on_update**: first stage + *Initial* handover (Awaiting Acceptance).
3. **Stage actions** (`services/stage.py`): accept → assign (Queued) → start (In Progress) ⇄ hold
   → complete → transfer (new stage + handover) / send back (Returned + rework stage) /
   request confirmation. Department edits before acceptance reassign; afterwards require transfer.
4. **Waits** (`services/waits.py`): approvals / clarifications pause the current stage (Timer
   Event + Delay Log naming the responsible party) and resume it when answered / decided.
5. **Confirmation**: requester confirms (rating 1–5) → Resolved. **Closure guard** blocks
   resolution while mandatory items are open unless a Closure Exception is approved.
6. **Reopen**: Reopen Log + new Rework stage.

## 4. Working-hours engine (`engine/working_hours.py`)

- Calendar = weekly windows, breaks (all days or a weekday), holidays, special working days,
  temporary overrides (later wins; closed allowed).
- `working_seconds(start, end, cal)` walks each day, intersects with the day's windows (breaks
  removed) and measures in **UTC** after localising naive (system-tz) timestamps, so DST
  transitions are correct. Before the first window counts from the window start; after the last
  window resumes next working day.
- `add_working_seconds(start, seconds, cal)` → deadlines; `0` = next working moment.
- `intervals.py`: merge / subtract / intersect; `union_working_*` counts overlaps once;
  `net_working_*` subtracts pauses; `pause_intervals` pairs events.
- Timestamps are never modified; every figure is derived.

**Specification examples vs calendar** (decision 2026-11-30: follow the calendar):

| Example | Spec | Calendar-correct |
|---|---|---|
| Mon 16:00 → Tue 11:00 | 4 h | 3 h |
| Fri 16:00 → Mon 11:00 | 4 h | 3 h |
| Mon 10:00 → Tue 15:00 | 12 h | 13 h (approval delay vs 4 h SLA: 9 h) |
| Mon 14:00 → Tue 11:00 | 4 h | 5 h |

## 5. Timing definitions (spec §5.3)

| Figure | From → to |
|---|---|
| Transfer (acceptance) wait | stage `transfer_initiated_on` → `accepted_on` |
| Queue wait | `accepted_on` → `work_started_on` |
| Execution | `work_started_on` → `work_completed_on`, minus excluded pauses |
| Excluded waits (paused) | union of Timer Event intervals whose reason is excluded by settings |
| Handover wait | `handover_initiated_on` → next department's acceptance |
| Total stage | initiated → handover accepted (or end) |
| Department delay | Σ max(0, measured − target) for acceptance, queue, processing |
| Requester confirmation | `sd_delivered_on` → `sd_confirmed_on` |
| Ticket resolution | registered → resolved, minus excluded waits (union across stages) |

Exclusion switches (Settings): requester clarification, approval, vendor / material. Manual
holds are always department time. Pauses are paired per source (reference document, or stage +
reason), so concurrent waits (clarification + approval) are each tracked and unioned.

## 6. Escalation engine (`services/escalation.py`)

`run()` (every 15 min): `timing.refresh_open_records()` → for each enabled rule, the trigger
yields hits (working-time conditions with offsets) → scope filters → optional automatic Delay
Log (department-controlled triggers) → notify if not sent within `repeat_every_hours` →
Escalation Log; approval / clarification reminder and escalation counters → `close_cleared_delays()`.

Triggers: Transfer Not Accepted, Accepted Not Started, Excessive Queue Waiting, Processing SLA
Breach, Activity Over Estimate, Handover Overdue, Approval / Clarification Due Soon & Overdue,
Repeated Returns, Resolution Due Soon & Overdue, No Recent Update.

## 7. Reports and dashboards

`reports/common.py` provides filters, row-level scope (`allowed_departments`), hour formatting,
buckets and overlap-once totals. Each standard Script Report delegates to `reports/registry.py`.
Report JS (generated) adds filters and drill-down links. Number cards are "Custom" cards calling
`dashboard.py` (scoped, with a route to the underlying report). Charts are report charts.

## 8. Known limitations

- Helpdesk's own SLA supports one window per weekday and no breaks; our engine is authoritative.
- The bench runs `bench serve` (development server, existing setup); code pulls reload it
  briefly for both sites.
- Agent-UI Workflow prompts use simple browser prompts; the desk forms offer full pickers.
- Live "age" figures in registers are computed per row; very large open backlogs (thousands)
  make those reports slower (see TEST_REPORT.md load figures).
