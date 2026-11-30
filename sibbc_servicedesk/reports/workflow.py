"""Workflow-stage, transfer, handover, activity and delay reports (spec §14: 7, 9, 10, 23, 24, 26-33)."""

from __future__ import annotations

from collections import OrderedDict, defaultdict

import frappe
from frappe.utils import cint, flt, now_datetime

from .common import STAGE_OPEN, Where, bar_chart, col, hours, live_hours, net_hours, pct, summary, ticket_where

S = "`tabHelpdesk Department Workflow Stage` s"
H = "`tabHelpdesk Department Handover Log` h"


def _stage_where(filters) -> Where:
	w = Where(filters)
	w.dates("s.transfer_initiated_on")
	w.eq("department", "s.department").eq("stage_status", "s.status").eq("employee", "s.assigned_employee").eq("ticket", "s.ticket")
	w.scope("s.department", user_exprs=("s.assigned_employee",))
	return w


def _handover_where(filters, date_expr: str = "h.transfer_on") -> Where:
	w = Where(filters)
	w.dates(date_expr)
	w.eq("department", "h.to_department").eq("from_department", "h.from_department").eq("transfer_type", "h.transfer_type")
	w.eq("handover_status", "h.status").eq("ticket", "h.ticket")
	w.scope("h.to_department", "h.from_department")
	return w


# ------------------------------------------------------------------ 26. Department Workflow Stage Register


def stage_register(filters):
	w = _stage_where(filters)
	rows = frappe.db.sql(
		f"""select s.* from {S} where 1=1 {w.sql()} order by s.ticket desc, s.stage_number""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"stage": r.name,
			"ticket": r.ticket,
			"stage_number": r.stage_number,
			"department": r.department,
			"previous_department": r.previous_department,
			"next_department": r.next_department,
			"stage_type": r.stage_type,
			"status": r.status,
			"assigned_employee": r.assigned_employee,
			"transfer_initiated_on": r.transfer_initiated_on,
			"accepted_on": r.accepted_on,
			"work_started_on": r.work_started_on,
			"work_completed_on": r.work_completed_on,
			"handover_accepted_on": r.handover_accepted_on,
			"transfer_wait_hours": hours(r.transfer_wait_minutes),
			"queue_wait_hours": hours(r.queue_wait_minutes),
			"execution_hours": hours(r.execution_minutes),
			"paused_hours": hours(r.paused_minutes),
			"handover_wait_hours": hours(r.handover_wait_minutes),
			"total_hours": hours(r.total_minutes),
			"delay_hours": hours(r.delay_minutes),
			"acceptance_sla": r.acceptance_sla,
			"processing_sla": r.processing_sla,
			"delay_category": r.delay_category,
		}
		for r in rows
	]
	columns = [
		col("Stage", "stage", "Link", "Helpdesk Department Workflow Stage", 130),
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("#", "stage_number", "Int", width=50),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("From", "previous_department", "Link", "Helpdesk Department"),
		col("To", "next_department", "Link", "Helpdesk Department"),
		col("Type", "stage_type", width=100),
		col("Status", "status", width=130),
		col("Assigned", "assigned_employee", "Link", "User", 150),
		col("Transfer Initiated", "transfer_initiated_on", "Datetime", width=150),
		col("Accepted", "accepted_on", "Datetime", width=150),
		col("Work Started", "work_started_on", "Datetime", width=150),
		col("Work Completed", "work_completed_on", "Datetime", width=150),
		col("Handover Accepted", "handover_accepted_on", "Datetime", width=150),
		col("Acceptance Wait (h)", "transfer_wait_hours", "Float", width=130),
		col("Queue (h)", "queue_wait_hours", "Float", width=90),
		col("Execution (h)", "execution_hours", "Float", width=100),
		col("Excluded Waits (h)", "paused_hours", "Float", width=130),
		col("Handover Wait (h)", "handover_wait_hours", "Float", width=130),
		col("Total (h)", "total_hours", "Float", width=90),
		col("Department Delay (h)", "delay_hours", "Float", width=140),
		col("Acceptance SLA", "acceptance_sla", width=110),
		col("Processing SLA", "processing_sla", width=110),
		col("Delay Category", "delay_category", width=150),
	]
	return columns, data


# ------------------------------------------------------------------ 27. Department Transfer Register / 10. Department Handover Report


def _handover_rows(filters, extra: str = ""):
	w = _handover_where(filters)
	rows = frappe.db.sql(
		f"""select h.* from {H} where 1=1 {extra} {w.sql()} order by h.transfer_on desc""",
		w.params,
		as_dict=True,
	)
	return [
		{
			"handover": r.name,
			"ticket": r.ticket,
			"transfer_type": r.transfer_type,
			"from_department": r.from_department,
			"to_department": r.to_department,
			"status": r.status,
			"requested_by": r.requested_by,
			"transfer_on": r.transfer_on,
			"receiving_coordinator": r.receiving_coordinator,
			"accepted_by": r.accepted_by,
			"accepted_on": r.accepted_on,
			"wait_hours": hours(r.acceptance_wait_minutes) if r.status != "Pending" else live_hours(r.transfer_on, department=r.to_department),
			"acceptance_due": r.acceptance_due,
			"acceptance_sla": r.acceptance_sla,
			"remarks": r.handover_remarks,
			"rejection_reason": r.rejection_reason,
		}
		for r in rows
	]


HANDOVER_COLUMNS = [
	col("Handover", "handover", "Link", "Helpdesk Department Handover Log", 120),
	col("Ticket", "ticket", "Link", "HD Ticket", 90),
	col("Type", "transfer_type", width=100),
	col("From", "from_department", "Link", "Helpdesk Department"),
	col("To", "to_department", "Link", "Helpdesk Department"),
	col("Status", "status", width=100),
	col("Requested By", "requested_by", "Link", "User", 150),
	col("Transfer On", "transfer_on", "Datetime", width=150),
	col("Receiving Coordinator", "receiving_coordinator", "Link", "User", 150),
	col("Accepted / Decided By", "accepted_by", "Link", "User", 150),
	col("Accepted On", "accepted_on", "Datetime", width=150),
	col("Awaiting Acceptance (h)", "wait_hours", "Float", width=160),
	col("Acceptance Due", "acceptance_due", "Datetime", width=150),
	col("Acceptance SLA", "acceptance_sla", width=110),
	col("Remarks", "remarks", width=200),
	col("Rejection / Return Reason", "rejection_reason", width=200),
]


def handover_report(filters):
	return HANDOVER_COLUMNS, _handover_rows(filters)


def transfer_register(filters):
	return HANDOVER_COLUMNS, _handover_rows(filters, "and h.transfer_type != 'Initial'")


# ------------------------------------------------------------------ 28. Pending Transfer Report


def pending_transfers(filters):
	rows = _handover_rows(filters, "and h.status = 'Pending'")
	now = now_datetime()
	for r in rows:
		r["overdue"] = 1 if r["acceptance_due"] and r["acceptance_due"] < now else 0
	columns = HANDOVER_COLUMNS + [col("Overdue", "overdue", "Check", width=80)]
	report_summary = [
		summary("Pending Transfers", len(rows), indicator="Orange"),
		summary("Unaccepted Past Due", sum(r["overdue"] for r in rows), indicator="Red"),
	]
	return columns, rows, None, None, report_summary


# ------------------------------------------------------------------ 29. Department Acceptance Delay Report


def acceptance_delay(filters):
	w = _handover_where(filters)
	rows = frappe.db.sql(
		f"""select h.to_department as department, count(*) as received,
			sum(h.status = 'Accepted') as accepted, sum(h.status = 'Pending') as pending,
			sum(h.status in ('Rejected', 'Returned')) as rejected,
			avg(case when h.status != 'Pending' then h.acceptance_wait_minutes end) as avg_wait,
			max(h.acceptance_wait_minutes) as max_wait,
			sum(h.acceptance_sla = 'Met') as met, sum(h.acceptance_sla = 'Breached') as breached
		from {H} where 1=1 {w.sql()} group by h.to_department order by h.to_department""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"department": r.department,
			"received": r.received,
			"accepted": r.accepted,
			"pending": r.pending,
			"rejected": r.rejected,
			"avg_wait_hours": hours(r.avg_wait),
			"max_wait_hours": hours(r.max_wait),
			"breached": cint(r.breached),
			"sla_compliance": pct(r.met, cint(r.met) + cint(r.breached)),
		}
		for r in rows
	]
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Transfers Received", "received", "Int", width=130),
		col("Accepted", "accepted", "Int", width=90),
		col("Pending", "pending", "Int", width=80),
		col("Rejected / Returned", "rejected", "Int", width=130),
		col("Avg Acceptance Wait (h)", "avg_wait_hours", "Float", width=160),
		col("Max Wait (h)", "max_wait_hours", "Float", width=100),
		col("Breaches", "breached", "Int", width=90),
		col("Acceptance SLA %", "sla_compliance", "Percent", width=130),
	]
	chart = bar_chart([d["department"] for d in data], {"Avg acceptance wait (h)": [d["avg_wait_hours"] for d in data]})
	return columns, data, None, chart


# ------------------------------------------------------------------ 30. Queue / 31. Execution


def queue_waiting(filters):
	w = _stage_where(filters)
	rows = frappe.db.sql(
		f"""select s.department, count(*) as stages,
			avg(case when s.work_started_on is not null then s.queue_wait_minutes end) as avg_queue,
			max(s.queue_wait_minutes) as max_queue,
			sum(s.queue_target_hours > 0 and s.queue_wait_minutes > s.queue_target_hours * 60) as over_target,
			sum(s.status in ('Accepted', 'Queued')) as in_queue
		from {S} where s.accepted_on is not null {w.sql()} group by s.department order by s.department""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"department": r.department,
			"stages": r.stages,
			"in_queue": r.in_queue,
			"avg_queue_hours": hours(r.avg_queue),
			"max_queue_hours": hours(r.max_queue),
			"over_target": cint(r.over_target),
		}
		for r in rows
	]
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Accepted Stages", "stages", "Int", width=120),
		col("Currently Queued", "in_queue", "Int", width=120),
		col("Avg Queue Wait (h)", "avg_queue_hours", "Float", width=140),
		col("Max Queue Wait (h)", "max_queue_hours", "Float", width=140),
		col("Over Queue Target", "over_target", "Int", width=130),
	]
	return columns, data


def execution_time(filters):
	w = _stage_where(filters)
	rows = frappe.db.sql(
		f"""select s.department, count(*) as completed, avg(s.execution_minutes) as avg_exec, max(s.execution_minutes) as max_exec,
			avg(s.paused_minutes) as avg_paused, avg(s.total_minutes) as avg_total,
			sum(s.processing_sla = 'Met') as met, sum(s.processing_sla = 'Breached') as breached,
			sum(s.delay_minutes) as delay
		from {S} where s.status = 'Completed' {w.sql()} group by s.department order by s.department""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"department": r.department,
			"completed": r.completed,
			"avg_execution_hours": hours(r.avg_exec),
			"max_execution_hours": hours(r.max_exec),
			"avg_paused_hours": hours(r.avg_paused),
			"avg_total_hours": hours(r.avg_total),
			"processing_sla": pct(r.met, cint(r.met) + cint(r.breached)),
			"department_delay_hours": hours(r.delay),
		}
		for r in rows
	]
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Completed Stages", "completed", "Int", width=120),
		col("Avg Execution (h)", "avg_execution_hours", "Float", width=130),
		col("Max Execution (h)", "max_execution_hours", "Float", width=130),
		col("Avg Excluded Waits (h)", "avg_paused_hours", "Float", width=150),
		col("Avg Total Stage (h)", "avg_total_hours", "Float", width=140),
		col("Processing SLA %", "processing_sla", "Percent", width=130),
		col("Department Delay (h)", "department_delay_hours", "Float", width=150),
	]
	return columns, data


# ------------------------------------------------------------------ 32. Department-wise Handover SLA Report


def handover_sla(filters):
	w = _stage_where(filters)
	out_rows = frappe.db.sql(
		f"""select s.department, count(*) as handed_over, avg(s.handover_wait_minutes) as avg_wait,
			max(s.handover_wait_minutes) as max_wait, sum(s.handover_accepted_on is null) as awaiting
		from {S} where s.handover_initiated_on is not null and s.status = 'Completed' {w.sql()}
		group by s.department""",
		w.params,
		as_dict=True,
	)
	hw = _handover_where(filters)
	in_rows = frappe.db.sql(
		f"""select h.to_department as department, count(*) as received,
			sum(h.acceptance_sla = 'Met') as met, sum(h.acceptance_sla = 'Breached') as breached
		from {H} where h.transfer_type in ('Transfer', 'Return') {hw.sql()} group by h.to_department""",
		hw.params,
		as_dict=True,
	)
	data: dict[str, dict] = OrderedDict()
	for r in out_rows:
		data.setdefault(r.department, {"department": r.department}).update(
			handed_over=r.handed_over, avg_handover_hours=hours(r.avg_wait), max_handover_hours=hours(r.max_wait), awaiting=cint(r.awaiting)
		)
	for r in in_rows:
		data.setdefault(r.department, {"department": r.department}).update(
			received=r.received, inbound_sla=pct(r.met, cint(r.met) + cint(r.breached)), inbound_breaches=cint(r.breached)
		)
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Handed Over", "handed_over", "Int", width=110),
		col("Avg Handover Wait (h)", "avg_handover_hours", "Float", width=150),
		col("Max Handover Wait (h)", "max_handover_hours", "Float", width=150),
		col("Awaiting Acceptance", "awaiting", "Int", width=140),
		col("Transfers Received", "received", "Int", width=130),
		col("Inbound Acceptance SLA %", "inbound_sla", "Percent", width=170),
		col("Inbound Breaches", "inbound_breaches", "Int", width=120),
	]
	return columns, sorted(data.values(), key=lambda d: d["department"] or "")


# ------------------------------------------------------------------ 33. Department Transfer Matrix


def transfer_matrix(filters):
	w = _handover_where(filters)
	rows = frappe.db.sql(
		f"""select ifnull(h.from_department, '(New request)') as from_department, h.to_department, count(*) as n
		from {H} where h.status != 'Cancelled' {w.sql()} group by from_department, h.to_department""",
		w.params,
		as_dict=True,
	)
	to_depts = sorted({r.to_department for r in rows})
	matrix: dict[str, dict] = OrderedDict()
	for r in sorted(rows, key=lambda x: (x.from_department != "(New request)", x.from_department)):
		row = matrix.setdefault(r.from_department, {"from_department": r.from_department, "total": 0})
		row[_key(r.to_department)] = r.n
		row["total"] += r.n
	columns = [col("From \\ To", "from_department", width=160)]
	columns += [col(d, _key(d), "Int", width=110) for d in to_depts]
	columns.append(col("Total", "total", "Int", width=80))
	return columns, list(matrix.values())


def _key(dept: str) -> str:
	return "to_" + "".join(ch if ch.isalnum() else "_" for ch in (dept or "none")).lower()


# ------------------------------------------------------------------ 9. Ticket Activity Log


def activity_log(filters):
	w = Where(filters)
	w.dates("coalesce(x.start_on, x.creation)")
	w.eq("department", "x.department").eq("employee", "x.assigned_employee").eq("ticket", "x.ticket").eq("activity_status", "x.status")
	w.scope("x.department", user_exprs=("x.assigned_employee",))
	rows = frappe.db.sql(
		f"""select x.* from `tabHelpdesk Activity Log` x where 1=1 {w.sql()} order by x.ticket desc, coalesce(x.start_on, x.creation)""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"activity": r.name,
			"ticket": r.ticket,
			"stage": r.stage,
			"department": r.department,
			"category": r.activity_category,
			"description": r.description,
			"assigned_employee": r.assigned_employee,
			"status": r.status,
			"start_on": r.start_on,
			"end_on": r.end_on,
			"estimated_hours": flt(r.estimated_hours),
			"working_hours": hours(r.working_minutes),
			"on_hold_hours": hours(r.paused_minutes),
			"overrun": r.overrun,
			"handover_required": r.handover_required,
			"next_department": r.next_department,
			"delay_reason": r.delay_reason,
		}
		for r in rows
	]
	columns = [
		col("Activity", "activity", "Link", "Helpdesk Activity Log", 120),
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Stage", "stage", "Link", "Helpdesk Department Workflow Stage", 120),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Category", "category", width=110),
		col("Description", "description", width=200),
		col("Assigned", "assigned_employee", "Link", "User", 150),
		col("Status", "status", width=100),
		col("Start", "start_on", "Datetime", width=150),
		col("End", "end_on", "Datetime", width=150),
		col("Estimated (h)", "estimated_hours", "Float", width=100),
		col("Working (h)", "working_hours", "Float", width=100),
		col("On Hold (h)", "on_hold_hours", "Float", width=100),
		col("Over Estimate", "overrun", "Check", width=100),
		col("Handover Required", "handover_required", "Check", width=120),
		col("Next Department", "next_department", "Link", "Helpdesk Department"),
		col("Delay Reason", "delay_reason", width=180),
	]
	return columns, data


# ------------------------------------------------------------------ 23. Actual Activity vs Waiting Time


def activity_vs_waiting(filters):
	w = ticket_where(filters)
	tickets = frappe.db.sql(
		f"""select t.name, t.subject, t.sd_service_department, t.sd_registered_on, t.creation, t.status_category,
			t.sd_resolved_on, t.sd_excluded_wait_minutes
		from `tabHD Ticket` t where 1=1 {w.sql()} order by t.name desc limit 1000""",
		w.params,
		as_dict=True,
	)
	if not tickets:
		return [], []
	stages = frappe.db.sql(
		"""select ticket, sum(execution_minutes) execution, sum(transfer_wait_minutes) acceptance,
			sum(queue_wait_minutes) queue, sum(handover_wait_minutes) handover, sum(paused_minutes) paused
		from `tabHelpdesk Department Workflow Stage` where ticket in %(t)s group by ticket""",
		{"t": tuple(t.name for t in tickets)},
		as_dict=True,
	)
	by_ticket = {s.ticket: s for s in stages}
	data = []
	for t in tickets:
		s = by_ticket.get(t.name) or frappe._dict()
		end = t.sd_resolved_on if t.status_category == "Resolved" else None
		total = live_hours(t.sd_registered_on or t.creation, end, department=t.sd_service_department)
		execution = hours(s.execution)
		data.append(
			{
				"ticket": t.name,
				"subject": t.subject,
				"department": t.sd_service_department,
				"total_hours": total,
				"execution_hours": execution,
				"acceptance_hours": hours(s.acceptance),
				"queue_hours": hours(s.queue),
				"handover_hours": hours(s.handover),
				"external_wait_hours": hours(s.paused),
				"active_percent": pct(execution, total),
			}
		)
	columns = [
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Subject", "subject", width=180),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Ticket Age / Resolution (h)", "total_hours", "Float", width=170),
		col("Actual Work (h)", "execution_hours", "Float", width=120),
		col("Awaiting Acceptance (h)", "acceptance_hours", "Float", width=160),
		col("Queue (h)", "queue_hours", "Float", width=90),
		col("Handover Wait (h)", "handover_hours", "Float", width=130),
		col("Requester / Approval / Vendor Wait (h)", "external_wait_hours", "Float", width=230),
		col("Active %", "active_percent", "Percent", width=90),
	]
	return columns, data


# ------------------------------------------------------------------ delays: 7. Department Delay Analysis / 24. Dependency Delay Report


def _delays(filters):
	w = Where(filters)
	w.dates("d.start_on")
	w.eq("department", "d.department").eq("delay_category", "d.delay_category").eq("responsibility", "d.responsibility")
	w.eq("dependency_type", "d.dependency_type").eq("ticket", "d.ticket").eq("employee", "d.responsible_employee")
	w.scope("d.department", user_exprs=("d.responsible_employee",))
	return frappe.db.sql(
		f"""select d.* from `tabHelpdesk Delay Log` d where 1=1 {w.sql()} order by d.start_on""", w.params, as_dict=True
	)


def department_delay_analysis(filters):
	rows = _delays(filters)
	groups: dict[tuple, list] = defaultdict(list)
	per_dept: dict[str, list] = defaultdict(list)
	for d in rows:
		groups[(d.department or "(None)", d.delay_category, d.responsibility)].append(d)
		per_dept[d.department or "(None)"].append(d)
	now = now_datetime()
	data = []
	for dept in sorted(per_dept):
		items = per_dept[dept]
		data.append(
			{
				"department": dept,
				"delay_category": "All categories",
				"responsibility": "",
				"count": len(items),
				"open": sum(1 for d in items if d.status == "Open"),
				"sum_hours": hours(sum(flt(d.working_minutes) for d in items)),
				"net_hours": net_hours([(d.start_on, d.end_on or now) for d in items], department=None if dept == "(None)" else dept),
				"indent": 0,
			}
		)
		for (g_dept, category, resp), group in sorted(groups.items()):
			if g_dept != dept:
				continue
			data.append(
				{
					"department": dept,
					"delay_category": category,
					"responsibility": resp,
					"count": len(group),
					"open": sum(1 for d in group if d.status == "Open"),
					"sum_hours": hours(sum(flt(d.working_minutes) for d in group)),
					"net_hours": net_hours([(d.start_on, d.end_on or now) for d in group], department=None if dept == "(None)" else dept),
					"indent": 1,
				}
			)
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Delay Category", "delay_category", width=180),
		col("Responsible Party", "responsibility", width=160),
		col("Delays", "count", "Int", width=80),
		col("Open", "open", "Int", width=70),
		col("Sum Of Delays (h)", "sum_hours", "Float", width=130),
		col("Net Delay, Overlaps Once (h)", "net_hours", "Float", width=190),
	]
	top = [d for d in data if d["indent"] == 0]
	chart = bar_chart([d["department"] for d in top], {"Net delay (h)": [d["net_hours"] for d in top]})
	return columns, data, None, chart


def dependency_delay(filters):
	"""Responsibility-based delay analysis (spec §12): who caused the waiting."""
	rows = _delays(filters)
	groups: dict[tuple, list] = defaultdict(list)
	for d in rows:
		groups[(d.responsibility, d.dependency_type)].append(d)
	now = now_datetime()
	data = []
	for (resp, dep_type), group in sorted(groups.items()):
		data.append(
			{
				"responsibility": resp,
				"dependency_type": dep_type,
				"count": len(group),
				"open": sum(1 for d in group if d.status == "Open"),
				"tickets": len({d.ticket for d in group}),
				"sum_hours": hours(sum(flt(d.working_minutes) for d in group)),
				"net_hours": net_hours([(d.start_on, d.end_on or now) for d in group]),
			}
		)
	columns = [
		col("Responsible Party", "responsibility", width=180),
		col("Internal / External", "dependency_type", width=130),
		col("Delays", "count", "Int", width=80),
		col("Open", "open", "Int", width=70),
		col("Tickets", "tickets", "Int", width=80),
		col("Sum Of Delays (h)", "sum_hours", "Float", width=130),
		col("Net Delay, Overlaps Once (h)", "net_hours", "Float", width=190),
	]
	chart = bar_chart([f"{d['responsibility']}" for d in data], {"Net delay (h)": [d["net_hours"] for d in data]}, kind="donut")
	return columns, data, None, chart
