"""Approval delay tracking (spec §6).

Every request and level is its own Helpdesk Approval Log; a rejected / returned approval is
never edited back to Pending: resubmission and reassignment create a new record linked
through ``previous_approval``. Waiting for an approver is recorded as an external delay
(responsibility: Approver) and, per settings, excluded from the department's time.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime

from sibbc_servicedesk.engine.calendar_loader import due_after, minutes_between
from sibbc_servicedesk.services import authz, notify, ticket_state, waits

APPROVAL = "Helpdesk Approval Log"
DECISIONS = ("Approved", "Rejected", "Returned for Clarification")
REASON = "Approval"


def sla_hours(ticket: str) -> float:
	rule = frappe.db.get_value("HD Ticket", ticket, "sd_sla_rule") or frappe.db.get_single_value(
		"Helpdesk Service Desk Settings", "default_sla_rule"
	)
	return flt(frappe.db.get_value("Helpdesk SLA Rule", rule, "approval_hours")) if rule else 0.0


def compute(doc) -> None:
	end = doc.decided_on or now_datetime()
	doc.pending_minutes = minutes_between(doc.requested_on, end)
	target = flt(doc.sla_target_hours)
	if target:
		over = max(0.0, flt(doc.pending_minutes) - target * 60)
		doc.delay_minutes = round(over, 2)
		finished = doc.status != "Pending"
		doc.sla_state = ("Met" if not over else "Breached") if finished else ("Within SLA" if not over else "Breached")
	else:
		doc.delay_minutes = 0
		doc.sla_state = None


# ------------------------------------------------------------------ controller hooks


def before_insert(doc):
	ticket = frappe.db.get_value(
		"HD Ticket", doc.ticket, ["sd_current_stage", "sd_service_department", "status_category"], as_dict=True
	)
	if not ticket:
		frappe.throw(_("Ticket {0} not found").format(doc.ticket))
	if ticket.status_category == "Resolved":
		frappe.throw(_("Ticket {0} is already resolved").format(doc.ticket))
	doc.status = "Pending"
	doc.stage = doc.stage or ticket.sd_current_stage
	doc.requesting_department = doc.requesting_department or (
		frappe.db.get_value("Helpdesk Department Workflow Stage", doc.stage, "department") if doc.stage else None
	) or ticket.sd_service_department
	if not doc.flags.get("sd_service"):
		# history fields are only ever written by resubmission / reassignment
		for field in ("previous_approval", "resubmission_count", "cancel_reason", "decided_on",
		              "reminder_count", "last_reminder_on", "escalation_level", "last_escalated_on"):
			doc.set(field, None)
		doc.requesting_employee = frappe.session.user
		if doc.requesting_department:
			authz.require_worker(doc.requesting_department)
	doc.requesting_employee = doc.requesting_employee or frappe.session.user
	validate_approver(doc)
	if not doc.approver_department:
		doc.approver_department = frappe.db.get_value(
			"Helpdesk Employee Profile", {"user": doc.approver, "is_active": 1}, "department"
		)
	doc.requested_on = now_datetime()
	doc.sla_target_hours = sla_hours(doc.ticket)
	doc.due_on = due_after(doc.requested_on, doc.sla_target_hours) if doc.sla_target_hours else None
	doc.approval_level = cint(doc.approval_level) or 1
	compute(doc)


def validate_approver(doc):
	if not frappe.db.get_value("User", doc.approver, "enabled"):
		frappe.throw(_("Approver {0} is not an active user").format(doc.approver))
	if "Approver" not in frappe.get_roles(doc.approver):
		frappe.throw(_("{0} does not hold the Approver role").format(doc.approver), frappe.PermissionError)
	if doc.approver == doc.requesting_employee:
		frappe.throw(_("A person cannot approve their own request"), frappe.PermissionError)


def after_insert(doc):
	category = "Management approval" if doc.approval_type == "Management" else "Approval pending"
	waits.pause_for(doc, REASON, remarks=doc.request_details, delay_category=category, responsible_employee=doc.approver)
	ticket_state.apply_waiting_status(doc.ticket)
	notify.send(
		[doc.approver],
		subject=_("Approval requested: ticket #{0} ({1}, level {2})").format(doc.ticket, doc.approval_type, doc.approval_level),
		message=_("{0}<br>Requested by {1} ({2}). Due: {3}").format(
			doc.request_details, doc.requesting_employee, doc.requesting_department or "-", doc.due_on or "-"
		),
		doc=doc,
	)


# ------------------------------------------------------------------ actions


def _save(doc):
	compute(doc)
	doc.flags.sd_service = True
	doc.flags.ignore_permissions = True
	doc.save()
	return doc


def _get(approval):
	return approval if not isinstance(approval, str) else frappe.get_doc(APPROVAL, approval)


def _requester_side(doc) -> bool:
	if frappe.session.user == doc.requesting_employee or authz.is_admin():
		return True
	return bool(doc.requesting_department) and authz.can_coordinate(doc.requesting_department)


def _close(doc, status: str, remarks: str | None):
	doc.status = status
	doc.decided_on = now_datetime()
	_save(doc)
	waits.resume_for(doc, REASON, at=doc.decided_on)
	ticket_state.apply_waiting_status(doc.ticket)


def decide(approval, decision: str, remarks: str | None = None):
	doc = _get(approval)
	if decision not in DECISIONS:
		frappe.throw(_("Unknown decision {0}").format(decision))
	if frappe.session.user != doc.approver:
		frappe.throw(_("Only the assigned approver ({0}) can decide this approval").format(doc.approver), frappe.PermissionError)
	if doc.status != "Pending":
		frappe.throw(_("This approval is already {0}").format(doc.status))
	if decision != "Approved" and not (remarks or "").strip():
		frappe.throw(_("Remarks are required to reject or return an approval"))
	doc.approver_remarks = remarks or doc.approver_remarks
	_close(doc, decision, remarks)
	coordinators = []
	if doc.requesting_department:
		coordinators = frappe.get_cached_doc("Helpdesk Department", doc.requesting_department).users_with_role("Coordinator")
	notify.send(
		[doc.requesting_employee, *coordinators],
		subject=_("Approval {0}: ticket #{1} ({2})").format(decision, doc.ticket, doc.approval_type),
		message=remarks or "",
		doc=doc,
	)
	return doc


TICKET_DECISIONS = {"approve": "Approved", "reject": "Rejected", "return_approval": "Returned for Clarification"}


def actions_for(ticket: str, user: str | None = None) -> list[dict]:
	"""Decision buttons for the approver on the ticket page (agent UI Workflow menu)."""
	user = user or frappe.session.user
	rows = frappe.get_all(
		APPROVAL,
		filters={"ticket": ticket, "status": "Pending", "approver": user},
		fields=["name", "approval_type", "approval_level", "request_details", "requesting_employee", "due_on"],
		order_by="creation asc",
	)
	actions = []
	for r in rows:
		what = _("{0} approval, level {1}").format(r.approval_type, r.approval_level)
		info = {
			"approval": r.name,
			"details": frappe.utils.strip_html(r.request_details or ""),
			"requested_by": r.requesting_employee,
			"due_on": str(r.due_on or ""),
		}
		actions.append({"action": "approve", "label": _("Approve: {0}").format(what), **info})
		actions.append({"action": "reject", "label": _("Reject: {0}").format(what), **info})
		actions.append({"action": "return_approval", "label": _("Return for clarification: {0}").format(what), **info})
		actions.append({"action": "open_approval", "label": _("View approval request {0}").format(r.name), **info})
	return actions


def decide_on_ticket(ticket: str, approval: str, action: str, remarks: str | None = None):
	if action not in TICKET_DECISIONS:
		frappe.throw(_("Unknown decision {0}").format(action))
	if frappe.db.get_value(APPROVAL, approval, "ticket") != ticket:
		frappe.throw(_("Approval {0} does not belong to ticket {1}").format(approval, ticket))
	return decide(approval, TICKET_DECISIONS[action], remarks)


def cancel(approval, reason: str):
	doc = _get(approval)
	if not (reason or "").strip():
		frappe.throw(_("A reason is required to cancel an approval request"))
	if not (_requester_side(doc) or authz.is_admin()):
		frappe.throw(_("Only the requesting side can cancel this approval"), frappe.PermissionError)
	if doc.status != "Pending":
		frappe.throw(_("Only pending approvals can be cancelled"))
	doc.cancel_reason = reason
	_close(doc, "Cancelled", reason)
	notify.send([doc.approver], _("Approval request withdrawn: ticket #{0}").format(doc.ticket), reason, doc=doc)
	return doc


def resubmit(approval, request_details: str | None = None, approver: str | None = None, remarks: str | None = None):
	"""New request after a rejection / return; the earlier record stays as it was."""
	doc = _get(approval)
	if doc.status not in ("Rejected", "Returned for Clarification", "Cancelled"):
		frappe.throw(_("Only rejected, returned or cancelled approvals can be resubmitted"))
	if not _requester_side(doc):
		frappe.throw(_("Only the requesting side can resubmit"), frappe.PermissionError)
	return _clone(doc, approver or doc.approver, request_details or doc.request_details, remarks)


def reassign(approval, new_approver: str, reason: str):
	"""Hand a pending approval to another approver: cancel + linked new record (history kept)."""
	doc = _get(approval)
	if doc.status != "Pending":
		frappe.throw(_("Only pending approvals can be reassigned"))
	if not (authz.is_admin() or (doc.requesting_department and authz.can_coordinate(doc.requesting_department))):
		frappe.throw(_("Only an administrator or the requesting department's coordinator can reassign"), frappe.PermissionError)
	cancel(doc, _("Reassigned to {0}: {1}").format(new_approver, reason))
	return _clone(doc, new_approver, doc.request_details, reason)


def _clone(doc, approver: str, request_details: str, remarks: str | None):
	new = frappe.get_doc(
		{
			"doctype": APPROVAL,
			"ticket": doc.ticket,
			"stage": frappe.db.get_value("HD Ticket", doc.ticket, "sd_current_stage") or doc.stage,
			"approval_reference": doc.approval_reference,
			"approval_type": doc.approval_type,
			"approval_level": doc.approval_level,
			"requesting_department": doc.requesting_department,
			"requesting_employee": frappe.session.user,
			"approver": approver,
			"approver_department": doc.approver_department if approver == doc.approver else None,
			"request_details": request_details,
			"amount": doc.amount,
			"supporting_document": doc.supporting_document,
			"previous_approval": doc.name,
			"resubmission_count": cint(doc.resubmission_count) + 1,
			"delay_reason": remarks,
		}
	)
	new.flags.sd_service = True
	new.flags.ignore_permissions = True
	new.insert()
	return new


def is_overdue(doc) -> bool:
	return doc.status == "Pending" and doc.due_on and get_datetime(doc.due_on) < now_datetime()
