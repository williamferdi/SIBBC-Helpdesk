"""Pausing for an external wait (approval / requester clarification) and resuming when it ends.

Waits are always recorded (Timer Event + open Delay Log naming who is responsible). If the
ticket's stage is open, the pause is tied to that stage (an In Progress stage goes On Hold);
otherwise it is recorded against the ticket alone. Whether the time is *excluded* from
department / ticket timings is decided at calculation time by Service Desk Settings.
"""

from __future__ import annotations

import frappe
from frappe.utils import now_datetime

from sibbc_servicedesk.services import timers
from sibbc_servicedesk.services import stage as stage_service
from sibbc_servicedesk.services.timing import OPEN_STAGE

REASON_DELAY = {
	"Approval": ("Approval pending", "Approver"),
	"Requester Clarification": ("Requester clarification", "Requester"),
}


def pause_for(source, reason: str, remarks: str | None = None, delay_category: str | None = None,
              responsible_employee: str | None = None):
	stage_name = source.get("stage")
	if stage_name and frappe.db.get_value(stage_service.STAGE, stage_name, "status") in OPEN_STAGE:
		stage_service.hold(stage_name, reason, remarks, delay_category, reference=source,
		                   responsible_employee=responsible_employee)
		return
	now = now_datetime()
	event = timers.record(source.ticket, "Pause", scope="Stage", reason=reason, remarks=remarks, reference=source, at=now)
	category, responsibility = REASON_DELAY.get(reason, ("Other", "External Dependency"))
	delay = frappe.get_doc(
		{
			"doctype": "Helpdesk Delay Log",
			"ticket": source.ticket,
			"department": frappe.db.get_value("HD Ticket", source.ticket, "sd_service_department"),
			"delay_category": delay_category or category,
			"responsibility": responsibility,
			"dependency_type": "External",
			"responsible_employee": responsible_employee,
			"start_on": now,
			"source": "Automatic",
			"source_rule": f"Waiting: {reason}",
			"reference_doctype": "Helpdesk Timer Event",
			"reference_name": event,
			"remarks": remarks,
		}
	)
	delay.flags.ignore_permissions = True
	delay.flags.sd_service = True
	delay.insert()


def resume_for(source, reason: str, at=None):
	"""End the wait at ``at`` (the moment of the answer / decision; default now)."""
	filters = {"ticket": source.ticket, "reference_doctype": source.doctype, "reference_name": source.name}
	if not timers.has_open_pause(filters):
		return
	pause = frappe.get_all(
		"Helpdesk Timer Event", {**filters, "event": "Pause"}, ["name", "stage"], order_by="event_on desc", limit=1
	)[0]
	if pause.stage:
		stage_service.resume(pause.stage, reason, reference=source, at=at)
		return
	now = at or now_datetime()
	timers.record(source.ticket, "Resume", scope="Stage", reason=reason, reference=source, at=now)
	for name in frappe.get_all(
		"Helpdesk Delay Log", {"status": "Open", "reference_doctype": "Helpdesk Timer Event", "reference_name": pause.name}, pluck="name"
	):
		delay = frappe.get_doc("Helpdesk Delay Log", name)
		delay.end_on = now
		delay.flags.ignore_permissions = True
		delay.flags.sd_service = True
		delay.save()
