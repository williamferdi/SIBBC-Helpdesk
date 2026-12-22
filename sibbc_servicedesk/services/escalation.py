"""Reminders, escalations and automatic delay identification (spec §5.4, §6.3, §7.5, §11).

Runs every 15 minutes. Each enabled Helpdesk Escalation Rule names a trigger; the trigger
finds records whose condition holds (in working time), the rule decides who is told, and a
Helpdesk Escalation Log entry makes the run idempotent (``repeat_every_hours`` controls
repeats). Department-controlled triggers can open an automatic Delay Log, closed again
automatically when the condition clears (e.g. the transfer is finally accepted).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import frappe
from frappe import _
from frappe.utils import cint, flt, format_datetime, get_datetime, now_datetime

from sibbc_servicedesk.engine.calendar_loader import due_after, minutes_between
from sibbc_servicedesk.services import notify, timing

STAGE = "Helpdesk Department Workflow Stage"


def _when(value) -> str:
	"""Due dates in messages: 08-12-2026 10:50, not the raw database value."""
	return format_datetime(value, "dd-MM-yyyy HH:mm") if value else ""
SOURCE_PREFIX = "Escalation: "


@dataclass
class Hit:
	doctype: str
	name: str
	ticket: str | None
	department: str | None
	assignees: list = field(default_factory=list)
	approver: str | None = None
	requester: str | None = None
	delay_start: datetime | None = None
	responsibility: str = "Service Department"
	responsible_employee: str | None = None
	summary: str = ""


# ------------------------------------------------------------------ helpers


def _after(moment, hours, department=None) -> datetime:
	return due_after(moment, flt(hours), department=department) if flt(hours) else get_datetime(moment)


def _ticket_assignees(ticket: str) -> list[str]:
	return frappe.parse_json(frappe.db.get_value("HD Ticket", ticket, "_assign") or "[]") or []


def _stage_hit(s, **kw) -> Hit:
	return Hit(STAGE, s.name, s.ticket, s.department, assignees=[s.assigned_employee] if s.assigned_employee else _ticket_assignees(s.ticket), **kw)


def _stages(statuses, extra=None):
	filters = {"status": ["in", list(statuses)]}
	filters.update(extra or {})
	return [frappe.get_doc(STAGE, n) for n in frappe.get_all(STAGE, filters, pluck="name")]


# ------------------------------------------------------------------ triggers


def t_transfer_not_accepted(rule, now):
	for s in _stages(("Transfer Initiated", "Awaiting Acceptance"), {"acceptance_due": ["is", "set"]}):
		if now >= _after(s.acceptance_due, rule.offset_hours, s.department):
			yield _stage_hit(s, delay_start=get_datetime(s.acceptance_due), responsibility="Department Coordinator",
			                 responsible_employee=s.coordinator,
			                 summary=_("{0} has not accepted ticket #{1} (due {2})").format(s.department, s.ticket, _when(s.acceptance_due)))


def t_accepted_not_started(rule, now):
	for s in _stages(("Accepted", "Queued"), {"accepted_on": ["is", "set"]}):
		start = _after(s.accepted_on, rule.offset_hours, s.department)
		if now >= start and flt(rule.offset_hours):
			yield _stage_hit(s, delay_start=start, responsibility="Assigned Employee" if s.assigned_employee else "Department Coordinator",
			                 responsible_employee=s.assigned_employee or s.coordinator,
			                 summary=_("Ticket #{0} accepted by {1} but work has not started").format(s.ticket, s.department))


def t_excessive_queue(rule, now):
	for s in _stages(("Accepted", "Queued"), {"accepted_on": ["is", "set"], "queue_target_hours": [">", 0]}):
		due = _after(s.accepted_on, s.queue_target_hours, s.department)
		if now >= _after(due, rule.offset_hours, s.department):
			yield _stage_hit(s, delay_start=due, responsibility="Department Coordinator", responsible_employee=s.coordinator,
			                 summary=_("Ticket #{0} has waited in the {1} queue beyond {2} h").format(s.ticket, s.department, s.queue_target_hours))


def t_processing_breach(rule, now):
	for s in _stages(("In Progress", "On Hold"), {"processing_target_hours": [">", 0], "work_started_on": ["is", "set"]}):
		timing.recompute_stage(s)
		target = flt(s.processing_target_hours) + flt(rule.offset_hours)
		if flt(s.execution_minutes) >= target * 60:
			start = _after(s.work_started_on, flt(s.processing_target_hours) + flt(s.paused_minutes) / 60, s.department)
			yield _stage_hit(s, delay_start=start, responsibility="Assigned Employee", responsible_employee=s.assigned_employee,
			                 summary=_("{0} processing of ticket #{1} exceeds {2} working hours").format(s.department, s.ticket, s.processing_target_hours))


def t_activity_over_estimate(rule, now):
	for name in frappe.get_all("Helpdesk Activity Log", {"status": ["in", ["In Progress", "On Hold"]], "estimated_hours": [">", 0]}, pluck="name"):
		a = frappe.get_doc("Helpdesk Activity Log", name)
		timing.recompute_activity(a)
		if flt(a.working_minutes) >= (flt(a.estimated_hours) + flt(rule.offset_hours)) * 60:
			start = _after(a.start_on, flt(a.estimated_hours) + flt(a.paused_minutes) / 60, a.department)
			yield Hit("Helpdesk Activity Log", a.name, a.ticket, a.department, assignees=[a.assigned_employee] if a.assigned_employee else [],
			          delay_start=start, responsibility="Assigned Employee", responsible_employee=a.assigned_employee,
			          summary=_("Activity {0} on ticket #{1} exceeds its {2} h estimate").format(a.name, a.ticket, a.estimated_hours))


def t_handover_overdue(rule, now):
	for s in _stages(("Completed",), {"handover_initiated_on": ["is", "not set"], "work_completed_on": ["is", "set"]}):
		ticket = frappe.db.get_value("HD Ticket", s.ticket, ["sd_current_stage", "status", "status_category"], as_dict=True)
		if not ticket or ticket.sd_current_stage != s.name or ticket.status_category == "Resolved" or ticket.status == "Awaiting Confirmation":
			continue
		start = _after(s.work_completed_on, rule.offset_hours, s.department)
		if now >= start:
			yield _stage_hit(s, delay_start=start, responsibility="Service Department", responsible_employee=s.assigned_employee,
			                 summary=_("{0} completed ticket #{1} but has not handed it over or asked for confirmation").format(s.department, s.ticket))


def _approval_hits(now, soon: bool, offset):
	for a in frappe.get_all("Helpdesk Approval Log", {"status": "Pending", "due_on": ["is", "set"]},
	                        ["name", "ticket", "due_on", "approver", "approver_department", "requesting_department", "requesting_employee"]):
		due = get_datetime(a.due_on)
		if soon:
			fire = now < due and minutes_between(now, due) <= flt(offset) * 60
		else:
			fire = now >= _after(due, offset)
		if fire:
			yield Hit("Helpdesk Approval Log", a.name, a.ticket, a.approver_department or a.requesting_department,
			          assignees=[a.requesting_employee], approver=a.approver, delay_start=due, responsibility="Approver",
			          responsible_employee=a.approver,
			          summary=_("Approval {0} for ticket #{1} is {2} (due {3})").format(a.name, a.ticket, _("due soon") if soon else _("overdue"), _when(a.due_on)))


def t_approval_due_soon(rule, now):
	yield from _approval_hits(now, True, rule.offset_hours)


def t_approval_overdue(rule, now):
	yield from _approval_hits(now, False, rule.offset_hours)


def _clarification_hits(now, soon: bool, offset):
	for c in frappe.get_all("Helpdesk Clarification Log", {"status": "Pending", "due_on": ["is", "set"]},
	                        ["name", "ticket", "due_on", "department", "requested_by", "requested_from"]):
		due = get_datetime(c.due_on)
		fire = (now < due and minutes_between(now, due, department=c.department) <= flt(offset) * 60) if soon else (
			now >= _after(due, offset, c.department)
		)
		if fire:
			yield Hit("Helpdesk Clarification Log", c.name, c.ticket, c.department, assignees=[c.requested_by],
			          requester=c.requested_from, delay_start=due, responsibility="Requester",
			          summary=_("Clarification {0} on ticket #{1} is {2} (due {3})").format(c.name, c.ticket, _("due soon") if soon else _("overdue"), _when(c.due_on)))


def t_clarification_due_soon(rule, now):
	yield from _clarification_hits(now, True, rule.offset_hours)


def t_clarification_overdue(rule, now):
	yield from _clarification_hits(now, False, rule.offset_hours)


def _open_tickets(fields):
	return frappe.get_all("HD Ticket", {"status_category": ["!=", "Resolved"]}, ["name", "priority", "sd_service_department", "raised_by", *fields])


def t_repeated_returns(rule, now):
	threshold = cint(frappe.db.get_single_value("Helpdesk Service Desk Settings", "rework_alert_count")) or 2
	for t in _open_tickets(["sd_rework_count", "sd_transfer_count"]):
		if cint(t.sd_rework_count) >= threshold:
			yield Hit("HD Ticket", t.name, t.name, t.sd_service_department, assignees=_ticket_assignees(t.name),
			          summary=_("Ticket #{0} has been returned / reworked {1} times").format(t.name, t.sd_rework_count))


def _resolution_hits(now, soon: bool, offset):
	for t in _open_tickets(["sd_resolution_due"]):
		if not t.sd_resolution_due:
			continue
		due = get_datetime(t.sd_resolution_due)
		fire = (now < due and minutes_between(now, due, department=t.sd_service_department) <= flt(offset) * 60) if soon else (
			now >= _after(due, offset, t.sd_service_department)
		)
		if fire:
			yield Hit("HD Ticket", t.name, t.name, t.sd_service_department, assignees=_ticket_assignees(t.name),
			          summary=_("Ticket #{0} resolution is {1} (due {2})").format(t.name, _("due soon") if soon else _("overdue"), _when(t.sd_resolution_due)))


def t_resolution_due_soon(rule, now):
	yield from _resolution_hits(now, True, rule.offset_hours)


def t_resolution_overdue(rule, now):
	yield from _resolution_hits(now, False, rule.offset_hours)


def t_no_recent_update(rule, now):
	hours = flt(rule.offset_hours) or flt(frappe.db.get_single_value("Helpdesk Service Desk Settings", "no_update_alert_hours")) or 16
	for t in _open_tickets(["modified"]):
		if minutes_between(t.modified, now, department=t.sd_service_department) >= hours * 60:
			yield Hit("HD Ticket", t.name, t.name, t.sd_service_department, assignees=_ticket_assignees(t.name),
			          summary=_("Ticket #{0} has had no update for {1} working hours").format(t.name, hours))


TRIGGERS = {
	"Transfer Not Accepted": t_transfer_not_accepted,
	"Accepted Not Started": t_accepted_not_started,
	"Excessive Queue Waiting": t_excessive_queue,
	"Processing SLA Breach": t_processing_breach,
	"Activity Over Estimate": t_activity_over_estimate,
	"Handover Overdue": t_handover_overdue,
	"Approval Due Soon": t_approval_due_soon,
	"Approval Overdue": t_approval_overdue,
	"Clarification Due Soon": t_clarification_due_soon,
	"Clarification Overdue": t_clarification_overdue,
	"Repeated Returns": t_repeated_returns,
	"Resolution Due Soon": t_resolution_due_soon,
	"Resolution Overdue": t_resolution_overdue,
	"No Recent Update": t_no_recent_update,
}
DELAY_TRIGGERS = {
	"Transfer Not Accepted", "Accepted Not Started", "Excessive Queue Waiting",
	"Processing SLA Breach", "Activity Over Estimate", "Handover Overdue",
}
DELAY_CATEGORY = {
	"Transfer Not Accepted": "Manpower shortage",
	"Accepted Not Started": "Manpower shortage",
	"Excessive Queue Waiting": "Manpower shortage",
	"Processing SLA Breach": "Technical complexity",
	"Activity Over Estimate": "Technical complexity",
	"Handover Overdue": "Other",
}


# ------------------------------------------------------------------ engine


def run():
	"""Scheduler entry point (every 15 minutes)."""
	timing.refresh_open_records()
	if not cint(frappe.db.get_single_value("Helpdesk Service Desk Settings", "escalation_enabled")):
		return
	now = now_datetime()
	for rule in frappe.get_all("Helpdesk Escalation Rule", {"enabled": 1}, "*"):
		fn = TRIGGERS.get(rule.trigger)
		if not fn:
			continue
		try:
			for hit in fn(rule, now):
				if not _applies(rule, hit):
					continue
				if rule.create_delay_log and rule.trigger in DELAY_TRIGGERS:
					open_delay(rule, hit)
				if _due_again(rule, hit, now):
					fire(rule, hit, now)
		except Exception:
			frappe.log_error(title=f"Service Desk escalation rule failed: {rule.name}")
	close_cleared_delays()


def _applies(rule, hit: Hit) -> bool:
	if rule.department and hit.department != rule.department:
		return False
	if rule.priority and hit.ticket and frappe.db.get_value("HD Ticket", hit.ticket, "priority") != rule.priority:
		return False
	return True


def _due_again(rule, hit: Hit, now) -> bool:
	last = frappe.get_all(
		"Helpdesk Escalation Log",
		{"rule": rule.name, "reference_doctype": hit.doctype, "reference_name": hit.name},
		["sent_on"], order_by="sent_on desc", limit=1,
	)
	if not last:
		return True
	if not flt(rule.repeat_every_hours):
		return False
	return minutes_between(last[0].sent_on, now, department=hit.department) >= flt(rule.repeat_every_hours) * 60


def recipients(rule, hit: Hit) -> tuple[list[str], list[str]]:
	"""(system users, plain e-mail addresses)."""
	users: list[str] = []
	emails: list[str] = []
	dept = frappe.get_cached_doc("Helpdesk Department", hit.department) if hit.department and frappe.db.exists("Helpdesk Department", hit.department) else None
	if rule.notify_assignee:
		users += hit.assignees
	if rule.notify_coordinator and dept:
		users += dept.users_with_role("Coordinator")
	if rule.notify_head and dept:
		users += dept.users_with_role("Head")
	if rule.notify_management:
		users += frappe.get_all("Has Role", {"role": "Management Viewer", "parenttype": "User"}, pluck="parent")
	if rule.notify_approver and hit.approver:
		users.append(hit.approver)
	if rule.notify_requester and hit.requester:
		if frappe.db.exists("User", hit.requester):
			users.append(hit.requester)
		else:
			emails.append(hit.requester)
	users = [u for u in dict.fromkeys(users) if u and u not in ("Administrator", "Guest")]
	return users, emails


def fire(rule, hit: Hit, now):
	level = cint(rule.escalation_level)
	users, emails = recipients(rule, hit)
	prefix = _("Reminder") if level == 0 else _("Escalation L{0}").format(level)
	subject = f"[{prefix}] {hit.summary}"
	message = "<br>".join(filter(None, [hit.summary, rule.message]))
	doc = frappe.get_doc(hit.doctype, hit.name)
	sent = notify.send(users, subject, message, doc=doc)
	if emails:
		try:
			frappe.sendmail(recipients=emails, subject=notify.mail_subject(subject, hit.ticket),
			                message=notify.ticket_banner_html(hit.ticket) + message,
			                reference_doctype=hit.doctype, reference_name=hit.name)
		except Exception:
			frappe.log_error(title="Service Desk: escalation e-mail failed")
	log = frappe.get_doc(
		{
			"doctype": "Helpdesk Escalation Log",
			"rule": rule.name,
			"trigger": rule.trigger,
			"escalation_level": level,
			"ticket": hit.ticket,
			"reference_doctype": hit.doctype,
			"reference_name": hit.name,
			"sent_on": now,
			"notified_users": ", ".join(sent + emails) or _("(no recipients configured)"),
			"message": hit.summary,
		}
	)
	log.flags.ignore_permissions = True
	log.insert()
	if hit.doctype in ("Helpdesk Approval Log", "Helpdesk Clarification Log"):
		if level == 0:
			frappe.db.set_value(hit.doctype, hit.name, {"reminder_count": cint(doc.reminder_count) + 1, "last_reminder_on": now}, update_modified=False)
		else:
			frappe.db.set_value(hit.doctype, hit.name, {"escalation_level": max(cint(doc.escalation_level), level), "last_escalated_on": now}, update_modified=False)


def open_delay(rule, hit: Hit):
	source = SOURCE_PREFIX + rule.trigger
	if frappe.db.exists("Helpdesk Delay Log", {"source_rule": source, "reference_doctype": hit.doctype, "reference_name": hit.name}):
		return
	stage = hit.name if hit.doctype == STAGE else (frappe.db.get_value(hit.doctype, hit.name, "stage") if hit.doctype == "Helpdesk Activity Log" else None)
	delay = frappe.get_doc(
		{
			"doctype": "Helpdesk Delay Log",
			"ticket": hit.ticket,
			"stage": stage,
			"activity": hit.name if hit.doctype == "Helpdesk Activity Log" else None,
			"department": hit.department,
			"delay_category": DELAY_CATEGORY.get(rule.trigger, "Other"),
			"responsibility": hit.responsibility,
			"dependency_type": "Internal",
			"responsible_employee": hit.responsible_employee,
			"start_on": hit.delay_start or now_datetime(),
			"source": "Automatic",
			"source_rule": source,
			"reference_doctype": hit.doctype,
			"reference_name": hit.name,
			"remarks": hit.summary,
		}
	)
	delay.flags.ignore_permissions = True
	delay.flags.sd_service = True
	delay.insert()


def _cleared_at(trigger: str, doctype: str, name: str):
	"""When the delaying condition ended, or None while it still holds."""
	if doctype == STAGE:
		s = frappe.db.get_value(STAGE, name, ["status", "accepted_on", "work_started_on", "work_completed_on",
		                                      "handover_initiated_on", "ended_on", "ticket"], as_dict=True)
		if not s:
			return now_datetime()
		ended = s.ended_on if s.status in ("Returned", "Cancelled") else None
		if trigger == "Transfer Not Accepted":
			return s.accepted_on or ended
		if trigger in ("Accepted Not Started", "Excessive Queue Waiting"):
			return s.work_started_on or ended
		if trigger == "Processing SLA Breach":
			return s.work_completed_on or ended
		if trigger == "Handover Overdue":
			delivered = frappe.db.get_value("HD Ticket", s.ticket, "sd_delivered_on")
			return s.handover_initiated_on or delivered or ended
	if doctype == "Helpdesk Activity Log":
		a = frappe.db.get_value(doctype, name, ["status", "end_on"], as_dict=True)
		return (a.end_on or now_datetime()) if (not a or a.status in ("Completed", "Cancelled")) else None
	return None


def close_cleared_delays():
	for d in frappe.get_all(
		"Helpdesk Delay Log",
		{"status": "Open", "source": "Automatic", "source_rule": ["like", SOURCE_PREFIX + "%"]},
		["name", "source_rule", "reference_doctype", "reference_name"],
	):
		cleared = _cleared_at(d.source_rule[len(SOURCE_PREFIX):], d.reference_doctype, d.reference_name)
		if not cleared:
			continue
		delay = frappe.get_doc("Helpdesk Delay Log", d.name)
		delay.end_on = max(get_datetime(cleared), get_datetime(delay.start_on))
		delay.flags.ignore_permissions = True
		delay.flags.sd_service = True
		delay.save()
