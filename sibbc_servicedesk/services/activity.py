"""Activity lifecycle (spec §8): Pending -> In Progress <-> On Hold -> Completed | Cancelled.

Multiple and parallel activities per ticket/stage are allowed; each activity's own working
time excludes its holds. Parallel activities never inflate department time because stage
execution is measured on the stage, not by summing activities.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import now_datetime

from sibbc_servicedesk.services import authz, notify, timers, timing
from sibbc_servicedesk.services import stage as stage_service

ACTIVITY = "Helpdesk Activity Log"


def _get(activity):
	return activity if not isinstance(activity, str) else frappe.get_doc(ACTIVITY, activity)


def _save(doc):
	doc.flags.sd_service = True
	doc.flags.ignore_permissions = True
	timing.recompute_activity(doc)
	doc.save()
	return doc


def _require(doc, allowed, action):
	if doc.status not in allowed:
		frappe.throw(_("Cannot {0} activity {1} while it is {2}").format(action, doc.name, doc.status))


def _authorise(doc):
	authz.require_worker(doc.department, doc.assigned_employee)


def start(activity):
	doc = _get(activity)
	_authorise(doc)
	_require(doc, ("Pending",), _("start"))
	if doc.stage:
		stage = frappe.get_doc(stage_service.STAGE, doc.stage)
		if stage.status in ("Awaiting Acceptance", "Transfer Initiated"):
			frappe.throw(_("{0} must accept the ticket before work starts").format(stage.department))
		if stage.status in ("Accepted", "Queued"):
			stage_service.start(stage)  # first activity starts the department's work
	doc.status = "In Progress"
	doc.start_on = now_datetime()
	if not doc.assigned_employee:
		doc.assigned_employee = frappe.session.user
	return _save(doc)


def hold(activity, remarks: str | None = None):
	doc = _get(activity)
	_authorise(doc)
	_require(doc, ("In Progress",), _("hold"))
	timers.record(doc.ticket, "Pause", scope="Activity", activity=doc.name, stage=doc.stage, reason="Manual Hold", remarks=remarks)
	doc.status = "On Hold"
	if remarks:
		doc.delay_reason = remarks
	return _save(doc)


def resume(activity):
	doc = _get(activity)
	_authorise(doc)
	_require(doc, ("On Hold",), _("resume"))
	timers.record(doc.ticket, "Resume", scope="Activity", activity=doc.name, stage=doc.stage, reason="Manual Hold")
	doc.status = "In Progress"
	return _save(doc)


def complete(activity, remarks: str | None = None):
	doc = _get(activity)
	_authorise(doc)
	_require(doc, ("In Progress", "On Hold"), _("complete"))
	if doc.status == "On Hold":
		timers.record(doc.ticket, "Resume", scope="Activity", activity=doc.name, stage=doc.stage, reason="Manual Hold")
	doc.status = "Completed"
	doc.end_on = now_datetime()
	if remarks:
		doc.remarks = remarks
	_save(doc)
	if doc.handover_required and doc.next_department and doc.department:
		dept = frappe.get_cached_doc("Helpdesk Department", doc.department)
		notify.send(
			dept.users_with_role("Coordinator", "Head"),
			subject=_("Ticket #{0}: handover to {1} required").format(doc.ticket, doc.next_department),
			message=_("Activity {0} ({1}) is complete and needs a handover to {2}.").format(doc.name, doc.description, doc.next_department),
			doc=doc,
		)
	return doc


def cancel(activity, reason: str):
	doc = _get(activity)
	_authorise(doc)
	_require(doc, ("Pending", "In Progress", "On Hold"), _("cancel"))
	if not (reason or "").strip():
		frappe.throw(_("A reason is required to cancel an activity"))
	if doc.status == "On Hold":
		timers.record(doc.ticket, "Resume", scope="Activity", activity=doc.name, stage=doc.stage, reason="Manual Hold")
	doc.status = "Cancelled"
	if doc.start_on:
		doc.end_on = now_datetime()
	doc.remarks = reason
	return _save(doc)
