# User guide

## Requesters (employees)

Sign in at **https://erp.sibbc.org/helpdesk** (or reply to Helpdesk e-mails once e-mail is set up).

1. **New ticket** — choose the **Service Category** ("What do you need help with?"), optional
   date you need it by, subject and description, attachments. You get a ticket number that never
   changes, even when several departments work on it.
2. **Questions from the team** — a message "We need more information to continue (ref. CLR-…)"
   appears on your ticket. **Reply on the ticket**; your answer is recorded automatically and the
   team continues. The ticket shows *Awaiting Your Response* until you reply.
3. **Completion** — when the work is delivered the ticket shows *Please Confirm Completion*.
   Click **Confirm completion**, rate the service 1–5 and add a comment. If something is wrong,
   reply instead — the ticket goes back to the team.
4. A resolved ticket can be reopened by replying; the reason is recorded.

## Agents (department staff)

Work tickets in **Helpdesk** (`/helpdesk`). On a ticket, the **Workflow** button shows only what
you may do right now:

| Action | Meaning |
|---|---|
| Start work | Begin the department's work (also happens when you start the first activity) |
| Put on hold / Resume work | Your own hold (counts as department time; record why) |
| Complete stage | Department work finished (all activities must be complete) |
| Ask requester for clarification | Opens a clarification form; the question is posted to the requester |
| Request approval | Opens an approval request (approver needs the Approver role) |
| Add activity / Record a delay | Log individual pieces of work / a delay with its cause |
| Open stage record | The department stage with all timestamps and working-hour figures |

While a clarification or approval is pending, the stage is **On Hold** automatically and resumes
when it is answered / decided — you cannot resume it by hand.

**Activities** (desk form *Helpdesk Activity Log*): Start, Put on hold, Resume, Complete, Cancel
(with reason). Set an estimate to be warned when work runs over.

## Department coordinators and heads

Additional Workflow actions:

| Action | When |
|---|---|
| Accept for <department> | A ticket or transfer arrives (the acceptance clock is running) |
| Assign employee | Choose who does the work (also accepts if not yet accepted) |
| Transfer to department | After the stage is completed — the same ticket moves on (e.g. Media → Printing) |
| Return / reject | Send an incoming transfer back (rejected) or return work for rework — reason required |
| Ask requester to confirm | Final handover: the requester confirms and rates |

Correcting the department *before* acceptance just reassigns the ticket; after acceptance a
recorded **transfer** is required. Desk users can do all of this on the stage form
(*Workflow* buttons, with proper pickers) at `/app/helpdesk-department-workflow-stage`.

You receive notifications for new tickets, transfers awaiting acceptance, reminders and
escalations (bell icon, and e-mail per your Notification Settings).

## Approvers

Workspace **Service Desk Approvals** shows *My Pending Approvals* / *My Overdue Approvals*.
Open the approval → **Decide**: **Approve**, **Reject** (reason required) or **Return for
Clarification** (what is unclear). Only the named approver can decide. The requesting side can
**Resubmit** (a new linked record; history is kept), **Withdraw** or **Reassign** a request.
You get a reminder before the due time and escalations if it becomes overdue.

## Management

Workspace **Service Desk** — 18 headline figures (tickets, overdue, waiting for requester /
approval, transfers, backlog, average working-hour times, SLA %, reopened %, satisfaction),
charts, and all 42 reports grouped by theme. **Every number is clickable** and opens the report
with the underlying tickets/records; summary report rows link to their detail reports.
Workspace **Service Desk Operations** — today's work (new, unassigned, due, overdue, pending
approvals / clarifications / handovers, waiting materials, awaiting confirmation).

Department heads see the same pages limited to their own departments.

All durations are **working hours** (Mon–Fri 09:00–17:00 excluding holidays). Waiting for the
requester, approvers and vendors is shown separately and is not counted against departments
(per the pause settings).
