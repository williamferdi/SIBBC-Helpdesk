"""Idempotent install/migrate setup for erp.sibbc.org.

Create-only: records that already exist are never overwritten, so administrators'
edits survive every migrate. All targets below are initial placeholders for
management confirmation (spec §11, §15).
"""

from __future__ import annotations

import frappe

ROLES = (
	"Helpdesk Administrator",
	"Management Viewer",
	"Department Head",
	"Department Coordinator",
	"Approver",
	"Helpdesk Finance",
)

SERVICE_DEPARTMENTS = (
	# name, code, financial
	("IT", "IT", False),
	("Civil", "CIV", False),
	("Maintenance", "MNT", False),
	("Printing", "PRT", False),
	("Media", "MED", False),
	("Payments", "PAY", True),
)

DEFAULT_CALENDAR = "SIBBC Standard"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")

# priority -> (first response h, resolution h)
PRIORITY_TARGETS = {
	"Urgent": (1, 8),
	"High": (2, 16),
	"Medium": (4, 24),
	"Low": (8, 40),
}
FALLBACK_RULE = "Priority - Medium"

# category, department, route [(department, stage type)], requires approval, approval type
CATEGORIES = (
	("IT - General", "IT", [("IT", "Processing")], False, None),
	("Civil - General", "Civil", [("Civil", "Processing")], False, None),
	("Maintenance - General", "Maintenance", [("Maintenance", "Processing")], False, None),
	("Printing - General", "Printing", [("Printing", "Production")], False, None),
	("Media - General", "Media", [("Media", "Design")], False, None),
	("Payments - General", "Payments", [("Payments", "Processing")], True, "Financial"),
	("Design and Printing", "Media", [("Media", "Design"), ("Printing", "Production")], False, None),
)


# ------------------------------------------------------------------ hook entry points


def before_install():
	ensure_roles()


def before_migrate():
	ensure_roles()


def after_install():
	seed()
	# Patches are marked done on install without running, so apply one-time settings here.
	from sibbc_servicedesk.setup.ticket_setup import configure_helpdesk_settings

	configure_helpdesk_settings()


def after_migrate():
	seed()


# ------------------------------------------------------------------ steps


def ensure_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def seed():
	ensure_roles()
	from sibbc_servicedesk.services.notify import ensure_notification_type

	ensure_notification_type()
	ensure_system_time_zone()
	ensure_calendar()
	ensure_departments()
	ensure_sla_rules()
	ensure_settings()
	ensure_categories()
	ensure_ticket_integration()
	from sibbc_servicedesk.services.assignment import disable_empty_ticket_rules

	disable_empty_ticket_rules()
	ensure_escalation_rules()
	ensure_indexes()


# Composite indexes for the hot lookups (escalation engine, pause pairing, dashboards).
INDEXES = (
	("Helpdesk Timer Event", ("reference_doctype", "reference_name"), "sd_timer_reference"),
	("Helpdesk Timer Event", ("stage", "scope", "event_on"), "sd_timer_stage_scope"),
	("Helpdesk Delay Log", ("reference_doctype", "reference_name"), "sd_delay_reference"),
	("Helpdesk Delay Log", ("status", "source", "source_rule"), "sd_delay_open_source"),
	("Helpdesk Escalation Log", ("rule", "reference_doctype", "reference_name"), "sd_escalation_rule_ref"),
	("Helpdesk Department Handover Log", ("to_department", "status"), "sd_handover_dept_status"),
	("Helpdesk Department Workflow Stage", ("department", "status"), "sd_stage_dept_status"),
	("Helpdesk Approval Log", ("status", "due_on"), "sd_approval_status_due"),
	("Helpdesk Clarification Log", ("status", "due_on"), "sd_clarification_status_due"),
	("HD Ticket", ("status_category", "sd_service_department"), "sd_ticket_open_dept"),
	("HD Ticket", ("sd_registered_on",), "sd_ticket_registered_on"),
)


def ensure_indexes():
	for doctype, fields, name in INDEXES:
		if not frappe.db.sql(f"show index from `tab{doctype}` where Key_name = %s", name):
			frappe.db.add_index(doctype, list(fields), index_name=name)


# name, trigger, offset h, repeat h, level, notify flags, delay log
ESCALATION_RULES = (
	("Transfer not accepted - coordinator", "Transfer Not Accepted", 0, 4, 1, ("coordinator",), True),
	("Transfer not accepted - head", "Transfer Not Accepted", 4, 8, 2, ("head",), False),
	("Accepted but not started", "Accepted Not Started", 4, 8, 1, ("coordinator", "assignee"), True),
	("Excessive queue waiting", "Excessive Queue Waiting", 0, 8, 1, ("coordinator", "head"), True),
	("Processing SLA breach - team", "Processing SLA Breach", 0, 8, 1, ("assignee", "coordinator"), True),
	("Processing SLA breach - head", "Processing SLA Breach", 8, 8, 2, ("head",), False),
	("Processing SLA breach - management", "Processing SLA Breach", 16, 16, 3, ("management",), False),
	("Activity over estimate", "Activity Over Estimate", 0, 0, 1, ("assignee", "coordinator"), True),
	("Handover overdue", "Handover Overdue", 2, 8, 1, ("assignee", "coordinator"), True),
	("Approval reminder", "Approval Due Soon", 1, 0, 0, ("approver",), False),
	("Approval overdue - approver", "Approval Overdue", 0, 4, 1, ("approver", "assignee", "coordinator"), False),
	("Approval overdue - head", "Approval Overdue", 8, 8, 2, ("approver", "head"), False),
	("Approval overdue - management", "Approval Overdue", 16, 16, 3, ("management",), False),
	("Clarification reminder", "Clarification Due Soon", 2, 0, 0, ("requester",), False),
	("Clarification overdue", "Clarification Overdue", 0, 8, 1, ("requester", "assignee"), False),
	("Clarification overdue - coordinator", "Clarification Overdue", 16, 16, 2, ("coordinator",), False),
	("Repeated returns / rework", "Repeated Returns", 0, 0, 1, ("coordinator", "head"), False),
	("Resolution due soon", "Resolution Due Soon", 2, 0, 0, ("assignee", "coordinator"), False),
	("Resolution overdue", "Resolution Overdue", 0, 8, 1, ("assignee", "coordinator", "head"), False),
	("No recent update", "No Recent Update", 0, 16, 0, ("assignee", "coordinator"), False),
)


def ensure_escalation_rules():
	for name, trigger, offset, repeat, level, notify, delay in ESCALATION_RULES:
		if frappe.db.exists("Helpdesk Escalation Rule", name):
			continue
		doc = {
			"doctype": "Helpdesk Escalation Rule",
			"rule_name": name,
			"enabled": 1,
			"trigger": trigger,
			"offset_hours": offset,
			"repeat_every_hours": repeat,
			"escalation_level": str(level),
			"create_delay_log": 1 if delay else 0,
		}
		for who in notify:
			doc[f"notify_{who}"] = 1
		frappe.get_doc(doc).insert(ignore_permissions=True)
	frappe.db.commit()


def ensure_ticket_integration():
	from sibbc_servicedesk.services.hd_sla_sync import sync_safely
	from sibbc_servicedesk.setup import ticket_setup

	ticket_setup.ensure_ticket_fields()
	ticket_setup.ensure_ticket_statuses()
	ticket_setup.ensure_template_fields()
	ticket_setup.ensure_form_scripts()
	sync_safely()


def ensure_system_time_zone():
	if not frappe.db.get_single_value("System Settings", "time_zone"):
		frappe.db.set_single_value("System Settings", "time_zone", "Asia/Kolkata")


def ensure_calendar():
	if frappe.db.exists("Helpdesk Working Calendar", DEFAULT_CALENDAR):
		return
	frappe.get_doc(
		{
			"doctype": "Helpdesk Working Calendar",
			"calendar_name": DEFAULT_CALENDAR,
			"is_default": 1,
			"enabled": 1,
			"time_zone": "Asia/Kolkata",
			"working_hours": [
				{"weekday": d, "start_time": "09:00:00", "end_time": "17:00:00"} for d in WEEKDAYS
			],
		}
	).insert(ignore_permissions=True)


def ensure_departments():
	for name, code, financial in SERVICE_DEPARTMENTS:
		if not frappe.db.exists("HD Team", name):
			# Helpdesk makes `users` mandatory; teams start empty and admins add real agents.
			frappe.get_doc({"doctype": "HD Team", "team_name": name}).insert(
				ignore_permissions=True, ignore_mandatory=True
			)
		if frappe.db.exists("Helpdesk Department", name):
			continue
		frappe.get_doc(
			{
				"doctype": "Helpdesk Department",
				"department_name": name,
				"department_code": code,
				"is_service_department": 1,
				"hd_team": name,
				"is_financial": 1 if financial else 0,
			}
		).insert(ignore_permissions=True)


def ensure_sla_rules():
	for priority, (first_response, resolution) in PRIORITY_TARGETS.items():
		name = f"Priority - {priority}"
		if frappe.db.exists("Helpdesk SLA Rule", name) or not frappe.db.exists("HD Ticket Priority", priority):
			continue
		frappe.get_doc(
			{
				"doctype": "Helpdesk SLA Rule",
				"rule_name": name,
				"enabled": 1,
				"priority": priority,
				"first_response_hours": first_response,
				"resolution_hours": resolution,
				"approval_hours": 4,
				"clarification_hours": 8,
				"final_handover_hours": 8,
				"warning_percent": 80,
				"description": "Initial placeholder target, to be confirmed by management.",
			}
		).insert(ignore_permissions=True)


def ensure_settings():
	settings = frappe.get_single("Helpdesk Service Desk Settings")
	changed = False
	if not settings.default_calendar and frappe.db.exists("Helpdesk Working Calendar", DEFAULT_CALENDAR):
		settings.default_calendar = DEFAULT_CALENDAR
		changed = True
	if not settings.default_sla_rule and frappe.db.exists("Helpdesk SLA Rule", FALLBACK_RULE):
		settings.default_sla_rule = FALLBACK_RULE
		changed = True
	if changed:
		settings.flags.ignore_permissions = True
		settings.save()


def ensure_categories():
	for name, department, route, requires_approval, approval_type in CATEGORIES:
		if frappe.db.exists("Helpdesk Service Category", name):
			continue
		frappe.get_doc(
			{
				"doctype": "Helpdesk Service Category",
				"category_name": name,
				"service_department": department,
				"default_priority": "Medium" if frappe.db.exists("HD Ticket Priority", "Medium") else None,
				"requires_approval": 1 if requires_approval else 0,
				"approval_type": approval_type,
				"default_route": [
					{"department": d, "stage_type": t, "is_mandatory": 1} for d, t in route
				],
			}
		).insert(ignore_permissions=True)
