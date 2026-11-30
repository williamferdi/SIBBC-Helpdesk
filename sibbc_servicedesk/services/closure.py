"""Closure guard (spec §10): a ticket cannot be resolved/closed while mandatory workflow
stages, approvals, handovers, clarifications or activities are still open, unless an
approved Helpdesk Closure Exception exists for it.

Checks are registered per DocType and only run once that DocType exists, so later phases
plug in without touching this module.
"""

from __future__ import annotations

import frappe
from frappe import _

RESOLVED = "Resolved"

# doctype, ticket link field, open statuses, label, extra filters
OPEN_ITEM_CHECKS = (
	(
		"Helpdesk Department Workflow Stage",
		"ticket",
		["Transfer Initiated", "Awaiting Acceptance", "Accepted", "Queued", "In Progress", "On Hold"],
		"workflow stage",
		{"is_mandatory": 1},
	),
	("Helpdesk Department Handover Log", "ticket", ["Pending"], "handover", {}),
	("Helpdesk Approval Log", "ticket", ["Pending", "Returned for Clarification"], "approval", {}),
	("Helpdesk Clarification Log", "ticket", ["Pending"], "requester clarification", {}),
	("Helpdesk Activity Log", "ticket", ["Pending", "In Progress", "On Hold"], "activity", {}),
)


def _doctype_has_field(doctype: str, fieldname: str) -> bool:
	return frappe.get_meta(doctype).has_field(fieldname)


def open_items(ticket: str) -> list[dict]:
	"""Open records that block closure: [{doctype, name, status, label}]."""
	items = []
	for doctype, link_field, statuses, label, extra in OPEN_ITEM_CHECKS:
		if not frappe.db.exists("DocType", doctype):
			continue
		filters = {link_field: ticket, "status": ["in", statuses]}
		for field, value in extra.items():
			if _doctype_has_field(doctype, field):
				filters[field] = value
		for row in frappe.get_all(doctype, filters=filters, fields=["name", "status"]):
			items.append({"doctype": doctype, "name": row.name, "status": row.status, "label": label})
	return items


def missing_mandatory_approval(ticket_doc) -> bool:
	"""Category requires an approval but none is Approved (once approvals exist)."""
	category = ticket_doc.get("sd_subcategory") or ticket_doc.get("sd_category")
	if not category or not frappe.db.exists("DocType", "Helpdesk Approval Log"):
		return False
	requires = frappe.get_cached_value("Helpdesk Service Category", category, "requires_approval")
	parent = frappe.get_cached_value("Helpdesk Service Category", category, "parent_category")
	if not requires and parent:
		requires = frappe.get_cached_value("Helpdesk Service Category", parent, "requires_approval")
	if not requires:
		return False
	return not frappe.db.exists("Helpdesk Approval Log", {"ticket": ticket_doc.name, "status": "Approved"})


def has_approved_exception(ticket: str) -> bool:
	return bool(frappe.db.exists("Helpdesk Closure Exception", {"ticket": ticket, "status": "Approved"}))


def guard(doc):
	"""Called from HD Ticket validate."""
	if doc.is_new() or doc.status_category != RESOLVED:
		return
	before = doc.get_doc_before_save()
	if before and before.status_category == RESOLVED:
		return  # Resolved -> Closed is wrap-up, already passed the guard
	blockers = [f"{i['label']} {i['name']} ({i['status']})" for i in open_items(doc.name)]
	if missing_mandatory_approval(doc):
		blockers.append(_("the mandatory approval for this category"))
	if not blockers or has_approved_exception(doc.name):
		return
	frappe.throw(
		_("Ticket {0} cannot be resolved or closed while these are open: {1}. "
		  "Complete them, or ask an authorised user to approve a Helpdesk Closure Exception.").format(
			doc.name, "; ".join(blockers)
		),
		title=_("Open items block closure"),
	)
