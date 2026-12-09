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
