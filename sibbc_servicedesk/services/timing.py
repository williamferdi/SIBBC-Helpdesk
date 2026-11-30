"""Working-minute calculations for stages, handovers and activities (spec §5.3).

All values derive from untouched timestamps + Timer Events via the central engine.
Open intervals run to "now" and are refreshed by the scheduler.
"""

from __future__ import annotations

import frappe
from frappe.utils import flt, get_datetime, now_datetime

from sibbc_servicedesk.engine.calendar_loader import due_after, minutes_between, net_minutes
from sibbc_servicedesk.services import timers

OPEN_STAGE = ("Transfer Initiated", "Awaiting Acceptance", "Accepted", "Queued", "In Progress", "On Hold")
ENDED_STAGE = ("Completed", "Returned", "Cancelled")


def stage_targets(ticket, department: str) -> tuple[float, float, float]:
	"""(acceptance h, queue h, processing h): SLA rule override when > 0, else the department's."""
	dept = frappe.get_cached_doc("Helpdesk Department", department)
	acceptance, queue, processing = (
		flt(dept.acceptance_sla_hours),
		flt(dept.queue_sla_hours),
		flt(dept.processing_sla_hours),
	)
	rule_name = ticket.get("sd_sla_rule") if ticket else None
	if rule_name and frappe.db.exists("Helpdesk SLA Rule", rule_name):
		rule = frappe.get_cached_doc("Helpdesk SLA Rule", rule_name)
		acceptance = flt(rule.acceptance_hours) or acceptance
		processing = flt(rule.processing_hours) or processing
	return acceptance, queue, processing


def _sla_state(minutes: float, target_hours: float, finished: bool) -> str | None:
	if not target_hours:
		return None
	within = minutes <= target_hours * 60
	if finished:
		return "Met" if within else "Breached"
	return "Within SLA" if within else "Breached"


def recompute_stage(stage) -> None:
	"""Fill the stage's minute/SLA fields in memory (caller saves or db_sets)."""
	dept = stage.department
	now = now_datetime()
	ended = stage.ended_on if stage.status in ENDED_STAGE else None
	until = ended or now
	start = stage.transfer_initiated_on or stage.received_on or stage.creation

	stage.transfer_wait_minutes = minutes_between(start, stage.accepted_on or until, department=dept)
	stage.queue_wait_minutes = (
		minutes_between(stage.accepted_on, stage.work_started_on or until, department=dept) if stage.accepted_on else 0
	)
	if stage.work_started_on:
		exec_end = stage.work_completed_on or until
		# only waits outside the department's control (per settings) are excluded
		pauses = timers.paired_intervals(timers.stage_filters(stage.name), reasons=timers.excluded_reasons())
		gross = minutes_between(stage.work_started_on, exec_end, department=dept)
		stage.execution_minutes = net_minutes(stage.work_started_on, exec_end, pauses, department=dept)
		stage.paused_minutes = round(max(0.0, gross - stage.execution_minutes), 2)
	else:
		stage.execution_minutes = stage.paused_minutes = 0
	stage.handover_wait_minutes = (
		minutes_between(stage.handover_initiated_on, stage.handover_accepted_on or now, department=dept)
		if stage.handover_initiated_on
		else 0
	)
	if stage.handover_initiated_on:
		total_end = stage.handover_accepted_on or now
	else:
		total_end = until
	stage.total_minutes = minutes_between(start, total_end, department=dept)

	acc_h, queue_h, proc_h = flt(stage.acceptance_target_hours), flt(stage.queue_target_hours), flt(stage.processing_target_hours)
	stage.acceptance_sla = _sla_state(stage.transfer_wait_minutes, acc_h, bool(stage.accepted_on))
	stage.processing_sla = (
		_sla_state(stage.execution_minutes, proc_h, bool(stage.work_completed_on)) if stage.work_started_on else None
	)
	delay = 0.0
	for minutes, target in ((stage.transfer_wait_minutes, acc_h), (stage.queue_wait_minutes, queue_h), (stage.execution_minutes, proc_h)):
		if target:
			delay += max(0.0, flt(minutes) - target * 60)
	stage.delay_minutes = round(delay, 2)
	stage.last_computed_on = now


def recompute_handover(handover) -> None:
	dept = handover.to_department
	end = handover.accepted_on or now_datetime()
	handover.acceptance_wait_minutes = minutes_between(handover.transfer_on, end, department=dept)
	target = stage_targets(None, dept)[0]
	if handover.to_stage:
		target = flt(frappe.db.get_value("Helpdesk Department Workflow Stage", handover.to_stage, "acceptance_target_hours")) or target
	handover.acceptance_sla = _sla_state(handover.acceptance_wait_minutes, target, bool(handover.accepted_on))


def recompute_activity(activity) -> None:
	if not activity.start_on:
		activity.working_minutes = activity.paused_minutes = 0
		activity.overrun = 0
		return
	dept = activity.department
	end = activity.end_on or now_datetime()
	pauses = timers.paired_intervals(timers.activity_filters(activity.name))
	gross = minutes_between(activity.start_on, end, department=dept)
	activity.working_minutes = net_minutes(activity.start_on, end, pauses, department=dept)
	activity.paused_minutes = round(max(0.0, gross - activity.working_minutes), 2)
	activity.overrun = 1 if flt(activity.estimated_hours) and activity.working_minutes > flt(activity.estimated_hours) * 60 else 0


def acceptance_due(start, hours: float, department: str):
	return due_after(start, hours, department=department) if hours else None


def refresh_open_records():
	"""Scheduler: keep running minutes of open stages, handovers and activities current."""
	fields_stage = (
		"transfer_wait_minutes", "queue_wait_minutes", "execution_minutes", "paused_minutes",
		"handover_wait_minutes", "total_minutes", "delay_minutes", "acceptance_sla", "processing_sla", "last_computed_on",
	)
	open_or_handing_over = frappe.get_all(
		"Helpdesk Department Workflow Stage",
		filters=[["status", "in", OPEN_STAGE]],
		pluck="name",
	) + frappe.get_all(
		"Helpdesk Department Workflow Stage",
		filters={"handover_initiated_on": ["is", "set"], "handover_accepted_on": ["is", "not set"], "status": "Completed"},
		pluck="name",
	)
	for name in set(open_or_handing_over):
		stage = frappe.get_doc("Helpdesk Department Workflow Stage", name)
		recompute_stage(stage)
		stage.db_set({f: stage.get(f) for f in fields_stage}, update_modified=False)
	for name in frappe.get_all("Helpdesk Department Handover Log", {"status": "Pending"}, pluck="name"):
		h = frappe.get_doc("Helpdesk Department Handover Log", name)
		recompute_handover(h)
		h.db_set({"acceptance_wait_minutes": h.acceptance_wait_minutes, "acceptance_sla": h.acceptance_sla}, update_modified=False)
	for name in frappe.get_all("Helpdesk Activity Log", {"status": ["in", ["In Progress", "On Hold"]]}, pluck="name"):
		a = frappe.get_doc("Helpdesk Activity Log", name)
		recompute_activity(a)
		a.db_set({"working_minutes": a.working_minutes, "paused_minutes": a.paused_minutes, "overrun": a.overrun}, update_modified=False)
	# pending approval / clarification age (spec §7.6 "pending clarification age updates automatically")
	from sibbc_servicedesk.services import approval, clarification

	for name in frappe.get_all("Helpdesk Approval Log", {"status": "Pending"}, pluck="name"):
		doc = frappe.get_doc("Helpdesk Approval Log", name)
		approval.compute(doc)
		doc.db_set({"pending_minutes": doc.pending_minutes, "delay_minutes": doc.delay_minutes, "sla_state": doc.sla_state}, update_modified=False)
	for name in frappe.get_all("Helpdesk Clarification Log", {"status": "Pending"}, pluck="name"):
		doc = frappe.get_doc("Helpdesk Clarification Log", name)
		clarification.compute(doc)
		doc.db_set({"response_minutes": doc.response_minutes, "sla_state": doc.sla_state}, update_modified=False)
