"""HD Ticket integration (doc_events). Helpdesk core is not modified.

Lifecycle responsibilities here:
- before_insert: requester profile, category -> service department -> HD Team routing,
  priority/ticket type defaults, SLA rule and working-hour deadlines.
- validate: re-route / re-plan on agent changes; closure guard.
- on_update: first-response / resolution metrics, resolved/closed stamps, operational
  stage, reopen history. Written with db_set so customer-initiated saves (portal replies)
  are never blocked by Helpdesk's customer edit guard.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime

from helpdesk.utils import is_agent

from sibbc_servicedesk.engine.calendar_loader import due_after, minutes_between, net_minutes
from sibbc_servicedesk.service_desk.doctype.helpdesk_sla_rule.helpdesk_sla_rule import find_rule
from sibbc_servicedesk.services import closure, notify, timers
from sibbc_servicedesk.services import stage as stage_service

RESOLVED = "Resolved"


# ------------------------------------------------------------------ doc_events


ROUTING_FIELDS = ("agent_group", "priority", "ticket_type")


def before_insert(doc, method=None):
	portal = not is_agent()
	if portal:
		strip_customer_supplied_fields(doc)
	doc.sd_registered_on = now_datetime()
	set_requester(doc)
	apply_category(doc)
	route_to_department(doc, force=False)
	apply_sla_rule(doc)
	doc.sd_operational_stage = doc.sd_operational_stage or "New"
	if portal:
		# Helpdesk resets fields a customer may not write right after this hook; keep our routing
		keep = list(doc.flags.get("ignore_permlevel_for_fields") or [])
		doc.flags.ignore_permlevel_for_fields = keep + [f for f in ROUTING_FIELDS if doc.get(f) and f not in keep]


def strip_customer_supplied_fields(doc):
	"""A requester (portal / API) may only fill the fields the ticket template opens to them;
	routing, SLA and Service Desk values are always computed server-side."""
	writable = {row.fieldname for row in doc.customer_writable_rows()}
	for df in doc.meta.fields:
		if df.fieldname.startswith("sd_") and df.fieldname not in writable:
			doc.set(df.fieldname, None)
	for field in ROUTING_FIELDS:
		if field not in writable:
			doc.set(field, None)


def after_insert(doc, method=None):
	if doc.sd_service_department:
		notify_department_of_new_ticket(doc)


def validate(doc, method=None):
	if doc.is_new():
		return
	replan = False
	if doc.has_value_changed("sd_service_category"):
		apply_category(doc)
		replan = True
	if doc.has_value_changed("sd_service_department"):
		if not doc.flags.get("sd_workflow"):
			check_department_change(doc)
		route_to_department(doc, force=True)
		replan = True
	if doc.has_value_changed("priority"):
		replan = True
	if replan and doc.status_category != RESOLVED:
		apply_sla_rule(doc)
	closure.guard(doc)


def on_update(doc, method=None):
	before = doc.get_doc_before_save()
	reopened = bool(before and before.status_category == RESOLVED and doc.status_category != RESOLVED)
	reason = (doc.sd_reopen_reason or "").strip() if reopened else ""  # read before it is cleared
	updates = {}
	updates.update(first_response_metrics(doc))
	updates.update(resolution_metrics(doc, before))
	if updates:
		doc.db_set(updates, update_modified=False)
	if reopened:
		record_reopen(doc, before, reason)
		stage_service.reopen_stage(doc, reason)
	elif doc.flags.get("sd_reassign_stage"):
		stage_service.reassign_department(doc, doc.flags.pop("sd_reassign_stage"), doc.sd_service_department)
	else:
		stage_service.ensure_initial_stage(doc)


def check_department_change(doc):
	"""Editing the department is a correction only before the department accepted the ticket;
	afterwards the ticket must move with a recorded transfer."""
	current = doc.get("sd_current_stage")
	if not current:
		return
	status = frappe.db.get_value("Helpdesk Department Workflow Stage", current, "status")
	if status in ("Transfer Initiated", "Awaiting Acceptance"):
		doc.flags.sd_reassign_stage = current
		return
	frappe.throw(
		_("{0} has already accepted this ticket. Use the Transfer action so the handover is recorded.").format(
			frappe.db.get_value("Helpdesk Department Workflow Stage", current, "department")
		),
		title=_("Use Transfer"),
	)


# ------------------------------------------------------------------ steps


def set_requester(doc):
	"""Employee ID, name and requesting department from the requester's profile."""
	email = (doc.raised_by or "").strip()
	if not email:
		return
	user = frappe.db.get_value("User", {"name": email}, "name") or frappe.db.get_value("User", {"email": email}, "name")
	if not user:
		return
	profile = frappe.db.get_value(
		"Helpdesk Employee Profile",
		{"user": user, "is_active": 1},
		["employee_id", "full_name", "department"],
		as_dict=True,
	)
	if not profile:
		return
	doc.sd_requester_employee_id = profile.employee_id
	doc.sd_requester_name = profile.full_name
	if not doc.sd_requesting_department:
		doc.sd_requesting_department = profile.department


def apply_category(doc):
	"""Split the chosen category into category/subcategory and apply its defaults."""
	if not doc.sd_service_category:
		doc.sd_category = doc.sd_subcategory = None
		return
	cat = frappe.get_cached_doc("Helpdesk Service Category", doc.sd_service_category)
	if cat.parent_category:
		doc.sd_category, doc.sd_subcategory = cat.parent_category, cat.name
	else:
		doc.sd_category, doc.sd_subcategory = cat.name, None
	parent = frappe.get_cached_doc("Helpdesk Service Category", cat.parent_category) if cat.parent_category else None

	department = cat.service_department or (parent.service_department if parent else None)
	if department and (doc.is_new() or not doc.sd_service_department or doc.has_value_changed("sd_service_category")):
		doc.sd_service_department = department
	if doc.is_new():
		priority = cat.default_priority or (parent.default_priority if parent else None)
		if priority and not doc.priority:
			doc.priority = priority
		ticket_type = cat.hd_ticket_type or (parent.hd_ticket_type if parent else None)
		if ticket_type and doc.ticket_type in (None, "", "Unspecified"):
			doc.ticket_type = ticket_type


def route_to_department(doc, force: bool):
	"""Point the ticket at the service department's HD Team and coordinator."""
	if not doc.sd_service_department:
		return
	dept = frappe.get_cached_doc("Helpdesk Department", doc.sd_service_department)
	if dept.hd_team and (force or not doc.agent_group):
		doc.agent_group = dept.hd_team
	if force or not doc.sd_coordinator:
		doc.sd_coordinator = dept.coordinator


def apply_sla_rule(doc):
	"""Pick the SLA rule and compute working-hour deadlines from registration time."""
	categories = [c for c in (doc.sd_subcategory, doc.sd_category) if c]
	rule_name = find_rule(doc.priority, doc.sd_service_department, categories)
	doc.sd_sla_rule = rule_name
	if not rule_name:
		doc.sd_first_response_due = doc.sd_resolution_due = None
		return
	rule = frappe.get_cached_doc("Helpdesk SLA Rule", rule_name)
	base = doc.sd_registered_on or doc.creation or now_datetime()
	dept = doc.sd_service_department
	doc.sd_first_response_due = due_after(base, rule.first_response_hours, department=dept) if rule.first_response_hours else None
	doc.sd_resolution_due = due_after(base, rule.resolution_hours, department=dept) if rule.resolution_hours else None


def first_response_metrics(doc) -> dict:
	if not doc.first_responded_on or doc.sd_first_response_minutes:
		return {}
	base = doc.sd_registered_on or doc.creation
	minutes = minutes_between(base, doc.first_responded_on, department=doc.sd_service_department)
	state = None
	if doc.sd_first_response_due:
		state = "Met" if get_datetime(doc.first_responded_on) <= get_datetime(doc.sd_first_response_due) else "Breached"
	return {"sd_first_response_minutes": minutes, "sd_first_response_sla": state}


def resolution_metrics(doc, before) -> dict:
	updates = {}
	was_resolved = bool(before and before.status_category == RESOLVED)
	now = now_datetime()
	if doc.status_category == RESOLVED:
		if not was_resolved or not doc.sd_resolved_on:
			resolved_on = now
			base = doc.sd_registered_on or doc.creation
			gross = minutes_between(base, resolved_on, department=doc.sd_service_department)
			# requester / approval / vendor waits excluded per settings; overlaps counted once
			pauses = timers.paired_intervals({"ticket": doc.name, "scope": "Stage"}, reasons=timers.excluded_reasons())
			minutes = net_minutes(base, resolved_on, pauses, department=doc.sd_service_department)
			updates["sd_excluded_wait_minutes"] = round(max(0.0, gross - minutes), 2)
			# SLA judged on net working time, so configured pauses really pause the SLA (spec §7.4)
			state = None
			target = flt(frappe.db.get_value("Helpdesk SLA Rule", doc.sd_sla_rule, "resolution_hours")) if doc.sd_sla_rule else 0
			if target:
				state = "Met" if minutes <= target * 60 else "Breached"
			elif doc.sd_resolution_due:
				state = "Met" if get_datetime(resolved_on) <= get_datetime(doc.sd_resolution_due) else "Breached"
			updates.update(
				sd_resolved_on=resolved_on,
				sd_resolution_minutes=minutes,
				sd_resolution_sla=state,
				sd_operational_stage="Completed",
			)
		if doc.status == "Closed" and not doc.sd_closed_on:
			updates["sd_closed_on"] = now
	elif was_resolved:
		# Reopened: current-cycle stamps are cleared; history lives in the Reopen Log.
		updates.update(
			sd_resolved_on=None,
			sd_closed_on=None,
			sd_resolution_minutes=0,  # Float columns are NOT NULL in Frappe
			sd_resolution_sla=None,
			sd_operational_stage="In Progress",
			sd_reopen_reason=None,
			sd_reopen_count=cint(doc.sd_reopen_count) + 1,
		)
	return updates


def record_reopen(doc, before, reason: str):
	source = "Agent"
	if doc.flags.get("reopened_by"):
		source = "Requester Reply"
		reason = reason or _("Requester replied after the ticket was resolved")
	if not reason:
		reason = _("Reopened by {0} without a stated reason").format(frappe.session.user)
	frappe.get_doc(
		{
			"doctype": "Helpdesk Ticket Reopen Log",
			"ticket": doc.name,
			"reopen_number": cint(before.get("sd_reopen_count")) + 1,
			"reopened_on": now_datetime(),
			"reopened_by": doc.flags.get("reopened_by") or frappe.session.user,
			"source": source,
			"reason": reason,
			"previous_status": before.status,
			"previous_resolved_on": before.get("sd_resolved_on") or before.get("resolution_date"),
			"previous_closed_on": before.get("sd_closed_on"),
			"previous_resolution_minutes": flt(before.get("sd_resolution_minutes")),
		}
	).insert(ignore_permissions=True)


def notify_department_of_new_ticket(doc):
	try:
		dept = frappe.get_cached_doc("Helpdesk Department", doc.sd_service_department)
		recipients = dept.users_with_role("Coordinator", "Head") or ([dept.coordinator] if dept.coordinator else [])
		notify.send(
			recipients,
			subject=_("New {0} ticket #{1}: {2}").format(dept.name, doc.name, doc.subject),
			message=_(
				"A new ticket was routed to {0}.<br>Requester: {1}<br>Category: {2}<br>Priority: {3}<br>"
				"First response due: {4}<br>Resolution due: {5}"
			).format(
				dept.name,
				doc.sd_requester_name or doc.raised_by,
				doc.sd_service_category or "-",
				doc.priority or "-",
				doc.sd_first_response_due or "-",
				doc.sd_resolution_due or "-",
			),
			doc=doc,
		)
	except Exception:
		frappe.log_error(title="Service Desk: new ticket notification failed", reference_doctype="HD Ticket", reference_name=doc.name)
