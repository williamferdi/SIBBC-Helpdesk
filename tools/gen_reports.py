"""Generate Script Reports, Number Cards, Dashboard Charts and Workspaces (stdlib only).

Writes a tar stream to stdout; run like gen_doctypes.py (see tools/README.md). Report
logic lives in sibbc_servicedesk/reports/*; each generated report delegates to it.
Bump MODIFIED whenever a spec changes so `bench migrate` re-syncs the records.
"""

from __future__ import annotations

import io
import json
import sys
import tarfile

APP = "sibbc_servicedesk"
MODULE = "Service Desk"
MODULE_DIR = "service_desk"
CREATED = "2026-12-01 18:00:00.000000"
MODIFIED = "2026-12-02 17:00:00.000000"

SM, ADMIN, MGMT, HEAD, COORD, AGENT, APPROVER, FINANCE = (
	"System Manager", "Helpdesk Administrator", "Management Viewer", "Department Head",
	"Department Coordinator", "Agent", "Approver", "Helpdesk Finance",
)
MGMT_ROLES = [SM, ADMIN, MGMT, HEAD, COORD]
OPS_ROLES = MGMT_ROLES + [AGENT]
APPROVAL_ROLES = OPS_ROLES + [APPROVER, FINANCE]

STAGE = "Helpdesk Department Workflow Stage"
HANDOVER = "Helpdesk Department Handover Log"
APPROVAL = "Helpdesk Approval Log"
CLAR = "Helpdesk Clarification Log"
DELAY = "Helpdesk Delay Log"
ACTIVITY = "Helpdesk Activity Log"
REOPEN = "Helpdesk Ticket Reopen Log"

# ------------------------------------------------------------------ filters (JS literals)
LAST_MONTH = "frappe.datetime.add_months(frappe.datetime.get_today(), -1)"
TODAY = "frappe.datetime.get_today()"


def link(fieldname, label, doctype):
	return {"fieldname": fieldname, "label": label, "fieldtype": "Link", "options": doctype}


def select(fieldname, label, options):
	return {"fieldname": fieldname, "label": label, "fieldtype": "Select", "options": "\n" + "\n".join(options)}


FILTERS = {
	"from_date": {"fieldname": "from_date", "label": "From Date", "fieldtype": "Date"},
	"to_date": {"fieldname": "to_date", "label": "To Date", "fieldtype": "Date"},
	"department": link("department", "Department", "Helpdesk Department"),
	"requesting_department": link("requesting_department", "Requesting Department", "Helpdesk Department"),
	"from_department": link("from_department", "From Department", "Helpdesk Department"),
	"category": link("category", "Category", "Helpdesk Service Category"),
	"priority": link("priority", "Priority", "HD Ticket Priority"),
	"status": link("status", "Ticket Status", "HD Ticket Status"),
	"employee": link("employee", "Employee", "User"),
	"requester": {"fieldname": "requester", "label": "Requester (e-mail)", "fieldtype": "Data"},
	"approver": link("approver", "Approver", "User"),
	"ticket": link("ticket", "Ticket", "HD Ticket"),
	"sla": select("sla", "SLA", ["Within SLA", "Met", "Breached"]),
	"approval_type": select("approval_type", "Approval Type", ["Financial", "Purchase", "Technical", "Administrative", "Management"]),
	"approval_status": select("approval_status", "Approval Status", ["Pending", "Approved", "Rejected", "Returned for Clarification", "Cancelled"]),
	"approval_level": {"fieldname": "approval_level", "label": "Approval Level", "fieldtype": "Int"},
	"clarification_status": select("clarification_status", "Clarification Status", ["Pending", "Responded", "Cancelled"]),
	"clarification_category": select("clarification_category", "Clarification Category", [
		"Missing information", "Specification / design details", "Supporting document", "Location / access",
		"Budget / payment details", "Confirmation of requirement", "Other"]),
	"stage_status": select("stage_status", "Stage Status", ["Transfer Initiated", "Awaiting Acceptance", "Accepted", "Queued", "In Progress", "On Hold", "Completed", "Returned", "Cancelled"]),
	"transfer_type": select("transfer_type", "Transfer Type", ["Initial", "Transfer", "Return", "Reassignment", "Reopen"]),
	"handover_status": select("handover_status", "Handover Status", ["Pending", "Accepted", "Rejected", "Returned", "Cancelled"]),
	"activity_status": select("activity_status", "Activity Status", ["Pending", "In Progress", "On Hold", "Completed", "Cancelled"]),
	"delay_category": select("delay_category", "Delay Category", [
		"Approval pending", "Management approval", "Payment processing", "Material procurement", "Vendor delay",
		"Requester clarification", "Other department dependency", "Technical complexity", "Manpower shortage",
		"Incorrect assignment", "Other"]),
	"responsibility": select("responsibility", "Responsible Party", [
		"Service Department", "Assigned Employee", "Department Coordinator", "Approver", "Requester", "Vendor", "External Dependency"]),
	"dependency_type": select("dependency_type", "Internal / External", ["Internal", "External"]),
}

TICKET_F = ["from_date", "to_date", "department", "requesting_department", "category", "priority", "status", "employee", "requester", "sla"]
OPEN_F = ["department", "category", "priority", "status", "employee", "requester"]
STAGE_F = ["from_date", "to_date", "department", "stage_status", "employee", "ticket"]
HANDOVER_F = ["from_date", "to_date", "department", "from_department", "transfer_type", "handover_status", "ticket"]
APPROVAL_F = ["from_date", "to_date", "department", "approver", "approval_type", "approval_level", "approval_status", "sla", "ticket"]
CLAR_F = ["from_date", "to_date", "department", "requester", "employee", "clarification_category", "clarification_status", "sla", "ticket"]
DELAY_F = ["from_date", "to_date", "department", "delay_category", "responsibility", "dependency_type", "employee", "ticket"]
ACTIVITY_F = ["from_date", "to_date", "department", "employee", "activity_status", "ticket"]
NO_DATES = {"from_date", "to_date"}


def no_dates(keys):
	return [k for k in keys if k not in NO_DATES]


# drill: column fieldname -> (target report or "list:DocType", {filter: "@rowfield" | literal}, keep_dates)
R = {}


def report(n, name, ref, roles, filters, dated=True, drill=None):
	R[name] = {"no": n, "ref": ref, "roles": roles, "filters": filters, "dated": dated, "drill": drill or {}}


D = "@department"
report(1, "Department-wise Ticket Summary", STAGE, OPS_ROLES, TICKET_F, drill={
	"received": ("Daily Ticket Register", {"department": D}, True),
	"open": ("Open and Pending Ticket Report", {"department": D}, False),
	"overdue": ("Overdue Ticket Report", {"department": D}, False),
	"reopened": ("Reopened Ticket Report", {"department": D}, True)})
report(2, "Daily Ticket Register", STAGE, OPS_ROLES, TICKET_F)
report(3, "Open and Pending Ticket Report", STAGE, OPS_ROLES, OPEN_F, dated=False)
report(4, "Overdue Ticket Report", STAGE, OPS_ROLES, OPEN_F, dated=False)
report(5, "SLA Compliance Report", STAGE, OPS_ROLES, TICKET_F, drill={
	"res_breached": ("Daily Ticket Register", {"department": D, "sla": "Breached", "priority": "@priority"}, True),
	"open_overdue": ("Overdue Ticket Report", {"department": D, "priority": "@priority"}, False)})
report(6, "Average Working-Hour Resolution Report", STAGE, OPS_ROLES, TICKET_F)
report(7, "Department Delay Analysis", DELAY, MGMT_ROLES + [AGENT], DELAY_F, drill={
	"count": ("list:" + DELAY, {"department": D, "delay_category": "@delay_category"}, False)})
report(8, "Employee Performance Report", STAGE, MGMT_ROLES, ["from_date", "to_date", "department", "employee"], drill={
	"stages": ("Department Workflow Stage Register", {"employee": "@employee", "department": D}, True)})
report(9, "Ticket Activity Log", ACTIVITY, OPS_ROLES, ACTIVITY_F)
report(10, "Department Handover Report", HANDOVER, OPS_ROLES, HANDOVER_F)
report(11, "Priority-wise Ticket Report", STAGE, OPS_ROLES, ["from_date", "to_date", "department", "category"], drill={
	"received": ("Daily Ticket Register", {"priority": "@priority"}, True),
	"open": ("Open and Pending Ticket Report", {"priority": "@priority"}, False)})
report(12, "Monthly MIS Report", STAGE, MGMT_ROLES, ["from_date", "to_date", "department", "category", "priority"], dated=False)
report(13, "Reopened Ticket Report", REOPEN, OPS_ROLES, ["from_date", "to_date", "department", "category", "priority"])
report(14, "Category Analysis", STAGE, OPS_ROLES, ["from_date", "to_date", "department", "priority"], drill={
	"received": ("Daily Ticket Register", {"category": "@category"}, True),
	"open": ("Open and Pending Ticket Report", {"category": "@category"}, False)})
report(15, "Pending Approval Register", APPROVAL, APPROVAL_ROLES, no_dates(APPROVAL_F), dated=False)
report(16, "Approver-wise Delay Report", APPROVAL, APPROVAL_ROLES, APPROVAL_F, drill={
	"pending": ("Pending Approval Register", {"approver": "@approver"}, False)})
report(17, "Department-wise Approval Delay", APPROVAL, APPROVAL_ROLES, APPROVAL_F, drill={
	"pending": ("Pending Approval Register", {"department": D}, False)})
report(18, "Approval Level Analysis", APPROVAL, APPROVAL_ROLES, APPROVAL_F)
report(19, "Approval SLA Compliance", APPROVAL, APPROVAL_ROLES, APPROVAL_F)
report(20, "Approval Aging", APPROVAL, APPROVAL_ROLES, no_dates(APPROVAL_F), dated=False, drill={
	"total": ("Pending Approval Register", {"approver": "@approver"}, False)})
report(21, "Rejected and Returned Approval Report", APPROVAL, APPROVAL_ROLES, APPROVAL_F)
report(22, "Working-Hour Ticket Aging", STAGE, OPS_ROLES, OPEN_F, dated=False, drill={
	"total": ("Open and Pending Ticket Report", {"department": D}, False)})
report(23, "Actual Activity vs Waiting Time", STAGE, MGMT_ROLES, TICKET_F)
report(24, "Dependency Delay Report", DELAY, MGMT_ROLES, DELAY_F, drill={
	"count": ("list:" + DELAY, {"responsibility": "@responsibility", "dependency_type": "@dependency_type"}, False)})
report(25, "Employee Workload Report", STAGE, MGMT_ROLES, ["department", "employee"], dated=False, drill={
	"open_stages": ("Department Workflow Stage Register", {"employee": "@employee", "department": D}, False)})
report(26, "Department Workflow Stage Register", STAGE, OPS_ROLES, STAGE_F)
report(27, "Department Transfer Register", HANDOVER, OPS_ROLES, HANDOVER_F)
report(28, "Pending Transfer Report", HANDOVER, OPS_ROLES, ["department", "from_department", "transfer_type", "ticket"], dated=False)
report(29, "Department Acceptance Delay Report", HANDOVER, OPS_ROLES, HANDOVER_F, drill={
	"pending": ("Pending Transfer Report", {"department": D}, False),
	"received": ("Department Transfer Register", {"department": D}, True)})
report(30, "Department Queue Waiting Report", STAGE, OPS_ROLES, ["from_date", "to_date", "department", "employee"], drill={
	"in_queue": ("Department Workflow Stage Register", {"department": D, "stage_status": "Queued"}, False)})
report(31, "Department Execution Time Report", STAGE, OPS_ROLES, ["from_date", "to_date", "department", "employee"], drill={
	"completed": ("Department Workflow Stage Register", {"department": D, "stage_status": "Completed"}, True)})
report(32, "Department-wise Handover SLA Report", STAGE, OPS_ROLES, ["from_date", "to_date", "department"])
report(33, "Department Transfer Matrix", HANDOVER, OPS_ROLES, ["from_date", "to_date", "transfer_type"], drill={
	"total": ("Department Transfer Register", {"from_department": "@from_department"}, True)})
report(34, "Multi-Department Ticket History", STAGE, OPS_ROLES, TICKET_F)
report(35, "Repeated Transfer and Rework Report", STAGE, OPS_ROLES, TICKET_F)
report(36, "Requester Clarification Pending Register", CLAR, OPS_ROLES, no_dates(CLAR_F), dated=False)
report(37, "Requester-wise Average Response Time", CLAR, OPS_ROLES, CLAR_F, drill={
	"pending": ("Requester Clarification Pending Register", {"requester": "@requester"}, False)})
report(38, "Department-wise Clarification Waiting Time", CLAR, OPS_ROLES, CLAR_F, drill={
	"pending": ("Requester Clarification Pending Register", {"department": D}, False)})
report(39, "Agent-wise Clarification Requests", CLAR, OPS_ROLES, CLAR_F, drill={
	"pending": ("Requester Clarification Pending Register", {"employee": "@agent"}, False)})
report(40, "Requester Response SLA Compliance", CLAR, OPS_ROLES, CLAR_F)
report(41, "Clarification Aging Report", CLAR, OPS_ROLES, no_dates(CLAR_F), dated=False, drill={
	"total": ("Requester Clarification Pending Register", {"department": D}, False)})
report(42, "Repeated Clarification Requests Report", CLAR, OPS_ROLES, CLAR_F)

assert len(R) == 42, len(R)


def scrub(name: str) -> str:
	return name.replace(" ", "_").replace("-", "_").lower()


def report_json(name, spec):
	return {
		"add_total_row": 0,
		"add_translate_data": 0,
		"columns": [],
		"creation": CREATED,
		"disable_prepared_report_automation": 0,
		"disabled": 0,
		"docstatus": 0,
		"doctype": "Report",
		"filters": [],
		"idx": spec["no"],
		"is_standard": "Yes",
		"modified": MODIFIED,
		"modified_by": "Administrator",
		"module": MODULE,
		"name": name,
		"owner": "Administrator",
		"prepared_report": 0,
		"ref_doctype": spec["ref"],
		"report_name": name,
		"report_type": "Script Report",
		"roles": [{"role": r} for r in spec["roles"]],
		"timeout": 0,
	}


def report_py(name):
	return (
		"# Copyright (c) 2026, SIBBC and contributors\n"
		"# For license information, please see license.txt\n"
		"# Generated by tools/gen_reports.py; logic in sibbc_servicedesk/reports/.\n\n"
		"from sibbc_servicedesk.reports.registry import run\n\n\n"
		"def execute(filters=None):\n"
		f"\treturn run({name!r}, filters)\n"
	)


def report_js(name, spec):
	lines = []
	for key in spec["filters"]:
		f = dict(FILTERS[key])
		js = json.dumps(f)
		if spec["dated"] and key == "from_date":
			js = js[:-1] + f', "default": {LAST_MONTH}}}'
		if spec["dated"] and key == "to_date":
			js = js[:-1] + f', "default": {TODAY}}}'
		lines.append("\t\t" + js)
	drill = json.dumps(spec["drill"], indent=None)
	return f"""// Copyright (c) 2026, SIBBC and contributors
// Generated by tools/gen_reports.py (report {spec['no']} of spec §14).

frappe.query_reports[{json.dumps(name)}] = {{
	filters: [
{",\n".join(lines)}
	],
	formatter(value, row, column, data, default_formatter) {{
		const html = default_formatter(value, row, column, data);
		const drill = {drill}[column.fieldname];
		if (!drill || !data || !value) return html;
		const [target, map, keepDates] = drill;
		const opts = {{}};
		for (const [key, src] of Object.entries(map)) {{
			const v = typeof src === "string" && src.startsWith("@") ? data[src.slice(1)] : src;
			if (v === undefined || v === null || v === "" || String(v).startsWith("(")) continue;
			opts[key] = v;
		}}
		if (keepDates && frappe.query_report) {{
			const f = frappe.query_report.get_filter_values() || {{}};
			if (f.from_date) opts.from_date = f.from_date;
			if (f.to_date) opts.to_date = f.to_date;
		}}
		const qs = new URLSearchParams(opts).toString();
		const url = target.startsWith("list:")
			? `/app/${{frappe.router.slug(target.slice(5))}}?${{qs}}`
			: `/app/query-report/${{encodeURIComponent(target)}}?${{qs}}`;
		return `<a href="${{url}}" title="${{__("Show records")}}">${{html}}</a>`;
	}},
}};
"""


# ------------------------------------------------------------------ number cards / charts / workspaces
CARDS = [
	# name, label, method, color
	("SD Total Tickets", "Total Tickets", "total_tickets", "#5E64FF"),
	("SD Open Tickets", "Open Tickets", "open_tickets", "#ECAD4B"),
	("SD Resolved Tickets", "Resolved Tickets", "resolved_tickets", "#29CD42"),
	("SD Closed Tickets", "Closed Tickets", "closed_tickets", "#98D85B"),
	("SD Overdue Tickets", "Overdue Tickets", "overdue_tickets", "#FF5858"),
	("SD Awaiting Clarification", "Awaiting Requester Clarification", "awaiting_clarification", "#743EE2"),
	("SD Pending Approvals", "Pending Approvals", "pending_approvals", "#ECAD4B"),
	("SD Overdue Approvals", "Overdue Approvals", "overdue_approvals", "#FF5858"),
	("SD Pending Transfers", "Pending Department Transfers", "pending_transfers", "#ECAD4B"),
	("SD Unaccepted Handovers", "Unaccepted Handovers (past due)", "unaccepted_handovers", "#FF5858"),
	("SD Queue Backlog", "Department Queue Backlog", "queue_backlog", "#5E64FF"),
	("SD Avg Resolution Hours", "Avg Resolution (working h, 90 d)", "avg_resolution_hours", "#5E64FF"),
	("SD Avg Requester Response Hours", "Avg Requester Response (h, 90 d)", "avg_requester_response_hours", "#743EE2"),
	("SD Avg Approval Wait Hours", "Avg Approval Waiting (h, 90 d)", "avg_approval_wait_hours", "#743EE2"),
	("SD Avg Transfer Acceptance Hours", "Avg Transfer Acceptance (h, 90 d)", "avg_transfer_acceptance_hours", "#5E64FF"),
	("SD SLA Compliance", "Resolution SLA Compliance % (90 d)", "sla_compliance", "#29CD42"),
	("SD Reopen Percent", "Reopened % (90 d)", "reopen_percent", "#FF5858"),
	("SD Requester Satisfaction", "Requester Satisfaction /5 (90 d)", "requester_satisfaction", "#29CD42"),
	("SD New Today", "New Tickets Today", "new_today", "#5E64FF"),
	("SD Unassigned", "Unassigned Tickets", "unassigned", "#FF5858"),
	("SD Due Today", "Tickets Due Today", "due_today", "#ECAD4B"),
	("SD Approvals Due", "Approvals Due (today or earlier)", "approvals_due_today", "#ECAD4B"),
	("SD Activities In Progress", "Activities In Progress", "activities_in_progress", "#5E64FF"),
	("SD No Recent Update", "No Recent Update", "no_recent_update", "#FF5858"),
	("SD Pending Clarifications", "Pending Requester Clarifications", "pending_clarifications", "#743EE2"),
	("SD Waiting Materials", "Waiting For Vendor / Materials", "waiting_materials", "#ECAD4B"),
	("SD Awaiting Confirmation", "Awaiting Requester Confirmation", "awaiting_confirmation", "#29CD42"),
	("SD My Pending Approvals", "My Pending Approvals", "my_pending_approvals", "#ECAD4B"),
	("SD My Overdue Approvals", "My Overdue Approvals", "my_overdue_approvals", "#FF5858"),
]

CHARTS = [
	# name, report, chart type
	("SD Tickets by Department", "Department-wise Ticket Summary", "Bar"),
	("SD Delay by Responsibility", "Dependency Delay Report", "Donut"),
	("SD Monthly Trend", "Monthly MIS Report", "Line"),
	("SD Ticket Aging", "Working-Hour Ticket Aging", "Bar"),
	("SD Transfer Acceptance", "Department Acceptance Delay Report", "Bar"),
	("SD Approval Aging", "Approval Aging", "Bar"),
	("SD Clarification Aging", "Clarification Aging Report", "Bar"),
]


CARD_MODIFIED = "2026-12-09 13:00:00.000000"


def card_doctype(name):
	"""Frappe shows a Custom number card only to users who can read its document_type (an empty one
	hides it from everyone but System Managers), so each card names the record type it counts."""
	if "Approval" in name:
		return "Helpdesk Approval Log"
	if "Clarification" in name or "Requester Response" in name:
		return "Helpdesk Clarification Log"
	if "Activities" in name:
		return "Helpdesk Activity Log"
	if "Transfer" in name or "Handover" in name:
		return "Helpdesk Department Handover Log"
	return "Helpdesk Department Workflow Stage"


def card_json(name, label, method, color):
	return {
		"aggregate_function_based_on": "",
		"color": color,
		"creation": CREATED,
		"docstatus": 0,
		"doctype": "Number Card",
		"document_type": card_doctype(name),
		"dynamic_filters_json": "[]",
		"filters_json": "[]",
		"function": "Count",
		"idx": 0,
		"is_public": 1,
		"is_standard": 1,
		"label": label,
		"method": f"{APP}.dashboard.{method}",
		"modified": CARD_MODIFIED,
		"modified_by": "Administrator",
		"module": MODULE,
		"name": name,
		"owner": "Administrator",
		"show_full_number": 1,
		"show_percentage_stats": 0,
		"stats_time_interval": "Daily",
		"type": "Custom",
	}


def chart_json(name, report_name, kind):
	return {
		"chart_name": name,
		"chart_type": "Report",
		"creation": CREATED,
		"docstatus": 0,
		"doctype": "Dashboard Chart",
		"dynamic_filters_json": "{}",
		"filters_json": "{}",
		"idx": 0,
		"is_public": 1,
		"is_standard": 1,
		"modified": MODIFIED,
		"modified_by": "Administrator",
		"module": MODULE,
		"name": name,
		"number_of_groups": 0,
		"owner": "Administrator",
		"report_name": report_name,
		"roles": [],
		"time_interval": "Monthly",
		"timeseries": 0,
		"timespan": "Last Year",
		"type": kind,
		"use_report_chart": 1,
		"y_axis": [],
	}


REPORT_GROUPS = [
	("Tickets & SLA", [2, 3, 4, 5, 6, 11, 12, 13, 14, 22]),
	("Departments & Transfers", [1, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 10]),
	("Approvals", [15, 16, 17, 18, 19, 20, 21]),
	("Requester Clarifications", [36, 37, 38, 39, 40, 41, 42]),
	("Delays & Performance", [7, 24, 23, 8, 25, 9]),
]
BY_NO = {spec["no"]: name for name, spec in R.items()}
RECORDS = [
	("Workflow Stages", STAGE), ("Handovers", HANDOVER), ("Activities", ACTIVITY), ("Approvals", APPROVAL),
	("Clarifications", CLAR), ("Delay Log", DELAY), ("Escalation Log", "Helpdesk Escalation Log"),
	("Reopen Log", REOPEN), ("Closure Exceptions", "Helpdesk Closure Exception"),
]
SETUP = [
	("Service Desk Settings", "Helpdesk Service Desk Settings"), ("Working Calendars", "Helpdesk Working Calendar"),
	("Departments", "Helpdesk Department"), ("Employee Profiles", "Helpdesk Employee Profile"),
	("Service Categories", "Helpdesk Service Category"), ("SLA Rules", "Helpdesk SLA Rule"),
	("Escalation Rules", "Helpdesk Escalation Rule"),
]


def workspace_json(name, title, icon, roles, cards, charts, report_groups, doc_groups, seq):
	content = [{"id": f"h{seq}", "type": "header", "data": {"text": f'<span class="h4"><b>{title}</b></span>', "col": 12}}]
	for i, c in enumerate(cards):
		content.append({"id": f"n{seq}{i}", "type": "number_card", "data": {"number_card_name": c, "col": 3}})
	for i, c in enumerate(charts):
		content.append({"id": f"c{seq}{i}", "type": "chart", "data": {"chart_name": c, "col": 6}})
	links = []
	groups = [(label, [("Report", BY_NO[n]) for n in nums]) for label, nums in report_groups] + doc_groups
	for i, (label, items) in enumerate(groups):
		content.append({"id": f"k{seq}{i}", "type": "card", "data": {"card_name": label, "col": 4}})
		links.append({"hidden": 0, "is_query_report": 0, "label": label, "link_count": len(items), "onboard": 0, "type": "Card Break"})
		for kind, target in items:
			report_item = kind == "Report"
			links.append(
				{
					"hidden": 0,
					"is_query_report": 1 if report_item else 0,
					"label": target if report_item else dict((v, k) for k, v in RECORDS + SETUP).get(target, target),
					"link_count": 0,
					"link_to": target,
					"link_type": "Report" if report_item else "DocType",
					"onboard": 0,
					"type": "Link",
				}
			)
	return {
		"charts": [{"chart_name": c, "label": c.replace("SD ", "")} for c in charts],
		"content": json.dumps(content),
		"creation": CREATED,
		"custom_blocks": [],
		"docstatus": 0,
		"doctype": "Workspace",
		"for_user": "",
		"hide_custom": 0,
		"icon": icon,
		"idx": 0,
		"is_hidden": 0,
		"label": name,
		"links": links,
		"modified": MODIFIED,
		"modified_by": "Administrator",
		"module": MODULE,
		"name": name,
		"number_cards": [{"number_card_name": c, "label": next(l for n, l, *_ in CARDS if n == c)} for c in cards],
		"owner": "Administrator",
		"parent_page": "",
		"public": 1,
		"quick_lists": [],
		"roles": [{"role": r} for r in roles],
		"sequence_id": 50 + seq,
		"shortcuts": [],
		"title": name,
	}


DOC_RECORDS = [("Records", [("DocType", dt) for _, dt in RECORDS])]
DOC_SETUP = [("Setup", [("DocType", dt) for _, dt in SETUP])]

WORKSPACES = [
	workspace_json(
		"Service Desk", "Service Desk - Management Dashboard", "dashboard", MGMT_ROLES,
		["SD My Pending Approvals", "SD Total Tickets", "SD Open Tickets", "SD Resolved Tickets", "SD Closed Tickets", "SD Overdue Tickets",
		 "SD Awaiting Clarification", "SD Pending Approvals", "SD Overdue Approvals", "SD Pending Transfers",
		 "SD Unaccepted Handovers", "SD Queue Backlog", "SD Avg Resolution Hours", "SD Avg Requester Response Hours",
		 "SD Avg Approval Wait Hours", "SD Avg Transfer Acceptance Hours", "SD SLA Compliance", "SD Reopen Percent",
		 "SD Requester Satisfaction"],
		["SD Tickets by Department", "SD Delay by Responsibility", "SD Monthly Trend", "SD Ticket Aging"],
		REPORT_GROUPS, DOC_RECORDS + DOC_SETUP, 1,
	),
	workspace_json(
		"Service Desk Operations", "Service Desk - Operational Dashboard", "list", OPS_ROLES,
		["SD My Pending Approvals", "SD New Today", "SD Unassigned", "SD Due Today", "SD Overdue Tickets", "SD Pending Approvals", "SD Approvals Due",
		 "SD Activities In Progress", "SD No Recent Update", "SD Pending Transfers", "SD Pending Clarifications",
		 "SD Waiting Materials", "SD Awaiting Confirmation"],
		["SD Transfer Acceptance", "SD Clarification Aging"],
		[("Today's Work", [3, 4, 28, 15, 36, 26, 9]), ("Departments", [1, 29, 30, 31, 22])], DOC_RECORDS, 2,
	),
	workspace_json(
		"Service Desk Approvals", "Service Desk - Approvals", "approval", APPROVAL_ROLES,
		["SD My Pending Approvals", "SD My Overdue Approvals", "SD Pending Approvals", "SD Overdue Approvals",
		 "SD Avg Approval Wait Hours"],
		["SD Approval Aging"],
		[("Approval Reports", [15, 16, 17, 18, 19, 20, 21])],
		[("Records", [("DocType", APPROVAL)])], 3,
	),
]


# ------------------------------------------------------------------ emit


def add(tar, path, text):
	data = text.encode()
	info = tarfile.TarInfo(path)
	info.size = len(data)
	info.mode = 0o644
	info.mtime = 0
	tar.addfile(info, io.BytesIO(data))


def dump(obj):
	return json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main():
	base = f"{APP}/{MODULE_DIR}"
	with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
		for folder in ("report", "number_card", "dashboard_chart", "workspace"):
			add(tar, f"{base}/{folder}/__init__.py", "")
		for name, spec in R.items():
			s = scrub(name)
			p = f"{base}/report/{s}"
			add(tar, f"{p}/__init__.py", "")
			add(tar, f"{p}/{s}.json", dump(report_json(name, spec)))
			add(tar, f"{p}/{s}.py", report_py(name))
			add(tar, f"{p}/{s}.js", report_js(name, spec))
		for name, label, method, color in CARDS:
			s = scrub(name)
			add(tar, f"{base}/number_card/{s}/{s}.json", dump(card_json(name, label, method, color)))
		for name, report_name, kind in CHARTS:
			s = scrub(name)
			add(tar, f"{base}/dashboard_chart/{s}/{s}.json", dump(chart_json(name, report_name, kind)))
		for ws in WORKSPACES:
			s = scrub(ws["name"])
			add(tar, f"{base}/workspace/{s}/{s}.json", dump(ws))


if __name__ == "__main__":
	main()
