# Administrator guide

Desk: **https://erp.sibbc.org/app** → workspaces *Service Desk*, *Service Desk Operations*,
*Service Desk Approvals*. Helpdesk agent / portal UI: **https://erp.sibbc.org/helpdesk**.

## 1. Go-live checklist

1. **Departments** — for each of IT, Civil, Maintenance, Printing, Media, Payments open
   *Helpdesk Department* and set the **Department Head**, **Primary Coordinator** and **Members**
   (role in department: Agent / Coordinator / Head / Approver). Add requesting departments
   (non-service) the same way, without "Service Department".
2. **Helpdesk teams** — add the department's agents to the *HD Team* of the same name (Helpdesk →
   Teams). Agents also need an *HD Agent* record (Helpdesk → Agents) and the **Agent** role.
   An empty team keeps its auto-assignment rule switched off; it switches on when members exist.
3. **User roles**
   | Role | Give to |
   |---|---|
   | Helpdesk Administrator | Service Desk administrators |
   | Management Viewer | Management (organisation-wide dashboards and reports) |
   | Department Head / Department Coordinator | Heads / coordinators (plus membership in their department) |
   | Agent (Helpdesk) | Everyone who works tickets |
   | Approver | Everyone who decides approvals (required to be chosen as approver) |
   | Helpdesk Finance | People allowed to see approval amounts |
4. **Employees (requesters)** — create a *Helpdesk Employee Profile* per employee: Employee ID,
   user (portal login), department. Saving a profile gives the user Helpdesk's **HD Customer**
   portal role, so they can raise, follow and answer their tickets.
5. **E-mail** — configure the support mailbox as an *Email Account* (incoming = tickets by e-mail,
   outgoing = notifications, clarification questions, reminders). Until then, questions are
   visible in the portal thread and in-app notifications only.
6. **Remove sample data** — Helpdesk's "Welcome to Helpdesk" ticket (0001) counts in dashboards.
7. **Targets** — confirm SLA hours (§4) and escalation rules (§5) with management; the seeded
   values are placeholders.

## 2. Working calendar (spec §3)

*Helpdesk Working Calendar* → **SIBBC Standard** (default): Mon–Fri 09:00–17:00, Asia/Kolkata.

- **Breaks** — add a row (e.g. 13:00–13:30, All Days) to deduct lunch. *Open decision in the
  specification: no lunch deduction is configured.*
- **Holidays** — one row per date. **Special working days** — hours on a normally closed day.
  **Temporary changes** — date ranges with different hours, or closed.
- A department can use its own calendar (field *Working Calendar* on the department).
- Saving the default calendar also updates Helpdesk's own SLA ("Standard") days, hours and
  holiday list (*SIBBC Service Desk Holidays*) so its agent-UI due badges agree.
  Helpdesk supports one window per day and no breaks; the Service Desk engine is authoritative.

## 3. Service categories and routing

*Helpdesk Service Category*: category (or subcategory via *Parent Category*), **Service
Department**, default priority, Helpdesk ticket type, **Default Department Route** (e.g. Media →
Printing) and **Requires Approval** (closure is blocked until an approval is Approved).
Requesters pick the category in the portal; the ticket is routed to the department's team.

## 4. SLA rules (spec §11)

*Helpdesk SLA Rule*: match on priority / service department / category (empty = any; the most
specific enabled rule wins). Targets in **working hours**: first response, resolution,
department acceptance, department processing (0 = department default), approval decision,
requester clarification response, final handover. Department defaults (acceptance 4 h, queue
8 h, processing 16 h, handover 4 h) are on the department. Seeded priority rules:

| Priority | First response | Resolution |
|---|---|---|
| Urgent | 1 h | 8 h |
| High | 2 h | 16 h |
| Medium (fallback) | 4 h | 24 h |
| Low | 8 h | 40 h |

Approval 4 h, clarification 8 h, final handover 8 h for all. Resolution SLA is judged on
**net** working time (paused waits excluded per §6).

## 5. Escalation rules (spec §5.4, §6.3, §7.5, §11)

*Helpdesk Escalation Rule*: trigger, offset (working hours), repeat interval, level (0 =
reminder, 1–3), who is notified (assignee, coordinator, head, management, approver, requester),
optional department / priority filter, and **Record an automatic Delay Log** (closes itself when
the condition clears). 20 rules are seeded; edit or disable freely. The engine runs every 15
minutes (*Settings → Escalations Enabled* switches it off globally). History: *Helpdesk
Escalation Log*.

## 6. Service Desk Settings

- **Pause department SLA while waiting for requester / approval / vendor** — waiting time is
  always recorded (Timer Events, Delay Logs); these switches decide whether it is *excluded*
  from department execution time and ticket resolution time. Manual holds are never excluded.
- Reminder lead time, "no update" threshold, repeated return/rework threshold.
- Performance targets (SLA 95 %, first response 95 %, reopened < 5 %, satisfaction 4.5/5).

## 7. Permissions (spec §16)

- **Records** (stages, handovers, activities, delays, approvals, clarifications, logs): staff see
  their departments' records, records assigned to / raised by / awaiting them, and every record of
  a ticket their department handled. Management Viewer, Helpdesk Administrator and System
  Manager see everything. Approvers see the approvals addressed to them.
- **Tickets**: Helpdesk restricts agents to their teams' tickets and tickets assigned to them
  ("Restrict tickets by agent group" in Helpdesk admin settings must stay **on**; with it off,
  everyone with the Agent role sees every ticket). Requesters see their own tickets.
  Helpdesk exempts only the built-in Administrator account, so whoever triages must be in the
  **Service Desk Admin** team (Ignore restrictions ticked): it sees all tickets, including
  e-mail tickets that have no team yet. Put every other agent in their department's team.
- **Reports and dashboards** apply the same department scope.
- **Field level**: the approval *Amount* is visible only to Helpdesk Finance, Approver,
  Helpdesk Administrator and System Manager.
- **Actions** are checked on the server (who may accept, assign, transfer, approve, ...), and
  workflow-maintained fields (status, timestamps, minutes) cannot be edited by anyone.

## 8. Closure exceptions

A ticket cannot be resolved while mandatory stages, pending approvals / handovers /
clarifications or running activities exist. If closure is justified anyway, an agent creates a
*Helpdesk Closure Exception*; a Helpdesk Administrator, System Manager or the department head
approves it (never the requester of the exception).

## 9. Demo walkthrough data

The final acceptance scenario can be loaded as clearly labelled demo data (users without
passwords; ticket subject starts with "DEMO - "):

```bash
bench --site erp.sibbc.org execute sibbc_servicedesk.demo.load_demo
bench --site erp.sibbc.org execute sibbc_servicedesk.demo.remove_demo
```
