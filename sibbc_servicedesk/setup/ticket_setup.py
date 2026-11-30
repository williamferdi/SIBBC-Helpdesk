"""HD Ticket integration records: custom fields, extra statuses, template rows, HD Settings.

All functions are idempotent. Custom fields are (re)applied on every migrate because
`create_custom_fields` updates existing definitions in place; statuses and template rows
are create-only so administrators can relabel them.
"""

from __future__ import annotations

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

OPERATIONAL_STAGES = (
	"New",
	"Awaiting Acceptance",
	"Queued",
	"In Progress",
	"Waiting for Approval",
	"Waiting for Requester",
	"Waiting for Vendor/Material",
	"Quality Check",
	"Awaiting Requester Confirmation",
	"Completed",
)

SLA_STATES = "\nWithin SLA\nMet\nBreached"

TICKET_FIELDS = {
	"HD Ticket": [
		{"fieldname": "sd_tab", "fieldtype": "Tab Break", "label": "Service Desk", "insert_after": "feedback_extra"},
		# --- request
		{"fieldname": "sd_request_section", "fieldtype": "Section Break", "label": "Request", "insert_after": "sd_tab"},
		{
			"fieldname": "sd_service_category",
			"fieldtype": "Link",
			"label": "Service Category",
			"options": "Helpdesk Service Category",
			"insert_after": "sd_request_section",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		{
			"fieldname": "sd_category",
			"fieldtype": "Link",
			"label": "Category",
			"options": "Helpdesk Service Category",
			"read_only": 1,
			"insert_after": "sd_service_category",
		},
		{
			"fieldname": "sd_subcategory",
			"fieldtype": "Link",
			"label": "Subcategory",
			"options": "Helpdesk Service Category",
			"read_only": 1,
			"insert_after": "sd_category",
		},
		{
			"fieldname": "sd_expected_completion",
			"fieldtype": "Date",
			"label": "Expected Completion Date",
			"insert_after": "sd_subcategory",
		},
		{"fieldname": "sd_request_cb", "fieldtype": "Column Break", "insert_after": "sd_expected_completion"},
		{
			"fieldname": "sd_requester_employee_id",
			"fieldtype": "Data",
			"label": "Requester Employee ID",
			"read_only": 1,
			"insert_after": "sd_request_cb",
			"search_index": 1,
		},
		{
			"fieldname": "sd_requester_name",
			"fieldtype": "Data",
			"label": "Requester Name",
			"read_only": 1,
			"insert_after": "sd_requester_employee_id",
		},
		{
			"fieldname": "sd_requesting_department",
			"fieldtype": "Link",
			"label": "Requesting Department",
			"options": "Helpdesk Department",
			"insert_after": "sd_requester_name",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		# --- responsibility
		{"fieldname": "sd_resp_section", "fieldtype": "Section Break", "label": "Responsibility", "insert_after": "sd_requesting_department"},
		{
			"fieldname": "sd_service_department",
			"fieldtype": "Link",
			"label": "Service Department",
			"options": "Helpdesk Department",
			"insert_after": "sd_resp_section",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		{
			"fieldname": "sd_coordinator",
			"fieldtype": "Link",
			"label": "Coordinator",
			"options": "User",
			"insert_after": "sd_service_department",
		},
		{"fieldname": "sd_resp_cb", "fieldtype": "Column Break", "insert_after": "sd_coordinator"},
		{
			"fieldname": "sd_operational_stage",
			"fieldtype": "Select",
			"label": "Operational Stage",
			"options": "\n".join(OPERATIONAL_STAGES),
			"default": "New",
			"read_only": 1,
			"insert_after": "sd_resp_cb",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		# --- SLA
		{"fieldname": "sd_sla_section", "fieldtype": "Section Break", "label": "Service Desk SLA (working hours)", "insert_after": "sd_operational_stage"},
		{
			"fieldname": "sd_sla_rule",
			"fieldtype": "Link",
			"label": "SLA Rule",
			"options": "Helpdesk SLA Rule",
			"read_only": 1,
			"insert_after": "sd_sla_section",
		},
		{"fieldname": "sd_registered_on", "fieldtype": "Datetime", "label": "Registered On", "read_only": 1, "insert_after": "sd_sla_rule"},
		{"fieldname": "sd_first_response_due", "fieldtype": "Datetime", "label": "First Response Due", "read_only": 1, "insert_after": "sd_registered_on"},
		{"fieldname": "sd_resolution_due", "fieldtype": "Datetime", "label": "Resolution Due", "read_only": 1, "insert_after": "sd_first_response_due", "search_index": 1},
		{"fieldname": "sd_sla_cb", "fieldtype": "Column Break", "insert_after": "sd_resolution_due"},
		{"fieldname": "sd_first_response_minutes", "fieldtype": "Float", "label": "First Response (working min)", "read_only": 1, "precision": "2", "insert_after": "sd_sla_cb"},
		{"fieldname": "sd_first_response_sla", "fieldtype": "Select", "label": "First Response SLA", "options": SLA_STATES, "read_only": 1, "insert_after": "sd_first_response_minutes"},
		{"fieldname": "sd_resolution_minutes", "fieldtype": "Float", "label": "Resolution (working min)", "read_only": 1, "precision": "2", "insert_after": "sd_first_response_sla"},
		{"fieldname": "sd_resolution_sla", "fieldtype": "Select", "label": "Resolution SLA", "options": SLA_STATES, "read_only": 1, "insert_after": "sd_resolution_minutes", "in_standard_filter": 1},
		# --- closure / reopen
		{"fieldname": "sd_closure_section", "fieldtype": "Section Break", "label": "Closure & Reopening", "insert_after": "sd_resolution_sla"},
		{"fieldname": "sd_resolved_on", "fieldtype": "Datetime", "label": "Resolved On", "read_only": 1, "insert_after": "sd_closure_section"},
		{"fieldname": "sd_closed_on", "fieldtype": "Datetime", "label": "Closed On", "read_only": 1, "insert_after": "sd_resolved_on"},
		{"fieldname": "sd_closure_cb", "fieldtype": "Column Break", "insert_after": "sd_closed_on"},
		{"fieldname": "sd_reopen_count", "fieldtype": "Int", "label": "Times Reopened", "read_only": 1, "default": "0", "insert_after": "sd_closure_cb"},
		{
			"fieldname": "sd_reopen_reason",
			"fieldtype": "Small Text",
			"label": "Reason For Reopening",
			"description": "Fill in before moving a resolved or closed ticket back to an open status.",
			"insert_after": "sd_reopen_count",
		},
	]
}

# Extra statuses: Paused category stops Helpdesk's own SLA clock.
STATUSES = (
	# name, category, customer label, color, order
	("Awaiting Requester", "Paused", "Awaiting Your Response", "Orange", 5),
	("Awaiting Approval", "Paused", "Awaiting Approval", "Purple", 6),
	("Awaiting Confirmation", "Paused", "Please Confirm Completion", "Cyan", 7),
)

# Fields on Helpdesk's ticket pages (Default template): portal form + agent sidebar.
TEMPLATE_FIELDS = (
	# fieldname, required, visible_to, editable_after_creation, url_method, placeholder
	("sd_service_category", 1, "Everyone", 0, "sibbc_servicedesk.api.portal_service_categories", "What do you need help with?"),
	("sd_expected_completion", 0, "Everyone", 0, None, "When do you need this by?"),
	("sd_service_department", 0, "Agents", 1, None, None),
	("sd_requesting_department", 0, "Agents", 1, None, None),
	("sd_operational_stage", 0, "Agents", 0, None, None),
)


def ensure_ticket_fields():
	create_custom_fields(TICKET_FIELDS, ignore_validate=True, update=True)


def ensure_ticket_statuses():
	for name, category, label_customer, color, order in STATUSES:
		if frappe.db.exists("HD Ticket Status", name):
			continue
		frappe.get_doc(
			{
				"doctype": "HD Ticket Status",
				"label_agent": name,
				"label_customer": label_customer,
				"category": category,
				"color": color,
				"order": order,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)


def ensure_template_fields(template: str = "Default"):
	if not frappe.db.exists("HD Ticket Template", template):
		return
	doc = frappe.get_doc("HD Ticket Template", template)
	present = {row.fieldname for row in doc.fields}
	added = False
	for fieldname, required, visible_to, editable, url_method, placeholder in TEMPLATE_FIELDS:
		if fieldname in present:
			continue
		doc.append(
			"fields",
			{
				"fieldname": fieldname,
				"required": required,
				"visible_to": visible_to,
				"editable_after_creation": editable,
				"url_method": url_method,
				"placeholder": placeholder,
			},
		)
		added = True
	if added:
		doc.flags.ignore_permissions = True
		doc.save()


def configure_helpdesk_settings():
	"""One-time HD Settings defaults for this site (run from a patch and after install)."""
	settings = frappe.get_single("HD Settings")
	settings.restrict_tickets_by_agent_group = 1
	if not settings.default_priority and frappe.db.exists("HD Ticket Priority", "Medium"):
		settings.default_priority = "Medium"
	settings.flags.ignore_permissions = True
	settings.flags.ignore_mandatory = True
	settings.save()
