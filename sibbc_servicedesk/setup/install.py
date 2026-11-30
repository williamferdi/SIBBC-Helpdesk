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
	ensure_system_time_zone()
	ensure_calendar()
	ensure_departments()
	ensure_sla_rules()
	ensure_settings()
	ensure_categories()
	ensure_ticket_integration()
	from sibbc_servicedesk.services.assignment import disable_empty_ticket_rules

	disable_empty_ticket_rules()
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
