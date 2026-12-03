"""Name -> implementation for the 42 MIS reports (spec §14). Each standard Script Report's
execute() calls run(name, filters); tools/gen_reports.py generates the report records."""

from __future__ import annotations

import frappe

from . import approvals, clarifications, people, tickets, workflow

REPORTS = {
	# Tickets, SLA, MIS
	"Department-wise Ticket Summary": tickets.department_summary,  # 1
	"Daily Ticket Register": tickets.daily_register,  # 2
	"Open and Pending Ticket Report": tickets.open_pending,  # 3
	"Overdue Ticket Report": tickets.overdue,  # 4
	"SLA Compliance Report": tickets.sla_compliance,  # 5
	"Average Working-Hour Resolution Report": tickets.avg_resolution,  # 6
	"Department Delay Analysis": workflow.department_delay_analysis,  # 7
	"Employee Performance Report": people.employee_performance,  # 8
	"Ticket Activity Log": workflow.activity_log,  # 9
	"Department Handover Report": workflow.handover_report,  # 10
	"Priority-wise Ticket Report": tickets.priority_wise,  # 11
	"Monthly MIS Report": tickets.monthly_mis,  # 12
	"Reopened Ticket Report": tickets.reopened,  # 13
	"Category Analysis": tickets.category_analysis,  # 14
	# Approvals
	"Pending Approval Register": approvals.pending_register,  # 15
	"Approver-wise Delay Report": approvals.approver_delay,  # 16
	"Department-wise Approval Delay": approvals.department_approval_delay,  # 17
	"Approval Level Analysis": approvals.level_analysis,  # 18
	"Approval SLA Compliance": approvals.sla_compliance,  # 19
	"Approval Aging": approvals.aging,  # 20
	"Rejected and Returned Approval Report": approvals.rejected_returned,  # 21
	# Time and dependency analysis
	"Working-Hour Ticket Aging": tickets.ticket_aging,  # 22
	"Actual Activity vs Waiting Time": workflow.activity_vs_waiting,  # 23
	"Dependency Delay Report": workflow.dependency_delay,  # 24
	"Employee Workload Report": people.employee_workload,  # 25
	# Departments, transfers
	"Department Workflow Stage Register": workflow.stage_register,  # 26
	"Department Transfer Register": workflow.transfer_register,  # 27
	"Pending Transfer Report": workflow.pending_transfers,  # 28
	"Department Acceptance Delay Report": workflow.acceptance_delay,  # 29
	"Department Queue Waiting Report": workflow.queue_waiting,  # 30
	"Department Execution Time Report": workflow.execution_time,  # 31
	"Department-wise Handover SLA Report": workflow.handover_sla,  # 32
	"Department Transfer Matrix": workflow.transfer_matrix,  # 33
	"Multi-Department Ticket History": tickets.multi_department_history,  # 34
	"Repeated Transfer and Rework Report": tickets.repeated_transfer_rework,  # 35
	# Requester clarifications
	"Requester Clarification Pending Register": clarifications.pending_register,  # 36
	"Requester-wise Average Response Time": clarifications.requester_avg_response,  # 37
	"Department-wise Clarification Waiting Time": clarifications.department_wait,  # 38
	"Agent-wise Clarification Requests": clarifications.agent_requests,  # 39
	"Requester Response SLA Compliance": clarifications.sla_compliance,  # 40
	"Clarification Aging Report": clarifications.aging,  # 41
	"Repeated Clarification Requests Report": clarifications.repeated,  # 42
}


def run(name: str, filters=None):
	fn = REPORTS.get(name)
	if not fn:
		frappe.throw(f"Unknown Service Desk report {name}")
	result = fn(frappe._dict(filters or {}))
	if isinstance(result, (list, tuple)) and result:
		plain_links_for_unreadable(result[0])
	return result


def plain_links_for_unreadable(columns) -> None:
	"""Frappe drops a whole report with "No permission to read X" when any Link column points at
	a DocType the user's roles cannot read (e.g. an Approver and HD Ticket). Rows are already
	scoped by the report itself, so show such columns as plain text instead."""
	from frappe.permissions import get_role_permissions

	readable: dict[str, bool] = {}
	for c in columns or []:
		if not isinstance(c, dict) or c.get("fieldtype") != "Link" or not c.get("options"):
			continue
		dt = c["options"]
		if dt not in readable:
			perms = get_role_permissions(frappe.get_meta(dt))
			readable[dt] = bool(perms.get("read") or perms.get("select"))
		if not readable[dt]:
			c["fieldtype"] = "Data"
			c.pop("options", None)
