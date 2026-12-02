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
