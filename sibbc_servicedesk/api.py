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
def request_closure_exception(ticket: str, reason: str) -> str:
	if not is_agent():
		frappe.throw(_("Only agents can request a closure exception"), frappe.PermissionError)
	frappe.get_doc("HD Ticket", ticket).check_permission("read")
	doc = frappe.get_doc({"doctype": "Helpdesk Closure Exception", "ticket": ticket, "reason": reason})
	doc.insert()
	return doc.name
