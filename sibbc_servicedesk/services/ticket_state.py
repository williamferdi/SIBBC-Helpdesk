"""Derived ticket state: pending counters, operational stage, and the Helpdesk "waiting" status.

``refresh`` only writes Service Desk columns (no save), so it is safe inside other hooks.
``apply_waiting_status`` saves the ticket (Helpdesk SLA pause/resume runs) and is called
from approval / clarification actions, never from inside a Communication hook.
"""

from __future__ import annotations

import frappe

from sibbc_servicedesk.services import timers

WAITING_STATUSES = ("Awaiting Requester", "Awaiting Approval")
STAGE_OPERATIONAL = {
	"Transfer Initiated": "Awaiting Acceptance",
	"Awaiting Acceptance": "Awaiting Acceptance",
	"Accepted": "Queued",
	"Queued": "Queued",
	"In Progress": "In Progress",
	"On Hold": "In Progress",
	"Completed": "Stage Completed",
}


def counts(ticket: str) -> tuple[int, int]:
	return (
		frappe.db.count("Helpdesk Approval Log", {"ticket": ticket, "status": "Pending"}),
		frappe.db.count("Helpdesk Clarification Log", {"ticket": ticket, "status": "Pending"}),
	)


def operational_stage(ticket: str, row=None) -> str:
	row = row or frappe.db.get_value("HD Ticket", ticket, ["status", "status_category", "sd_current_stage"], as_dict=True)
	approvals, clarifications = counts(ticket)
	if row.status_category == "Resolved":
		return "Completed"
	if row.status == "Awaiting Confirmation":
		return "Awaiting Requester Confirmation"
	if clarifications:
		return "Waiting for Requester"
	if approvals:
		return "Waiting for Approval"
	if not row.sd_current_stage:
		return "New"
	stage_status = frappe.db.get_value("Helpdesk Department Workflow Stage", row.sd_current_stage, "status")
	if stage_status == "On Hold":
		reasons = {timers.key_reason(k) for k in timers.open_pause_keys(timers.stage_filters(row.sd_current_stage)) if not k[1]}
		if "Vendor / Material" in reasons:
			return "Waiting for Vendor/Material"
	return STAGE_OPERATIONAL.get(stage_status, "In Progress")


def refresh(ticket: str):
	approvals, clarifications = counts(ticket)
	frappe.db.set_value(
		"HD Ticket",
		ticket,
		{
			"sd_pending_approvals": approvals,
			"sd_pending_clarifications": clarifications,
			"sd_operational_stage": operational_stage(ticket),
		},
		update_modified=False,
	)


def apply_waiting_status(ticket: str):
	"""Move the ticket into / out of a paused Helpdesk status per the pause settings."""
	doc = frappe.get_doc("HD Ticket", ticket)
	if doc.status_category == "Resolved":
		refresh(ticket)
		return
	settings = frappe.get_cached_doc("Helpdesk Service Desk Settings")
	approvals, clarifications = counts(ticket)
	target = None
	if clarifications and settings.pause_sla_on_clarification:
		target = "Awaiting Requester"
	elif approvals and settings.pause_sla_on_approval:
		target = "Awaiting Approval"
	new_status = None
	if target and doc.status != target:
		new_status = target
	elif not target and doc.status in WAITING_STATUSES:
		new_status = doc.ticket_reopen_status or "Open"
	if new_status:
		doc.status = new_status
		doc.status_category = None  # let Helpdesk derive it from the new status
		doc.flags.sd_workflow = True
		doc.flags.ignore_permissions = True
		doc.flags.ignore_customer_edit_guard = True
		doc.save()
	refresh(ticket)
