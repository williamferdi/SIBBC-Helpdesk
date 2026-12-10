"""Whitelisted endpoints. Every method re-checks permissions server-side."""

from __future__ import annotations

import frappe
from frappe import _

from helpdesk.utils import is_agent


@frappe.whitelist()
def portal_service_categories() -> list[dict]:
	"""Options for the Service Category picker on Helpdesk's ticket form (portal and agent)."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Please sign in"), frappe.PermissionError)
	rows = frappe.get_all(
		"Helpdesk Service Category",
		filters={"disabled": 0, "is_group": 0},
		fields=["name", "parent_category"],
		order_by="parent_category asc, name asc",
		ignore_permissions=True,  # category names are public to signed-in requesters
	)
	return [
		{"label": f"{r.parent_category} › {r.name}" if r.parent_category else r.name, "value": r.name}
		for r in rows
	]


@frappe.whitelist()
def reopen_ticket(ticket: str, reason: str) -> str:
	"""Reopen a resolved/closed ticket with a mandatory reason (recorded in the Reopen Log)."""
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("A reason is required to reopen a ticket"))
	doc = frappe.get_doc("HD Ticket", ticket)
	if not is_agent():
		frappe.throw(_("Only agents can reopen tickets this way"), frappe.PermissionError)
	doc.check_permission("write")
	if doc.status_category != "Resolved":
		frappe.throw(_("Ticket {0} is not resolved or closed").format(ticket))
	doc.sd_reopen_reason = reason
	doc.status = doc.ticket_reopen_status or "Open"
	doc.save()
	return doc.status


@frappe.whitelist()
def service_departments() -> list[str]:
	if frappe.session.user == "Guest":
		frappe.throw(_("Please sign in"), frappe.PermissionError)
	return frappe.get_all(
		"Helpdesk Department",
		filters={"is_service_department": 1, "disabled": 0},
		pluck="name",
		order_by="name asc",
		ignore_permissions=True,
	)


@frappe.whitelist()
def workflow_actions(ticket: str) -> list[dict]:
	"""Actions the session user may take on the ticket (drives the agent UI dropdown): approval
	decisions addressed to them first, then stage actions."""
	from sibbc_servicedesk.services import approval, stage

	frappe.get_doc("HD Ticket", ticket).check_permission("read")
	return approval.actions_for(ticket) + stage.available_actions(ticket)


@frappe.whitelist()
def workflow_do(ticket: str, action: str, **kwargs) -> str:
	"""Run an approval decision or a stage action on the ticket (each action re-checks authority)."""
	from sibbc_servicedesk.services import approval, stage

	frappe.get_doc("HD Ticket", ticket).check_permission("read")
	if action in approval.TICKET_DECISIONS:
		# decide() itself checks that the session user is the assigned approver
		return approval.decide_on_ticket(ticket, kwargs.get("approval"), action, kwargs.get("remarks")).name
	allowed = {"accept", "assign", "start", "hold", "resume", "complete", "transfer", "send_back", "request_confirmation"}
	if action not in allowed:
		frappe.throw(_("Unknown action {0}").format(action))
	if action == "hold" and kwargs.get("reason") not in (None, "", "Manual Hold", "Vendor / Material", "Other"):
		frappe.throw(_("Clarification and approval holds are created from those records"))
	params = {k: kwargs.get(k) for k in ("assign_to", "user", "reason", "remarks", "delay_category", "to_department", "stage_type")}
	result = stage.perform(ticket, action, **params)
	return getattr(result, "name", None) or ticket


@frappe.whitelist()
def confirm_completion(ticket: str, rating: int | None = None, comment: str | None = None) -> str:
	"""Requester confirms the delivered service (portal button) with a 1-5 rating; resolves the ticket."""
	from sibbc_servicedesk.services import stage

	return stage.confirm_completion(ticket, rating, comment).status


@frappe.whitelist()
def request_closure_exception(ticket: str, reason: str) -> str:
	if not is_agent():
		frappe.throw(_("Only agents can request a closure exception"), frappe.PermissionError)
	frappe.get_doc("HD Ticket", ticket).check_permission("read")
	doc = frappe.get_doc({"doctype": "Helpdesk Closure Exception", "ticket": ticket, "reason": reason})
	doc.insert()
	return doc.name


@frappe.whitelist()
def ticket_requests(ticket: str) -> dict:
	"""Approval and clarification history of a ticket for the agent ticket screen (read-only).
	Anyone who can read the ticket sees its requests; approval amounts stay restricted (permlevel 1)."""
	from frappe.utils import format_datetime, get_fullname, strip_html

	from sibbc_servicedesk.reports.common import can_see_amounts, hours, live_hours

	frappe.get_doc("HD Ticket", ticket).check_permission("read")
	show_amount = can_see_amounts()

	def when(value):
		return format_datetime(value, "dd-MM-yyyy HH:mm") if value else ""

	def who(user):
		return get_fullname(user) if user else ""

	def text(value):
		return strip_html(value or "").strip()

	approvals = []
	for a in frappe.get_all(
		"Helpdesk Approval Log",
		{"ticket": ticket},
		[
			"name", "status", "approval_type", "approval_level", "requesting_employee", "requesting_department",
			"approver", "request_details", "amount", "requested_on", "due_on", "decided_on", "sla_state",
			"approver_remarks", "pending_minutes", "resubmission_count", "previous_approval", "cancel_reason",
		],
		order_by="requested_on asc, creation asc",
		ignore_permissions=True,
	):
		pending = a.status == "Pending"
		approvals.append({
			"name": a.name,
			"status": a.status,
			"type": a.approval_type,
			"level": a.approval_level,
			"requested_by": who(a.requesting_employee),
			"department": a.requesting_department,
			"approver": who(a.approver),
			"details": text(a.request_details),
			"amount": a.amount if show_amount and a.amount else None,
			"requested_on": when(a.requested_on),
			"due_on": when(a.due_on),
			"decided_on": when(a.decided_on),
			"waiting_hours": live_hours(a.requested_on) if pending else hours(a.pending_minutes),
			"sla_state": a.sla_state or "",
			"remarks": text(a.approver_remarks or a.cancel_reason),
			"resubmission_of": a.previous_approval or "",
			"pending": pending,
		})

	clarifications = []
	for c in frappe.get_all(
		"Helpdesk Clarification Log",
		{"ticket": ticket},
		[
			"name", "status", "clarification_category", "department", "requested_by", "requested_from",
			"requested_on", "description", "due_on", "response_on", "response", "response_minutes",
			"sla_state", "cancel_reason", "reminder_count",
		],
		order_by="requested_on asc, creation asc",
		ignore_permissions=True,
	):
		pending = c.status == "Pending"
		clarifications.append({
			"name": c.name,
			"status": c.status,
			"category": c.clarification_category,
			"department": c.department,
			"requested_by": who(c.requested_by),
			"requested_from": c.requested_from or "",
			"question": text(c.description),
			"requested_on": when(c.requested_on),
			"due_on": when(c.due_on),
			"response_on": when(c.response_on),
			"response": text(c.response or c.cancel_reason),
			"waiting_hours": live_hours(c.requested_on, department=c.department) if pending else hours(c.response_minutes),
			"sla_state": c.sla_state or "",
			"reminders": c.reminder_count or 0,
			"pending": pending,
		})

	if not is_agent():
		# Requester portal: what was asked and decided, without internal figures (amounts, SLA, timings).
		keep_apr = ("name", "status", "type", "details", "approver", "requested_on", "decided_on", "remarks", "resubmission_of", "pending")
		keep_clr = ("name", "status", "category", "requested_by", "question", "requested_on", "due_on", "response_on", "response", "pending")
		approvals = [{k: a[k] for k in keep_apr} for a in approvals]
		clarifications = [{k: c[k] for k in keep_clr} for c in clarifications]
		return {"approvals": approvals, "clarifications": clarifications, "show_amount": False, "requester_view": True}

	return {"approvals": approvals, "clarifications": clarifications, "show_amount": show_amount}


@frappe.whitelist()
def ticket_timeline(ticket: str) -> dict:
	"""Staff-only time analytics for the agent ticket screen (read-only, nothing is saved).

	Per department: the working time it has held the ticket (acceptance wait, queue, work, paused,
	completed-but-not-handed-on), live to now for the current stage. Handover wait is reported per
	stage but not added to the department totals, because it is the same period as the next
	department's acceptance wait. Plus a chronological list of every recorded event."""
	from frappe.utils import flt, format_datetime, get_datetime, get_fullname, now_datetime, strip_html

	from sibbc_servicedesk.engine.calendar_loader import minutes_between
	from sibbc_servicedesk.reports.common import hours
	from sibbc_servicedesk.services import timing

	doc = frappe.get_doc("HD Ticket", ticket)
	doc.check_permission("read")
	if not is_agent():
		frappe.throw(_("Only Service Desk staff can view the ticket timeline"), frappe.PermissionError)

	now = now_datetime()
	resolved = doc.status_category == "Resolved"

	def when(value):
		return format_datetime(value, "dd-MM-yyyy HH:mm") if value else ""

	def who(user):
		return (get_fullname(user) or user) if user else ""

	def text(value, limit=240):
		value = strip_html(value or "").strip()
		return value if len(value) <= limit else value[: limit - 1] + "…"

	# ------------------------------------------------------------ stages
	accepted_by = {
		h.to_stage: h.accepted_by
		for h in frappe.get_all(
			"Helpdesk Department Handover Log", {"ticket": ticket, "to_stage": ["is", "set"]},
			["to_stage", "accepted_by"], ignore_permissions=True,
		)
	}
	stages, departments, events = [], {}, []
	names = frappe.get_all(
		"Helpdesk Department Workflow Stage", {"ticket": ticket}, pluck="name",
		order_by="stage_number asc, creation asc", ignore_permissions=True,
	)
	for name in names:
		s = frappe.get_doc("Helpdesk Department Workflow Stage", name)
		timing.recompute_stage(s)  # in memory only: open stages are live to now
		current = s.name == doc.sd_current_stage
		start = s.transfer_initiated_on or s.received_on or s.creation
		# completed but not yet handed on: until the transfer, the confirmation request or resolution (else now)
		after = 0.0
		if s.work_completed_on:
			stop = s.handover_initiated_on
			if not stop and current:
				stop = doc.sd_delivered_on or ((doc.sd_resolved_on or doc.sd_closed_on) if resolved else None) or now
			if stop:
				after = minutes_between(s.work_completed_on, stop, department=s.department)
		held = flt(s.transfer_wait_minutes) + flt(s.queue_wait_minutes) + flt(s.execution_minutes) + flt(s.paused_minutes) + after
		# still accumulating time in this department right now
		running = current and not resolved and (
			s.status in timing.OPEN_STAGE
			or (s.status == "Completed" and not s.handover_initiated_on and not doc.sd_delivered_on)
		)
		row = {
			"name": s.name,
			"stage_number": s.stage_number,
			"department": s.department,
			"status": s.status,
			"assignee": who(s.assigned_employee),
			"received_on": when(start),
			"accepted_on": when(s.accepted_on),
			"started_on": when(s.work_started_on),
			"completed_on": when(s.work_completed_on),
			"handed_on": when(s.handover_initiated_on),
			"next_department": s.next_department or "",
			"acceptance_hours": hours(s.transfer_wait_minutes),
			"queue_hours": hours(s.queue_wait_minutes),
			"work_hours": hours(s.execution_minutes),
			"paused_hours": hours(s.paused_minutes),
			"after_hours": hours(after),
			"handover_hours": hours(s.handover_wait_minutes),
			"held_hours": hours(held),
			"delay_hours": hours(s.delay_minutes),
			"acceptance_target": flt(s.acceptance_target_hours),
			"queue_target": flt(s.queue_target_hours),
			"processing_target": flt(s.processing_target_hours),
			"acceptance_sla": s.acceptance_sla or "",
			"processing_sla": s.processing_sla or "",
			"is_current": current,
			"running": bool(running),
		}
		stages.append(row)

		d = departments.setdefault(s.department, {
			"department": s.department, "visits": 0, "acceptance_hours": 0.0, "queue_hours": 0.0, "work_hours": 0.0,
			"paused_hours": 0.0, "after_hours": 0.0, "held_hours": 0.0, "delay_hours": 0.0,
			"breached": 0, "is_current": False, "running": False,
		})
		d["visits"] += 1
		for key in ("acceptance_hours", "queue_hours", "work_hours", "paused_hours", "after_hours", "held_hours", "delay_hours"):
			d[key] = round(d[key] + row[key], 2)
		d["breached"] += (row["acceptance_sla"] == "Breached") + (row["processing_sla"] == "Breached")
		d["is_current"] = d["is_current"] or current
		d["running"] = d["running"] or row["running"]

		label = f"Stage {s.stage_number} · {s.department}"
		events.append((start, "stage", f"{label}: received, awaiting acceptance", "", s.department))
		if s.accepted_on:
			events.append((s.accepted_on, "stage", f"{label}: accepted", who(accepted_by.get(s.name)), s.department))
		if s.work_started_on:
			events.append((s.work_started_on, "stage", f"{label}: work started", who(s.assigned_employee), s.department))
		if s.work_completed_on:
			extra = f" ({text(s.completion_remarks, 120)})" if s.completion_remarks else ""
			events.append((s.work_completed_on, "done", f"{label}: stage completed{extra}", who(s.assigned_employee), s.department))
		if s.status == "Returned" and s.ended_on:
			events.append((s.ended_on, "warn", f"{label}: returned to {s.next_department or 'previous department'} ({text(s.handover_remarks, 120)})", "", s.department))
		elif s.status == "Cancelled" and s.ended_on:
			events.append((s.ended_on, "warn", f"{label}: cancelled ({text(s.handover_remarks, 120)})", "", s.department))
		elif s.handover_initiated_on and s.next_department:
			extra = f" ({text(s.handover_remarks, 120)})" if s.handover_remarks else ""
			events.append((s.handover_initiated_on, "stage", f"{label}: transferred to {s.next_department}{extra}", "", s.department))

	# A handover lasts until the next stage is accepted, i.e. it is that stage's acceptance wait. Using it
	# also ends the handover when the next stage was itself returned/cancelled without being accepted.
	for row, nxt in zip(stages, stages[1:]):
		if row["handed_on"]:
			row["handover_hours"] = nxt["acceptance_hours"]

	# ------------------------------------------------------------ holds (manual / vendor; clarification and approval pauses have their own events)
	stage_dept = {r["name"]: r["department"] for r in stages}
	for e in frappe.get_all(
		"Helpdesk Timer Event",
		{"ticket": ticket, "scope": "Stage", "reference_name": ["is", "not set"]},
		["event", "event_on", "reason", "stage", "recorded_by", "remarks"],
		order_by="event_on asc, creation asc", ignore_permissions=True,
	):
		dept = stage_dept.get(e.stage, "")
		if e.event == "Pause":
			msg = f"Put on hold ({e.reason})" + (f": {text(e.remarks, 120)}" if e.remarks else "")
			events.append((e.event_on, "hold", msg, who(e.recorded_by), dept))
		else:
			events.append((e.event_on, "stage", "Resumed work" + (f" ({text(e.remarks, 80)})" if e.remarks else ""), who(e.recorded_by), dept))

	# ------------------------------------------------------------ clarifications and approvals
	waiting_requester = 0.0
	for c in frappe.get_all(
		"Helpdesk Clarification Log", {"ticket": ticket},
		["name", "status", "clarification_category", "department", "requested_by", "requested_on", "description",
		 "response_on", "response_minutes", "cancel_reason"],
		order_by="requested_on asc", ignore_permissions=True,
	):
		pending = c.status == "Pending"
		minutes = minutes_between(c.requested_on, now, department=c.department) if pending and c.requested_on else flt(c.response_minutes)
		waiting_requester += minutes
		events.append((c.requested_on, "hold", f"Clarification {c.name} asked ({c.clarification_category or 'General'}): {text(c.description, 120)}", who(c.requested_by), c.department or ""))
		if c.response_on:
			verb = "cancelled" if c.status == "Cancelled" else "answered by the requester"
			events.append((c.response_on, "stage", f"Clarification {c.name} {verb}", "", c.department or ""))

	waiting_approver = 0.0
	for a in frappe.get_all(
		"Helpdesk Approval Log", {"ticket": ticket},
		["name", "status", "approval_type", "requesting_employee", "requesting_department", "approver",
		 "requested_on", "decided_on", "pending_minutes", "approver_remarks", "cancel_reason"],
		order_by="requested_on asc", ignore_permissions=True,
	):
		pending = a.status == "Pending"
		minutes = minutes_between(a.requested_on, now, department=a.requesting_department) if pending and a.requested_on else flt(a.pending_minutes)
		waiting_approver += minutes
		events.append((a.requested_on, "hold", f"Approval {a.name} requested ({a.approval_type or 'Approval'}) from {who(a.approver)}", who(a.requesting_employee), a.requesting_department or ""))
		if a.decided_on and not pending:
			remarks = text(a.approver_remarks or a.cancel_reason, 120)
			kind = "done" if a.status == "Approved" else "warn"
			actor = "" if a.status == "Cancelled" else who(a.approver)
			events.append((a.decided_on, kind, f"Approval {a.name} {a.status.lower()}" + (f": {remarks}" if remarks else ""), actor, a.requesting_department or ""))

	# ------------------------------------------------------------ ticket-level events
	def person(value):  # raised_by / reopened_by may be a plain e-mail address without a User
		return who(value) if value and frappe.db.exists("User", value) else (value or "")

	registered = doc.sd_registered_on or doc.creation
	events.append((registered, "start", "Ticket registered", person(doc.raised_by), ""))
	for r in frappe.get_all(
		"Helpdesk Ticket Reopen Log", {"ticket": ticket}, ["reopened_on", "reopened_by", "reason"],
		order_by="reopened_on asc", ignore_permissions=True,
	):
		events.append((r.reopened_on, "warn", f"Ticket reopened: {text(r.reason, 120)}", person(r.reopened_by), ""))
	if doc.sd_delivered_on:
		events.append((doc.sd_delivered_on, "stage", "Requester asked to confirm completion", "", ""))
	if doc.sd_confirmed_on:
		events.append((doc.sd_confirmed_on, "done", "Requester confirmed completion", "", ""))
	if doc.sd_resolved_on and doc.sd_resolved_on != doc.sd_confirmed_on:
		events.append((doc.sd_resolved_on, "done", "Ticket resolved", "", ""))
	if doc.sd_closed_on:
		events.append((doc.sd_closed_on, "done", "Ticket closed", "", ""))

	# chronological, with working hours since the previous event
	events = sorted((e for e in events if e[0]), key=lambda e: (get_datetime(e[0]), e[1] != "start"))
	timeline, previous = [], None
	for at, kind, message, actor, dept in events:
		at = get_datetime(at)
		timeline.append({
			"on": when(at), "kind": kind, "text": message, "by": actor, "department": dept,
			"gap_hours": hours(minutes_between(previous, at)) if previous else None,
		})
		previous = at

	end = (doc.sd_resolved_on or doc.sd_closed_on) if resolved else None
	if doc.sd_confirmed_on:
		confirm_minutes = flt(doc.sd_confirmation_minutes)
	elif doc.sd_delivered_on and not resolved:
		confirm_minutes = minutes_between(doc.sd_delivered_on, now)
	else:
		confirm_minutes = 0.0
	cur = next((r for r in stages if r["is_current"]), None)
	return {
		"ticket": doc.name,
		"status": doc.status,
		"resolved": resolved,
		"registered_on": when(registered),
		"ended_on": when(end),
		"total_hours": hours(minutes_between(registered, end or now)),
		"waiting_requester_hours": hours(waiting_requester),
		"waiting_approver_hours": hours(waiting_approver),
		"confirmation_hours": hours(confirm_minutes),
		"current": {
			"department": cur["department"], "status": cur["status"], "since": cur["received_on"],
			"held_hours": cur["held_hours"], "running": cur["running"],
		} if cur else None,
		"departments": list(departments.values()),
		"stages": stages,
		"events": timeline,
		"as_of": when(now),
	}
