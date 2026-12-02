"""Generate DocType JSON for sibbc_servicedesk from compact specs (stdlib only).

Writes a tar stream to stdout containing, per DocType:
  sibbc_servicedesk/service_desk/doctype/<scrub>/{__init__.py,<scrub>.json,<scrub>.py}
Controllers (.py) are stubs; extract them with --skip-old-files so hand-written
controllers are never overwritten, and extract *.json normally. See tools/README.md.

Bump MODIFIED whenever a spec changes so `bench migrate` re-syncs the DocType.
"""

from __future__ import annotations

import io
import json
import sys
import tarfile

MODULE = "Service Desk"
APP = "sibbc_servicedesk"
CREATED = "2026-11-30 12:00:00.000000"
MODIFIED = "2026-12-02 14:00:00.000000"

# ---------------------------------------------------------------- roles / permissions
SM, ADMIN, MGMT, HEAD, COORD, AGENT, APPROVER, FINANCE = (
	"System Manager",
	"Helpdesk Administrator",
	"Management Viewer",
	"Department Head",
	"Department Coordinator",
	"Agent",
	"Approver",
	"Helpdesk Finance",
)
ALL_STAFF = (MGMT, HEAD, COORD, AGENT, APPROVER, FINANCE)


def perm(role, write=False, create=False, delete=False, permlevel=0):
	p = {
		"role": role,
		"read": 1,
		"report": 1 if permlevel == 0 else 0,
		"export": 1 if permlevel == 0 else 0,
		"print": 1 if permlevel == 0 else 0,
		"email": 1 if permlevel == 0 else 0,
		"share": 1 if write and permlevel == 0 else 0,
		"write": 1 if write else 0,
		"create": 1 if create else 0,
		"delete": 1 if delete else 0,
	}
	if permlevel:
		p["permlevel"] = permlevel
	return p


def master_perms():
	"""Configuration masters: admins manage, all staff read."""
	return [perm(SM, 1, 1, 1), perm(ADMIN, 1, 1, 1)] + [perm(r) for r in ALL_STAFF]


def single_perms():
	return [
		{"role": SM, "read": 1, "write": 1, "create": 1, "print": 1, "email": 1, "share": 1},
		{"role": ADMIN, "read": 1, "write": 1, "create": 1, "print": 1, "email": 1, "share": 1},
		{"role": MGMT, "read": 1},
	]


# ---------------------------------------------------------------- field DSL
_counter = {"sb": 0, "cb": 0, "tb": 0}


def f(fieldname, fieldtype, label=None, options=None, **kw):
	d = {"fieldname": fieldname, "fieldtype": fieldtype}
	if label:
		d["label"] = label
	if options is not None:
		d["options"] = options
	for k, v in kw.items():
		if isinstance(v, bool):
			v = 1 if v else 0
		d[k] = v
	return d


def sb(label=None, **kw):
	_counter["sb"] += 1
	return f(f"section_break_{_counter['sb']}", "Section Break", label, **kw)


def cb():
	_counter["cb"] += 1
	return f(f"column_break_{_counter['cb']}", "Column Break")


def tab(label):
	_counter["tb"] += 1
	return f(f"tab_break_{_counter['tb']}", "Tab Break", label)


WEEKDAYS = "Monday\nTuesday\nWednesday\nThursday\nFriday\nSaturday\nSunday"


def doctype(name, fields, *, autoname=None, istable=False, issingle=False, perms=None, title_field=None,
            search_fields=None, sort_field="modified", sort_order="DESC", track_changes=True, quick_entry=False,
            description=None, naming_rule=None, show_title_field_in_link=False):
	d = {
		"actions": [],
		"allow_rename": 0,
		"creation": CREATED,
		"doctype": "DocType",
		"editable_grid": 1 if istable else 0,
		"engine": "InnoDB",
		"field_order": [x["fieldname"] for x in fields],
		"fields": fields,
		"index_web_pages_for_search": 0,
		"links": [],
		"modified": MODIFIED,
		"modified_by": "Administrator",
		"module": MODULE,
		"name": name,
		"owner": "Administrator",
		"permissions": [] if istable else (perms if perms is not None else master_perms()),
		"sort_field": sort_field,
		"sort_order": sort_order,
		"states": [],
	}
	if istable:
		d["istable"] = 1
	else:
		d["track_changes"] = 1 if track_changes else 0
	if issingle:
		d["issingle"] = 1
	if autoname:
		d["autoname"] = autoname
		if naming_rule:
			d["naming_rule"] = naming_rule
		elif autoname.startswith("field:"):
			d["naming_rule"] = "By fieldname"
		elif autoname.startswith("format:"):
			d["naming_rule"] = "Expression"
		elif autoname == "hash":
			d["naming_rule"] = "Random"
	if title_field:
		d["title_field"] = title_field
		if show_title_field_in_link:
			d["show_title_field_in_link"] = 1
	if search_fields:
		d["search_fields"] = search_fields
	if quick_entry:
		d["quick_entry"] = 1
	if description:
		d["description"] = description
	return d


# ---------------------------------------------------------------- specs
SPECS = []

# ---- Working calendar (child tables first)
SPECS.append(doctype("Helpdesk Calendar Working Hours", [
	f("weekday", "Select", "Weekday", WEEKDAYS, reqd=True, in_list_view=True),
	f("start_time", "Time", "Start Time", reqd=True, in_list_view=True, default="09:00:00"),
	f("end_time", "Time", "End Time", reqd=True, in_list_view=True, default="17:00:00"),
], istable=True))

SPECS.append(doctype("Helpdesk Calendar Break", [
	f("weekday", "Select", "Applies To", "All Days\n" + WEEKDAYS, reqd=True, in_list_view=True, default="All Days"),
	f("start_time", "Time", "Start Time", reqd=True, in_list_view=True),
	f("end_time", "Time", "End Time", reqd=True, in_list_view=True),
	f("description", "Data", "Description", in_list_view=True),
], istable=True))

SPECS.append(doctype("Helpdesk Calendar Holiday", [
	f("holiday_date", "Date", "Date", reqd=True, in_list_view=True),
	f("description", "Data", "Description", in_list_view=True),
], istable=True))

SPECS.append(doctype("Helpdesk Calendar Special Day", [
	f("work_date", "Date", "Date", reqd=True, in_list_view=True),
	f("start_time", "Time", "Start Time", reqd=True, in_list_view=True, default="09:00:00"),
	f("end_time", "Time", "End Time", reqd=True, in_list_view=True, default="17:00:00"),
	f("description", "Data", "Description", in_list_view=True),
], istable=True))

SPECS.append(doctype("Helpdesk Calendar Override", [
	f("from_date", "Date", "From Date", reqd=True, in_list_view=True),
	f("to_date", "Date", "To Date", reqd=True, in_list_view=True),
	f("is_closed", "Check", "Closed (no working time)", in_list_view=True, default="0"),
	f("start_time", "Time", "Start Time", in_list_view=True, depends_on="eval:!doc.is_closed", mandatory_depends_on="eval:!doc.is_closed"),
	f("end_time", "Time", "End Time", in_list_view=True, depends_on="eval:!doc.is_closed", mandatory_depends_on="eval:!doc.is_closed"),
	f("description", "Data", "Description"),
], istable=True))

SPECS.append(doctype("Helpdesk Working Calendar", [
	f("calendar_name", "Data", "Calendar Name", reqd=True, unique=True, in_list_view=True),
	f("is_default", "Check", "Default Organisation Calendar", default="0", in_list_view=True),
	cb(),
	f("time_zone", "Data", "Time Zone", reqd=True, default="Asia/Kolkata"),
	f("enabled", "Check", "Enabled", default="1"),
	sb("Weekly Working Hours", description="Working windows per weekday. Days with no row are non-working."),
	f("working_hours", "Table", "Working Hours", "Helpdesk Calendar Working Hours"),
	sb("Breaks", description="Lunch or other breaks deducted from working time (none by default)."),
	f("breaks", "Table", "Breaks", "Helpdesk Calendar Break"),
	sb("Holidays"),
	f("holidays", "Table", "Holidays", "Helpdesk Calendar Holiday"),
	sb("Special Working Days", description="Working windows on days that are normally non-working."),
	f("special_days", "Table", "Special Working Days", "Helpdesk Calendar Special Day"),
	sb("Temporary Changes", description="Date ranges with different hours, or closed. Later rows win."),
	f("overrides", "Table", "Overrides", "Helpdesk Calendar Override"),
], autoname="field:calendar_name", sort_field="calendar_name", sort_order="ASC"))

# ---- Departments
SPECS.append(doctype("Helpdesk Department Member", [
	f("user", "Link", "User", "User", reqd=True, in_list_view=True),
	f("full_name", "Data", "Full Name", fetch_from="user.full_name", read_only=True, in_list_view=True),
	f("member_role", "Select", "Role in Department", "Agent\nCoordinator\nHead\nApprover\nMember", reqd=True, in_list_view=True, default="Agent"),
], istable=True))

SPECS.append(doctype("Helpdesk Department", [
	f("department_name", "Data", "Department Name", reqd=True, unique=True, in_list_view=True),
	f("department_code", "Data", "Code", in_list_view=True),
	f("is_service_department", "Check", "Service Department", default="0", in_list_view=True, in_standard_filter=True,
	  description="Departments that receive and process tickets (IT, Civil, Maintenance, Printing, Media, Payments)."),
	f("disabled", "Check", "Disabled", default="0"),
	cb(),
	f("hd_team", "Link", "Helpdesk Team", "HD Team", depends_on="is_service_department",
	  description="Helpdesk team that receives this department's tickets."),
	f("calendar", "Link", "Working Calendar", "Helpdesk Working Calendar",
	  description="Leave empty to use the organisation default calendar."),
	f("is_financial", "Check", "Handles Financial Information", default="0",
	  description="Restricts financial fields of this department's records to Helpdesk Finance."),
	sb("Responsibility"),
	f("department_head", "Link", "Department Head", "User"),
	f("head_name", "Data", "Head Name", fetch_from="department_head.full_name", read_only=True),
	cb(),
	f("coordinator", "Link", "Primary Coordinator", "User"),
	f("coordinator_name", "Data", "Coordinator Name", fetch_from="coordinator.full_name", read_only=True),
	sb("Members"),
	f("members", "Table", "Members", "Helpdesk Department Member"),
	sb("Department SLA Targets (working hours)", depends_on="is_service_department",
	   description="Defaults for this department; Helpdesk SLA Rules can override per priority/category."),
	f("acceptance_sla_hours", "Float", "Transfer Acceptance Target", default="4"),
	f("queue_sla_hours", "Float", "Queue Waiting Target", default="8"),
	cb(),
	f("processing_sla_hours", "Float", "Processing Target", default="16"),
	f("handover_sla_hours", "Float", "Handover Acceptance Target", default="4"),
], autoname="field:department_name", sort_field="department_name", sort_order="ASC", search_fields="department_code"))

# ---- Employee profile
SPECS.append(doctype("Helpdesk Employee Profile", [
	f("employee_id", "Data", "Employee ID", reqd=True, unique=True, in_list_view=True),
	f("user", "Link", "User", "User", reqd=True, unique=True, in_list_view=True, search_index=True),
	f("full_name", "Data", "Full Name", fetch_from="user.full_name", fetch_if_empty=True, in_list_view=True),
	cb(),
	f("department", "Link", "Department", "Helpdesk Department", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True),
	f("designation", "Data", "Designation"),
	f("phone", "Data", "Phone", options="Phone"),
	f("is_active", "Check", "Active", default="1", in_standard_filter=True),
], autoname="field:employee_id", title_field="full_name", show_title_field_in_link=True,
	search_fields="full_name,user,department", sort_field="employee_id", sort_order="ASC"))

# ---- Service categories
SPECS.append(doctype("Helpdesk Category Route Step", [
	f("department", "Link", "Department", "Helpdesk Department", reqd=True, in_list_view=True),
	f("stage_type", "Select", "Stage Type",
	  "Processing\nQuality Check\nApproval\nRequester Confirmation\nHandover\nProduction\nDesign", default="Processing",
	  in_list_view=True),
	f("is_mandatory", "Check", "Mandatory", default="1", in_list_view=True),
], istable=True))

SPECS.append(doctype("Helpdesk Service Category", [
	f("category_name", "Data", "Category Name", reqd=True, unique=True, in_list_view=True),
	f("parent_category", "Link", "Parent Category", "Helpdesk Service Category", in_list_view=True, in_standard_filter=True,
	  description="Set for a subcategory."),
	f("is_group", "Check", "Is Category Group", default="0"),
	cb(),
	f("service_department", "Link", "Service Department", "Helpdesk Department", in_list_view=True, in_standard_filter=True),
	f("default_priority", "Link", "Default Priority", "HD Ticket Priority"),
	f("hd_ticket_type", "Link", "Helpdesk Ticket Type", "HD Ticket Type"),
	f("disabled", "Check", "Disabled", default="0"),
	sb("Workflow"),
	f("default_route", "Table", "Default Department Route", "Helpdesk Category Route Step",
	  description="Ordered departments a ticket of this category normally passes through."),
	f("requires_approval", "Check", "Requires Approval", default="0"),
	f("approval_type", "Select", "Approval Type", "\nFinancial\nPurchase\nTechnical\nAdministrative\nManagement",
	  depends_on="requires_approval"),
	f("description", "Small Text", "Description"),
], autoname="field:category_name", sort_field="category_name", sort_order="ASC"))

# ---- SLA rules
SPECS.append(doctype("Helpdesk SLA Rule", [
	f("rule_name", "Data", "Rule Name", reqd=True, unique=True, in_list_view=True),
	f("enabled", "Check", "Enabled", default="1", in_list_view=True),
	cb(),
	f("description", "Small Text", "Description"),
	sb("Applies To", description="Empty means 'any'. The most specific enabled rule wins (category > department > priority)."),
	f("priority", "Link", "Priority", "HD Ticket Priority", in_list_view=True, in_standard_filter=True),
	cb(),
	f("service_department", "Link", "Service Department", "Helpdesk Department", in_list_view=True, in_standard_filter=True),
	cb(),
	f("category", "Link", "Category", "Helpdesk Service Category", in_standard_filter=True),
	sb("Targets (working hours)"),
	f("first_response_hours", "Float", "First Response", default="4"),
	f("resolution_hours", "Float", "Resolution", default="24"),
	f("acceptance_hours", "Float", "Department Acceptance",
	  description="Empty or 0 = use the department's target."),
	f("processing_hours", "Float", "Department Processing",
	  description="Empty or 0 = use the department's target."),
	cb(),
	f("approval_hours", "Float", "Approval Decision", default="4"),
	f("clarification_hours", "Float", "Requester Clarification Response", default="8"),
	f("final_handover_hours", "Float", "Final Handover / Requester Confirmation", default="8"),
	f("warning_percent", "Percent", "Warn At (% of target elapsed)", default="80"),
], autoname="field:rule_name", sort_field="rule_name", sort_order="ASC"))

# ---- Settings (single)
SPECS.append(doctype("Helpdesk Service Desk Settings", [
	f("default_calendar", "Link", "Default Working Calendar", "Helpdesk Working Calendar"),
	f("default_sla_rule", "Link", "Fallback SLA Rule", "Helpdesk SLA Rule"),
	cb(),
	f("pause_sla_on_clarification", "Check", "Pause Department SLA While Waiting For Requester", default="1"),
	f("pause_sla_on_approval", "Check", "Pause Department SLA While Waiting For Approval", default="1"),
	f("pause_sla_on_vendor", "Check", "Pause Department SLA While Waiting For Vendor / Material", default="1",
	  description="Paused time is excluded from department execution and ticket resolution time but is "
	              "always recorded (Timer Events, Delay Logs). Manual / internal holds are never excluded."),
	sb("Reminders & Alerts"),
	f("reminder_before_due_hours", "Float", "Reminder Before Due (working hours)", default="1"),
	f("no_update_alert_hours", "Float", "Flag Tickets With No Update After (working hours)", default="16"),
	cb(),
	f("rework_alert_count", "Int", "Flag Repeated Returns / Transfers At Count", default="2"),
	f("escalation_enabled", "Check", "Escalations Enabled", default="1"),
	sb("Incoming E-mail"),
	f("ignored_sender_addresses", "Small Text", "Ignored Sender Addresses",
	  description="One per line: a full address (help@example.com) or a whole domain (@example.com). "
	              "Mail from these senders never becomes a ticket; it is parked as Unhandled Email "
	              "(e.g. the old Spiceworks helpdesk, Google account alerts)."),
	sb("Performance Targets"),
	f("target_sla_compliance", "Percent", "SLA Compliance Target", default="95"),
	f("target_first_response", "Percent", "First Response Compliance Target", default="95"),
	cb(),
	f("target_reopen_percent", "Percent", "Reopened Tickets Below", default="5"),
	f("target_satisfaction", "Float", "Requester Satisfaction Target (out of 5)", default="4.5"),
], issingle=True, perms=single_perms()))


def log_perms(*writers):
	"""System-written audit records: staff read, nobody edits; only System Manager deletes."""
	perms = [perm(SM, write=False, delete=True)]
	perms += [perm(r) for r in (ADMIN, MGMT, HEAD, COORD, AGENT) if r not in writers]
	perms += [perm(r, write=True, create=True) for r in writers]
	return perms


# ---- Ticket reopen history (Phase 2)
SPECS.append(doctype("Helpdesk Ticket Reopen Log", [
	f("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True, read_only=True),
	f("reopen_number", "Int", "Reopen #", in_list_view=True, read_only=True),
	f("source", "Select", "Source", "Agent\nRequester Reply\nAPI", in_list_view=True, in_standard_filter=True, read_only=True),
	cb(),
	f("reopened_on", "Datetime", "Reopened On", reqd=True, in_list_view=True, read_only=True, search_index=True),
	f("reopened_by", "Data", "Reopened By", read_only=True),
	sb("Reason"),
	f("reason", "Small Text", "Reason", reqd=True, read_only=True),
	sb("Before Reopening"),
	f("previous_status", "Data", "Previous Status", read_only=True),
	f("previous_resolved_on", "Datetime", "Previously Resolved On", read_only=True),
	cb(),
	f("previous_closed_on", "Datetime", "Previously Closed On", read_only=True),
	f("previous_resolution_minutes", "Float", "Previous Resolution (working min)", read_only=True, precision="2"),
], autoname="format:REOPEN-{YYYY}-{#####}", perms=log_perms(), sort_field="reopened_on", title_field="ticket"))

# ---- Authorised closure exception (Phase 2)
SPECS.append(doctype("Helpdesk Closure Exception", [
	f("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True, set_only_once=True),
	f("status", "Select", "Status", "Pending\nApproved\nRejected\nCancelled", default="Pending", reqd=True, in_list_view=True, in_standard_filter=True, read_only=True),
	cb(),
	f("service_department", "Link", "Service Department", "Helpdesk Department", fetch_from="ticket.sd_service_department", read_only=True, in_standard_filter=True),
	f("requested_by", "Link", "Requested By", "User", read_only=True),
	f("requested_on", "Datetime", "Requested On", read_only=True),
	sb("Justification"),
	f("reason", "Small Text", "Reason", reqd=True, set_only_once=True),
	f("open_items", "Code", "Open Items When Requested", options="JSON", read_only=True),
	sb("Decision"),
	f("decided_by", "Link", "Decided By", "User", read_only=True),
	f("decided_on", "Datetime", "Decided On", read_only=True),
	cb(),
	f("decision_remarks", "Small Text", "Decision Remarks"),
], autoname="format:CLX-{YYYY}-{#####}", perms=[
	perm(SM, 1, 1, 1), perm(ADMIN, 1, 1), perm(HEAD, 1, 1), perm(COORD, 1, 1), perm(AGENT, 1, 1), perm(MGMT),
], sort_field="modified", title_field="ticket"))


# ================================================================ Phase 3: workflow tracking
STAGE_STATUSES = "Transfer Initiated\nAwaiting Acceptance\nAccepted\nQueued\nIn Progress\nOn Hold\nCompleted\nReturned\nCancelled"
STAGE_TYPES = "Processing\nDesign\nProduction\nQuality Check\nRework\nDelivery"
DELAY_CATEGORIES = (
	"Approval pending\nManagement approval\nPayment processing\nMaterial procurement\nVendor delay\n"
	"Requester clarification\nOther department dependency\nTechnical complexity\nManpower shortage\n"
	"Incorrect assignment\nOther"
)
SLA_STATE = "\nWithin SLA\nMet\nBreached"
RESPONSIBILITY = "Service Department\nAssigned Employee\nDepartment Coordinator\nApprover\nRequester\nVendor\nExternal Dependency"


def ro(fieldname, fieldtype, label, options=None, **kw):
	return f(fieldname, fieldtype, label, options, read_only=True, **kw)


def mins(fieldname, label, **kw):
	return ro(fieldname, "Float", label, precision="2", **kw)


# ---- Department workflow stage (one per department visit; spec §5.1)
SPECS.append(doctype("Helpdesk Department Workflow Stage", [
	ro("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True),
	ro("stage_number", "Int", "Stage #", in_list_view=True),
	f("stage_type", "Select", "Stage Type", STAGE_TYPES, default="Processing"),
	f("is_mandatory", "Check", "Mandatory For Closure", default="1"),
	cb(),
	ro("status", "Select", "Status", STAGE_STATUSES, default="Awaiting Acceptance", in_list_view=True, in_standard_filter=True, search_index=True),
	ro("department", "Link", "Current Department", "Helpdesk Department", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True),
	ro("previous_department", "Link", "Previous Department", "Helpdesk Department"),
	ro("next_department", "Link", "Next Department", "Helpdesk Department"),
	sb("People"),
	ro("assigned_employee", "Link", "Assigned Employee", "User", in_standard_filter=True, search_index=True),
	ro("coordinator", "Link", "Department Coordinator", "User"),
	cb(),
	ro("department_head", "Link", "Department Head", "User"),
	ro("inbound_handover", "Link", "Inbound Handover", "Helpdesk Department Handover Log"),
	ro("rework_count", "Int", "Returns / Rework Count"),
	tab("Timeline"),
	sb("Timestamps", description="Set by workflow actions; never edited."),
	ro("transfer_initiated_on", "Datetime", "Transfer Initiated"),
	ro("received_on", "Datetime", "Department Received"),
	ro("accepted_on", "Datetime", "Accepted"),
	ro("work_started_on", "Datetime", "Work Started"),
	cb(),
	ro("work_completed_on", "Datetime", "Work Completed"),
	ro("handover_initiated_on", "Datetime", "Handover Initiated"),
	ro("handover_accepted_on", "Datetime", "Handover Accepted"),
	ro("ended_on", "Datetime", "Stage Ended", description="Completed, returned or cancelled."),
	sb("Working Minutes"),
	mins("transfer_wait_minutes", "Transfer Acceptance Wait"),
	mins("queue_wait_minutes", "Queue Wait"),
	mins("execution_minutes", "Execution (excl. pauses)"),
	mins("paused_minutes", "Paused (approval / clarification / vendor)"),
	cb(),
	mins("handover_wait_minutes", "Handover Wait"),
	mins("total_minutes", "Total Stage"),
	mins("delay_minutes", "Department Delay", in_list_view=True),
	ro("last_computed_on", "Datetime", "Last Computed"),
	sb("Stage SLA"),
	ro("acceptance_target_hours", "Float", "Acceptance Target (h)"),
	ro("queue_target_hours", "Float", "Queue Target (h)"),
	ro("processing_target_hours", "Float", "Processing Target (h)"),
	cb(),
	ro("acceptance_due", "Datetime", "Acceptance Due"),
	ro("acceptance_sla", "Select", "Acceptance SLA", SLA_STATE, in_standard_filter=True),
	ro("processing_sla", "Select", "Processing SLA", SLA_STATE, in_standard_filter=True),
	tab("Notes"),
	f("delay_category", "Select", "Delay Category", "\n" + DELAY_CATEGORIES),
	f("delay_reason", "Small Text", "Delay Reason"),
	f("completion_remarks", "Small Text", "Completion Remarks"),
	f("handover_remarks", "Small Text", "Handover Remarks"),
	f("attachment", "Attach", "Attachment"),
], autoname="format:WS-{YYYY}-{#####}", perms=[
	perm(SM, 1, 0, 1), perm(ADMIN, 1), perm(HEAD, 1), perm(COORD, 1), perm(AGENT, 1), perm(MGMT), perm(APPROVER),
], sort_field="creation", title_field="ticket"))

# ---- Handover / transfer log (spec §5.2)
SPECS.append(doctype("Helpdesk Department Handover Log", [
	ro("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True),
	ro("transfer_type", "Select", "Type", "Transfer\nReturn\nReassignment\nInitial\nReopen", in_list_view=True, in_standard_filter=True),
	ro("status", "Select", "Status", "Pending\nAccepted\nRejected\nReturned\nCancelled", default="Pending", in_list_view=True, in_standard_filter=True, search_index=True),
	cb(),
	ro("from_department", "Link", "From Department", "Helpdesk Department", in_list_view=True, in_standard_filter=True),
	ro("to_department", "Link", "To Department", "Helpdesk Department", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True),
	ro("from_stage", "Link", "From Stage", "Helpdesk Department Workflow Stage"),
	ro("to_stage", "Link", "To Stage", "Helpdesk Department Workflow Stage"),
	sb("Transfer"),
	ro("requested_by", "Link", "Transfer Requested By", "User"),
	ro("transfer_on", "Datetime", "Transfer Timestamp", search_index=True),
	ro("receiving_coordinator", "Link", "Receiving Coordinator", "User"),
	cb(),
	ro("accepted_by", "Link", "Accepted / Decided By", "User"),
	ro("accepted_on", "Datetime", "Acceptance Timestamp"),
	ro("acceptance_due", "Datetime", "Acceptance Due"),
	sb("Timing"),
	mins("acceptance_wait_minutes", "Working Time Awaiting Acceptance"),
	cb(),
	ro("acceptance_sla", "Select", "Acceptance SLA", SLA_STATE),
	sb("Remarks"),
	ro("handover_remarks", "Small Text", "Handover Remarks"),
	ro("rejection_reason", "Small Text", "Rejection / Return Reason"),
], autoname="format:HO-{YYYY}-{#####}", perms=log_perms(), sort_field="creation", title_field="ticket"))

# ---- Activity log (spec §8)
SPECS.append(doctype("Helpdesk Activity Log", [
	f("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True, set_only_once=True),
	f("stage", "Link", "Workflow Stage", "Helpdesk Department Workflow Stage", search_index=True, set_only_once=True,
	  description="Defaults to the ticket's current stage."),
	ro("department", "Link", "Department", "Helpdesk Department", in_list_view=True, in_standard_filter=True),
	cb(),
	ro("status", "Select", "Status", "Pending\nIn Progress\nCompleted\nOn Hold\nCancelled", default="Pending", in_list_view=True, in_standard_filter=True, search_index=True),
	f("assigned_employee", "Link", "Assigned Employee", "User", in_standard_filter=True, search_index=True),
	f("estimated_hours", "Float", "Estimated Duration (working h)"),
	sb("Activity"),
	f("activity_category", "Select", "Activity Category",
	  "Design\nProduction\nPrinting\nInstallation\nRepair\nInspection\nProcurement\nQuality Check\nDocumentation\nDelivery\nCoordination\nOther",
	  reqd=True, in_list_view=True, in_standard_filter=True),
	f("description", "Small Text", "Activity Description", reqd=True),
	sb("Timing"),
	ro("start_on", "Datetime", "Start"),
	ro("end_on", "Datetime", "End"),
	cb(),
	mins("working_minutes", "Working Minutes (excl. holds)", in_list_view=True),
	mins("paused_minutes", "On Hold (working min)"),
	ro("overrun", "Check", "Exceeded Estimate", in_standard_filter=True),
	sb("Handover"),
	f("handover_required", "Check", "Handover Required"),
	f("next_department", "Link", "Next Department", "Helpdesk Department", depends_on="handover_required"),
	sb("Notes"),
	f("delay_reason", "Small Text", "Delay Reason"),
	f("remarks", "Small Text", "Remarks"),
	f("attachment", "Attach", "Attachment"),
], autoname="format:ACT-{YYYY}-{#####}", perms=[
	perm(SM, 1, 1, 1), perm(ADMIN, 1, 1), perm(HEAD, 1, 1), perm(COORD, 1, 1), perm(AGENT, 1, 1), perm(MGMT),
], sort_field="creation", title_field="description"))

# ---- Delay log (spec §9)
SPECS.append(doctype("Helpdesk Delay Log", [
	f("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True),
	f("stage", "Link", "Workflow Stage", "Helpdesk Department Workflow Stage", search_index=True),
	f("activity", "Link", "Activity", "Helpdesk Activity Log"),
	f("department", "Link", "Department", "Helpdesk Department", in_list_view=True, in_standard_filter=True, search_index=True),
	cb(),
	ro("status", "Select", "Status", "Open\nClosed", default="Open", in_list_view=True, in_standard_filter=True, search_index=True),
	f("delay_category", "Select", "Delay Category", DELAY_CATEGORIES, reqd=True, in_list_view=True, in_standard_filter=True),
	f("responsibility", "Select", "Responsible Party", RESPONSIBILITY, reqd=True, in_standard_filter=True),
	f("dependency_type", "Select", "Internal / External", "Internal\nExternal", reqd=True, default="Internal", in_standard_filter=True),
	f("responsible_employee", "Link", "Responsible Employee", "User"),
	sb("Period"),
	f("start_on", "Datetime", "Delay Start", reqd=True),
	f("end_on", "Datetime", "Delay End"),
	cb(),
	mins("working_minutes", "Working Delay Minutes", in_list_view=True),
	ro("source", "Select", "Source", "Manual\nAutomatic", default="Manual"),
	ro("source_rule", "Data", "Detected By"),
	ro("reference_doctype", "Link", "Reference Type", "DocType"),
	ro("reference_name", "Dynamic Link", "Reference", "reference_doctype"),
	sb("Action"),
	f("corrective_action", "Small Text", "Corrective Action"),
	f("remarks", "Small Text", "Remarks"),
], autoname="format:DL-{YYYY}-{#####}", perms=[
	perm(SM, 1, 1, 1), perm(ADMIN, 1, 1), perm(HEAD, 1, 1), perm(COORD, 1, 1), perm(AGENT, 1, 1), perm(MGMT),
], sort_field="creation", title_field="delay_category"))

# ---- Pause / resume events (never edited; execution time excludes paused intervals)
SPECS.append(doctype("Helpdesk Timer Event", [
	ro("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True),
	ro("scope", "Select", "Scope", "Stage\nActivity", reqd=True, in_list_view=True),
	ro("stage", "Link", "Workflow Stage", "Helpdesk Department Workflow Stage", search_index=True),
	ro("activity", "Link", "Activity", "Helpdesk Activity Log", search_index=True),
	cb(),
	ro("event", "Select", "Event", "Pause\nResume", reqd=True, in_list_view=True),
	ro("event_on", "Datetime", "Timestamp", reqd=True, in_list_view=True),
	ro("reason", "Select", "Reason", "Requester Clarification\nApproval\nVendor / Material\nManual Hold\nOther", in_list_view=True),
	ro("recorded_by", "Link", "Recorded By", "User"),
	sb(),
	ro("remarks", "Small Text", "Remarks"),
	ro("reference_doctype", "Link", "Source Type", "DocType"),
	ro("reference_name", "Dynamic Link", "Source", "reference_doctype"),
], autoname="format:TE-{YYYY}-{######}", perms=log_perms(), sort_field="event_on", sort_order="ASC"))


# ================================================================ Phase 4: approvals, clarifications, escalation
FOLLOW_UP = [
	sb("Reminders & Escalation", collapsible=True),
	ro("reminder_count", "Int", "Reminders Sent"),
	ro("last_reminder_on", "Datetime", "Last Reminder"),
	cb(),
	ro("escalation_level", "Int", "Escalation Level"),
	ro("last_escalated_on", "Datetime", "Last Escalated"),
]

# ---- Approval log (spec §6): one record per request and level; never overwritten
SPECS.append(doctype("Helpdesk Approval Log", [
	f("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True, set_only_once=True),
	ro("stage", "Link", "Workflow Stage", "Helpdesk Department Workflow Stage", search_index=True),
	f("approval_reference", "Data", "Approval Reference", description="External reference (PO, note sheet, file no.)"),
	cb(),
	ro("status", "Select", "Status", "Pending\nApproved\nRejected\nReturned for Clarification\nCancelled", default="Pending",
	   in_list_view=True, in_standard_filter=True, search_index=True),
	f("approval_type", "Select", "Approval Type", "Financial\nPurchase\nTechnical\nAdministrative\nManagement", reqd=True,
	  in_list_view=True, in_standard_filter=True, set_only_once=True),
	f("approval_level", "Int", "Approval Level", default="1", in_standard_filter=True, set_only_once=True),
	sb("Parties"),
	f("requesting_department", "Link", "Requesting Department", "Helpdesk Department", in_standard_filter=True, set_only_once=True),
	ro("requesting_employee", "Link", "Requesting Employee", "User"),
	cb(),
	f("approver", "Link", "Approver", "User", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True, set_only_once=True),
	f("approver_department", "Link", "Approver Department", "Helpdesk Department", in_standard_filter=True, set_only_once=True),
	sb("Request"),
	f("request_details", "Small Text", "What Needs Approval", reqd=True, set_only_once=True),
	f("amount", "Currency", "Amount", permlevel=1, set_only_once=True),
	f("supporting_document", "Attach", "Supporting Document"),
	sb("Timing (working hours)"),
	ro("requested_on", "Datetime", "Requested On", search_index=True),
	ro("due_on", "Datetime", "Due On", search_index=True),
	ro("decided_on", "Datetime", "Decision On"),
	cb(),
	ro("sla_target_hours", "Float", "Approval SLA Target (h)"),
	mins("pending_minutes", "Working Minutes Pending / Taken", in_list_view=True),
	mins("delay_minutes", "Approval Delay (beyond SLA)"),
	ro("sla_state", "Select", "SLA", SLA_STATE, in_standard_filter=True),
	sb("Decision"),
	f("approver_remarks", "Small Text", "Approver Remarks"),
	f("delay_reason", "Small Text", "Delay Reason"),
	sb("Resubmission History"),
	ro("previous_approval", "Link", "Resubmission Of", "Helpdesk Approval Log"),
	ro("resubmission_count", "Int", "Resubmission #"),
	ro("cancel_reason", "Small Text", "Cancellation Reason"),
	*FOLLOW_UP,
], autoname="format:APR-{YYYY}-{#####}", perms=[
	perm(SM, 1, 1, 1), perm(ADMIN, 1, 1), perm(HEAD, 1, 1), perm(COORD, 1, 1), perm(AGENT, 1, 1), perm(APPROVER, 1),
	perm(MGMT), perm(FINANCE, 1),
	perm(SM, 1, permlevel=1), perm(ADMIN, 1, permlevel=1), perm(FINANCE, 1, permlevel=1), perm(APPROVER, permlevel=1),
], sort_field="creation", title_field="request_details"))

# ---- Requester clarification log (spec §7)
SPECS.append(doctype("Helpdesk Clarification Log", [
	f("ticket", "Link", "Ticket", "HD Ticket", reqd=True, in_list_view=True, in_standard_filter=True, search_index=True, set_only_once=True),
	ro("stage", "Link", "Workflow Stage", "Helpdesk Department Workflow Stage", search_index=True),
	ro("department", "Link", "Department", "Helpdesk Department", in_standard_filter=True, search_index=True),
	cb(),
	ro("status", "Select", "Status", "Pending\nResponded\nCancelled", default="Pending", in_list_view=True, in_standard_filter=True, search_index=True),
	f("clarification_category", "Select", "Clarification Category",
	  "Missing information\nSpecification / design details\nSupporting document\nLocation / access\nBudget / payment details\nConfirmation of requirement\nOther",
	  reqd=True, in_list_view=True, in_standard_filter=True, set_only_once=True),
	sb("Request"),
	ro("requested_by", "Link", "Requested By", "User", in_standard_filter=True, search_index=True),
	f("requested_from", "Data", "Requested From", options="Email", description="Defaults to the ticket's requester.", set_only_once=True),
	ro("requested_on", "Datetime", "Requested On", search_index=True),
	f("description", "Text", "Clarification Needed", reqd=True, set_only_once=True),
	sb("Response"),
	ro("response_on", "Datetime", "Response On"),
	ro("response", "Text", "Requester Response"),
	ro("response_communication", "Link", "Response Message", "Communication"),
	f("response_attachment", "Attach", "Supporting Attachment"),
	sb("Timing (working hours)"),
	ro("due_on", "Datetime", "Response Due", search_index=True),
	ro("sla_target_hours", "Float", "Response SLA (h)"),
	cb(),
	mins("response_minutes", "Working Minutes To Respond / Pending Age", in_list_view=True),
	ro("sla_state", "Select", "Response SLA", SLA_STATE, in_standard_filter=True),
	f("delay_reason", "Small Text", "Delay Reason"),
	ro("cancel_reason", "Small Text", "Cancellation Reason"),
	*FOLLOW_UP,
], autoname="format:CLR-{YYYY}-{#####}", perms=[
	perm(SM, 1, 1, 1), perm(ADMIN, 1, 1), perm(HEAD, 1, 1), perm(COORD, 1, 1), perm(AGENT, 1, 1), perm(MGMT),
], sort_field="creation", title_field="description"))

ESCALATION_TRIGGERS = (
	"Transfer Not Accepted\nAccepted Not Started\nExcessive Queue Waiting\nProcessing SLA Breach\n"
	"Activity Over Estimate\nHandover Overdue\nApproval Due Soon\nApproval Overdue\nClarification Due Soon\n"
	"Clarification Overdue\nRepeated Returns\nResolution Due Soon\nResolution Overdue\nNo Recent Update"
)

# ---- Configurable escalation rules (spec §5.4, §6.3, §7.5, §11)
SPECS.append(doctype("Helpdesk Escalation Rule", [
	f("rule_name", "Data", "Rule Name", reqd=True, unique=True, in_list_view=True),
	f("enabled", "Check", "Enabled", default="1", in_list_view=True),
	f("trigger", "Select", "Trigger", ESCALATION_TRIGGERS, reqd=True, in_list_view=True, in_standard_filter=True),
	cb(),
	f("offset_hours", "Float", "Offset (working hours)", default="0",
	  description="'Due Soon': hours before the due time. Other triggers: hours after the target / due time "
	              "(Accepted Not Started: after acceptance; No Recent Update: since last change; Handover Overdue: after completion)."),
	f("repeat_every_hours", "Float", "Repeat Every (working hours)", default="0", description="0 = notify once."),
	f("escalation_level", "Select", "Escalation Level", "0\n1\n2\n3", default="1",
	  description="0 = reminder only. Raises the record's escalation level."),
	sb("Applies To", description="Empty = any."),
	f("department", "Link", "Department", "Helpdesk Department"),
	cb(),
	f("priority", "Link", "Ticket Priority", "HD Ticket Priority"),
	sb("Notify"),
	f("notify_assignee", "Check", "Assigned Employee"),
	f("notify_coordinator", "Check", "Department Coordinator"),
	f("notify_head", "Check", "Department Head"),
	cb(),
	f("notify_management", "Check", "Management Viewers"),
	f("notify_approver", "Check", "Approver"),
	f("notify_requester", "Check", "Requester"),
	sb("Delay Tracking"),
	f("create_delay_log", "Check", "Record An Automatic Delay Log",
	  description="For department-controlled triggers; the delay closes automatically when the condition clears."),
	f("message", "Small Text", "Extra Message"),
], autoname="field:rule_name", sort_field="rule_name", sort_order="ASC"))

SPECS.append(doctype("Helpdesk Escalation Log", [
	ro("rule", "Link", "Rule", "Helpdesk Escalation Rule", in_list_view=True, in_standard_filter=True, search_index=True),
	ro("trigger", "Data", "Trigger", in_list_view=True, in_standard_filter=True),
	ro("escalation_level", "Int", "Level", in_list_view=True),
	cb(),
	ro("ticket", "Link", "Ticket", "HD Ticket", in_standard_filter=True, search_index=True),
	ro("reference_doctype", "Link", "Record Type", "DocType", search_index=True),
	ro("reference_name", "Dynamic Link", "Record", "reference_doctype", search_index=True),
	ro("sent_on", "Datetime", "Sent On", in_list_view=True, search_index=True),
	sb(),
	ro("notified_users", "Small Text", "Notified"),
	ro("message", "Small Text", "Message"),
], autoname="format:ESC-{YYYY}-{######}", perms=log_perms(), sort_field="sent_on"))


# ---------------------------------------------------------------- emit
def scrub(name: str) -> str:
	return name.replace(" ", "_").replace("-", "_").lower()


def classname(name: str) -> str:
	return name.replace(" ", "").replace("-", "")  # same rule as frappe.model.base_document


def controller(name: str) -> str:
	return (
		"# Copyright (c) 2026, SIBBC and contributors\n"
		"# For license information, please see license.txt\n\n"
		"from frappe.model.document import Document\n\n\n"
		f"class {classname(name)}(Document):\n"
		"\tpass\n"
	)


def add(tar: tarfile.TarFile, path: str, text: str):
	data = text.encode()
	info = tarfile.TarInfo(path)
	info.size = len(data)
	info.mode = 0o644
	info.mtime = 0
	tar.addfile(info, io.BytesIO(data))


def main():
	buf = sys.stdout.buffer
	with tarfile.open(fileobj=buf, mode="w|") as tar:
		for spec in SPECS:
			s = scrub(spec["name"])
			base = f"{APP}/service_desk/doctype/{s}"
			add(tar, f"{base}/__init__.py", "")
			add(tar, f"{base}/{s}.json", json.dumps(spec, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
			add(tar, f"{base}/{s}.py", controller(spec["name"]))


if __name__ == "__main__":
	main()
