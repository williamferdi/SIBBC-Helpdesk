"""Ticket, SLA and MIS reports (spec §14: 1-6, 11-14, 22, 34, 35)."""

from __future__ import annotations

from collections import OrderedDict

import frappe
from frappe.utils import cint, flt, get_datetime, getdate, now_datetime

from .common import (
	AGE_BUCKETS,
	bar_chart,
	bucket,
	col,
	hours,
	live_hours,
	pct,
	service_departments,
	summary,
	ticket_where,
)

T = "`tabHD Ticket` t"


def _ticket_rows(filters, extra_sql: str = "", fields: str = "t.*", order: str = "coalesce(t.sd_registered_on, t.creation) desc"):
	w = ticket_where(filters)
	return frappe.db.sql(f"select {fields} from {T} where 1=1 {w.sql()} {extra_sql} order by {order}", w.params, as_dict=True)


# ------------------------------------------------------------------ 1. Department-wise Ticket Summary


def department_summary(filters):
	w = ticket_where(filters)
	rows = frappe.db.sql(
		f"""
		select t.sd_service_department as department, count(*) as received,
			sum(ifnull(t._assign,'') not in ('', '[]')) as assigned,
			sum(t.status_category != 'Resolved') as open,
			sum(t.status = 'Resolved') as resolved,
			sum(t.status = 'Closed') as closed,
			sum(t.status_category != 'Resolved' and t.sd_resolution_due < %(now)s) as overdue,
			avg(case when t.status_category = 'Resolved' then t.sd_resolution_minutes end) as avg_res,
			sum(t.sd_resolution_sla = 'Met') as met, sum(t.sd_resolution_sla = 'Breached') as breached,
			sum(t.sd_first_response_sla = 'Met') as fr_met, sum(t.sd_first_response_sla = 'Breached') as fr_breached,
			sum(t.sd_reopen_count > 0) as reopened
		from {T} where 1=1 {w.sql()}
		group by t.sd_service_department""",
		w.params,
		as_dict=True,
	)
	by_dept = {r.department or "": r for r in rows}
	data = []
	for dept in service_departments() + (["" ] if "" in by_dept else []):
		r = by_dept.get(dept) or frappe._dict(received=0)
		data.append(
			{
				"department": dept or "(Not routed)",
				"received": cint(r.received),
				"assigned": cint(r.assigned),
				"open": cint(r.open),
				"resolved": cint(r.resolved),
				"closed": cint(r.closed),
				"overdue": cint(r.overdue),
				"avg_resolution_hours": hours(r.avg_res),
				"sla_compliance": pct(r.met, cint(r.met) + cint(r.breached)),
				"first_response_compliance": pct(r.fr_met, cint(r.fr_met) + cint(r.fr_breached)),
				"reopened": cint(r.reopened),
			}
		)
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Received", "received", "Int", width=90),
		col("Assigned", "assigned", "Int", width=90),
		col("Open", "open", "Int", width=80),
		col("Resolved", "resolved", "Int", width=90),
		col("Closed", "closed", "Int", width=80),
		col("Overdue", "overdue", "Int", width=90),
		col("Avg Resolution (h)", "avg_resolution_hours", "Float", width=140),
		col("Resolution SLA %", "sla_compliance", "Percent", width=130),
		col("First Response SLA %", "first_response_compliance", "Percent", width=150),
		col("Reopened", "reopened", "Int", width=90),
	]
	chart = bar_chart([d["department"] for d in data], {"Open": [d["open"] for d in data], "Resolved": [d["resolved"] + d["closed"] for d in data]}, stacked=True)
	totals = {k: sum(d[k] for d in data) for k in ("received", "open", "overdue")}
	report_summary = [
		summary("Received", totals["received"]),
		summary("Open", totals["open"], indicator="Orange"),
		summary("Overdue", totals["overdue"], indicator="Red"),
	]
	return columns, data, None, chart, report_summary


# ------------------------------------------------------------------ 2. Daily Ticket Register


def daily_register(filters):
	rows = _ticket_rows(filters)
	data = [
		{
			"ticket": r.name,
			"registered_on": r.sd_registered_on or r.creation,
			"subject": r.subject,
			"requester": r.sd_requester_name or r.raised_by,
			"employee_id": r.sd_requester_employee_id,
			"requesting_department": r.sd_requesting_department,
			"department": r.sd_service_department,
			"category": r.sd_category,
			"subcategory": r.sd_subcategory,
			"priority": r.priority,
			"status": r.status,
			"operational_stage": r.sd_operational_stage,
			"first_response_due": r.sd_first_response_due,
			"resolution_due": r.sd_resolution_due,
			"resolution_sla": r.sd_resolution_sla,
		}
		for r in rows
	]
	columns = [
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Registered", "registered_on", "Datetime", width=150),
		col("Subject", "subject", width=200),
		col("Requester", "requester", width=150),
		col("Employee ID", "employee_id", width=100),
		col("Requesting Dept", "requesting_department", "Link", "Helpdesk Department"),
		col("Service Dept", "department", "Link", "Helpdesk Department"),
		col("Category", "category", "Link", "Helpdesk Service Category", 150),
		col("Subcategory", "subcategory", "Link", "Helpdesk Service Category", 150),
		col("Priority", "priority", "Link", "HD Ticket Priority", 80),
		col("Status", "status", width=110),
		col("Operational Stage", "operational_stage", width=160),
		col("First Response Due", "first_response_due", "Datetime", width=150),
		col("Resolution Due", "resolution_due", "Datetime", width=150),
		col("Resolution SLA", "resolution_sla", width=110),
	]
	return columns, data


# ------------------------------------------------------------------ 3. Open and Pending Ticket Report


def _open_ticket_data(filters, only_overdue: bool = False):
	rows = _ticket_rows(filters, "and t.status_category != 'Resolved'", order="t.sd_resolution_due asc")
	now = now_datetime()
	data = []
	for r in rows:
		due = get_datetime(r.sd_resolution_due) if r.sd_resolution_due else None
		overdue = bool(due and due < now)
		if only_overdue and not overdue:
			continue
		stage = (
			frappe.db.get_value("Helpdesk Department Workflow Stage", r.sd_current_stage, ["department", "status", "assigned_employee"], as_dict=True)
			if r.sd_current_stage
			else None
		) or frappe._dict()
		data.append(
			{
				"ticket": r.name,
				"subject": r.subject,
				"department": r.sd_service_department,
				"priority": r.priority,
				"status": r.status,
				"operational_stage": r.sd_operational_stage,
				"stage_status": stage.status,
				"assigned_to": stage.assigned_employee,
				"age_hours": live_hours(r.sd_registered_on or r.creation, department=r.sd_service_department),
				"resolution_due": r.sd_resolution_due,
				"overdue": 1 if overdue else 0,
				"overdue_hours": live_hours(due, department=r.sd_service_department) if overdue else 0,
				"pending_approvals": cint(r.sd_pending_approvals),
				"pending_clarifications": cint(r.sd_pending_clarifications),
				"requester": r.sd_requester_name or r.raised_by,
			}
		)
	columns = [
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Subject", "subject", width=200),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Priority", "priority", "Link", "HD Ticket Priority", 80),
		col("Status", "status", width=120),
		col("Operational Stage", "operational_stage", width=160),
		col("Stage Status", "stage_status", width=120),
		col("Assigned To", "assigned_to", "Link", "User", 150),
		col("Age (working h)", "age_hours", "Float", width=120),
		col("Resolution Due", "resolution_due", "Datetime", width=150),
		col("Overdue", "overdue", "Check", width=80),
		col("Overdue By (h)", "overdue_hours", "Float", width=110),
		col("Pending Approvals", "pending_approvals", "Int", width=110),
		col("Pending Clarifications", "pending_clarifications", "Int", width=130),
		col("Requester", "requester", width=150),
	]
	return columns, data


def open_pending(filters):
	columns, data = _open_ticket_data(filters)
	report_summary = [
		summary("Open", len(data), indicator="Orange"),
		summary("Overdue", sum(d["overdue"] for d in data), indicator="Red"),
		summary("Waiting For Requester", sum(1 for d in data if d["pending_clarifications"]), indicator="Blue"),
		summary("Waiting For Approval", sum(1 for d in data if d["pending_approvals"]), indicator="Purple"),
	]
	return columns, data, None, None, report_summary


# ------------------------------------------------------------------ 4. Overdue Ticket Report


def overdue(filters):
	columns, data = _open_ticket_data(filters, only_overdue=True)
	late = _ticket_rows(filters, "and t.status_category = 'Resolved' and t.sd_resolution_sla = 'Breached'")
	for r in late:
		data.append(
			{
				"ticket": r.name,
				"subject": r.subject,
				"department": r.sd_service_department,
				"priority": r.priority,
				"status": r.status,
				"operational_stage": r.sd_operational_stage,
				"resolution_due": r.sd_resolution_due,
				"overdue": 1,
				"overdue_hours": hours(max(0.0, flt(r.sd_resolution_minutes) - 60 * flt(
					frappe.db.get_value("Helpdesk SLA Rule", r.sd_sla_rule, "resolution_hours") if r.sd_sla_rule else 0
				))),
				"requester": r.sd_requester_name or r.raised_by,
				"resolved_late": 1,
			}
		)
	columns.append(col("Resolved Late", "resolved_late", "Check", width=100))
	return columns, data


# ------------------------------------------------------------------ 5. SLA Compliance Report


def sla_compliance(filters):
	w = ticket_where(filters)
	rows = frappe.db.sql(
		f"""
		select t.sd_service_department as department, t.priority,
			count(*) as tickets,
			sum(t.sd_first_response_sla = 'Met') as fr_met, sum(t.sd_first_response_sla = 'Breached') as fr_breached,
			sum(t.sd_resolution_sla = 'Met') as res_met, sum(t.sd_resolution_sla = 'Breached') as res_breached,
			sum(t.status_category != 'Resolved' and t.sd_resolution_due < %(now)s) as open_overdue
		from {T} where 1=1 {w.sql()}
		group by t.sd_service_department, t.priority order by t.sd_service_department, t.priority""",
		w.params,
		as_dict=True,
	)
	settings = frappe.get_cached_doc("Helpdesk Service Desk Settings")
	data = []
	for r in rows:
		res_pct = pct(r.res_met, cint(r.res_met) + cint(r.res_breached))
		data.append(
			{
				**r,
				"department": r.department or "(Not routed)",
				"fr_pct": pct(r.fr_met, cint(r.fr_met) + cint(r.fr_breached)),
				"res_pct": res_pct,
				"target": flt(settings.target_sla_compliance),
				"meets_target": 1 if res_pct is not None and res_pct >= flt(settings.target_sla_compliance) else 0,
			}
		)
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Priority", "priority", "Link", "HD Ticket Priority", 90),
		col("Tickets", "tickets", "Int", width=80),
		col("First Response Met", "fr_met", "Int", width=130),
		col("First Response Breached", "fr_breached", "Int", width=150),
		col("First Response %", "fr_pct", "Percent", width=120),
		col("Resolution Met", "res_met", "Int", width=110),
		col("Resolution Breached", "res_breached", "Int", width=130),
		col("Resolution %", "res_pct", "Percent", width=110),
		col("Open & Overdue", "open_overdue", "Int", width=110),
		col("Target %", "target", "Percent", width=90),
		col("Meets Target", "meets_target", "Check", width=100),
	]
	return columns, data


# ------------------------------------------------------------------ 6. Average Working-Hour Resolution Report


def avg_resolution(filters):
	w = ticket_where(filters)
	rows = frappe.db.sql(
		f"""
		select t.sd_service_department as department, t.sd_category as category, t.priority,
			count(*) as resolved, avg(t.sd_resolution_minutes) as avg_res, min(t.sd_resolution_minutes) as min_res,
			max(t.sd_resolution_minutes) as max_res, avg(t.sd_excluded_wait_minutes) as avg_wait,
			avg(t.sd_first_response_minutes) as avg_fr
		from {T} where t.status_category = 'Resolved' {w.sql()}
		group by t.sd_service_department, t.sd_category, t.priority order by t.sd_service_department, t.sd_category""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"department": r.department,
			"category": r.category,
			"priority": r.priority,
			"resolved": r.resolved,
			"avg_resolution_hours": hours(r.avg_res),
			"min_resolution_hours": hours(r.min_res),
			"max_resolution_hours": hours(r.max_res),
			"avg_excluded_wait_hours": hours(r.avg_wait),
			"avg_first_response_hours": hours(r.avg_fr),
		}
		for r in rows
	]
	columns = [
		col("Department", "department", "Link", "Helpdesk Department", 150),
		col("Category", "category", "Link", "Helpdesk Service Category", 160),
		col("Priority", "priority", "Link", "HD Ticket Priority", 90),
		col("Resolved", "resolved", "Int", width=90),
		col("Avg Resolution (h)", "avg_resolution_hours", "Float", width=140),
		col("Min (h)", "min_resolution_hours", "Float", width=90),
		col("Max (h)", "max_resolution_hours", "Float", width=90),
		col("Avg Excluded Waiting (h)", "avg_excluded_wait_hours", "Float", width=170),
		col("Avg First Response (h)", "avg_first_response_hours", "Float", width=160),
	]
	return columns, data


# ------------------------------------------------------------------ 11. Priority-wise Ticket Report


def priority_wise(filters):
	w = ticket_where(filters)
	rows = frappe.db.sql(
		f"""
		select t.priority, count(*) as received, sum(t.status_category != 'Resolved') as open,
			sum(t.status_category = 'Resolved') as resolved,
			sum(t.status_category != 'Resolved' and t.sd_resolution_due < %(now)s) as overdue,
			avg(case when t.status_category = 'Resolved' then t.sd_resolution_minutes end) as avg_res,
			sum(t.sd_resolution_sla = 'Met') as met, sum(t.sd_resolution_sla = 'Breached') as breached
		from {T} where 1=1 {w.sql()} group by t.priority order by t.priority""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"priority": r.priority,
			"received": r.received,
			"open": r.open,
			"resolved": r.resolved,
			"overdue": r.overdue,
			"avg_resolution_hours": hours(r.avg_res),
			"sla_compliance": pct(r.met, cint(r.met) + cint(r.breached)),
		}
		for r in rows
	]
	columns = [
		col("Priority", "priority", "Link", "HD Ticket Priority", 100),
		col("Received", "received", "Int", width=90),
		col("Open", "open", "Int", width=80),
		col("Resolved", "resolved", "Int", width=90),
		col("Overdue", "overdue", "Int", width=90),
		col("Avg Resolution (h)", "avg_resolution_hours", "Float", width=140),
		col("Resolution SLA %", "sla_compliance", "Percent", width=130),
	]
	chart = bar_chart([d["priority"] or "-" for d in data], {"Received": [d["received"] for d in data]}, kind="pie")
	return columns, data, None, chart


# ------------------------------------------------------------------ 12. Monthly MIS Report


def monthly_mis(filters):
	w = ticket_where(filters)
	rows = frappe.db.sql(
		f"""
		select date_format(coalesce(t.sd_registered_on, t.creation), '%%Y-%%m') as month, count(*) as received,
			sum(t.status_category = 'Resolved') as resolved, sum(t.status = 'Closed') as closed,
			sum(t.sd_resolution_sla = 'Met') as met, sum(t.sd_resolution_sla = 'Breached') as breached,
			sum(t.sd_first_response_sla = 'Met') as fr_met, sum(t.sd_first_response_sla = 'Breached') as fr_breached,
			avg(case when t.status_category = 'Resolved' then t.sd_resolution_minutes end) as avg_res,
			sum(t.sd_reopen_count > 0) as reopened, avg(nullif(t.feedback_rating, 0)) as rating,
			sum(t.sd_transfer_count) as transfers
		from {T} where 1=1 {w.sql()} group by month order by month""",
		w.params,
		as_dict=True,
	)
	settings = frappe.get_cached_doc("Helpdesk Service Desk Settings")
	data = []
	for r in rows:
		data.append(
			{
				"month": r.month,
				"received": r.received,
				"resolved": r.resolved,
				"closed": r.closed,
				"sla_compliance": pct(r.met, cint(r.met) + cint(r.breached)),
				"first_response_compliance": pct(r.fr_met, cint(r.fr_met) + cint(r.fr_breached)),
				"avg_resolution_hours": hours(r.avg_res),
				"reopen_percent": pct(r.reopened, r.received),
				"satisfaction": round(flt(r.rating) * 5, 2) if r.rating else None,
				"transfers": cint(r.transfers),
			}
		)
	columns = [
		col("Month", "month", width=90),
		col("Received", "received", "Int", width=90),
		col("Resolved", "resolved", "Int", width=90),
		col("Closed", "closed", "Int", width=80),
		col("Resolution SLA %", "sla_compliance", "Percent", width=130),
		col("First Response %", "first_response_compliance", "Percent", width=130),
		col("Avg Resolution (h)", "avg_resolution_hours", "Float", width=140),
		col("Reopened %", "reopen_percent", "Percent", width=100),
		col("Satisfaction (/5)", "satisfaction", "Float", width=120),
		col("Department Transfers", "transfers", "Int", width=140),
	]
	chart = bar_chart([d["month"] for d in data], {"Received": [d["received"] for d in data], "Resolved": [d["resolved"] for d in data]}, kind="line")
	last = data[-1] if data else {}
	report_summary = [
		summary("SLA Target %", flt(settings.target_sla_compliance), "Percent", "Blue"),
		summary("Latest SLA %", last.get("sla_compliance") or 0, "Percent", "Green" if flt(last.get("sla_compliance")) >= flt(settings.target_sla_compliance) else "Red"),
		summary("Reopen Target % (below)", flt(settings.target_reopen_percent), "Percent", "Blue"),
		summary("Satisfaction Target", flt(settings.target_satisfaction), "Float", "Blue"),
	]
	return columns, data, None, chart, report_summary


# ------------------------------------------------------------------ 13. Reopened Ticket Report


def reopened(filters):
	w = ticket_where(filters, date_expr="r.reopened_on")
	rows = frappe.db.sql(
		f"""
		select r.name as log, r.ticket, r.reopen_number, r.reopened_on, r.reopened_by, r.source, r.reason,
			r.previous_status, r.previous_resolved_on, r.previous_resolution_minutes,
			t.sd_service_department as department, t.subject, t.status
		from `tabHelpdesk Ticket Reopen Log` r join {T} on t.name = r.ticket
		where 1=1 {w.sql()} order by r.reopened_on desc""",
		w.params,
		as_dict=True,
	)
	for r in rows:
		r["previous_resolution_hours"] = hours(r.pop("previous_resolution_minutes"))
	columns = [
		col("Reopen Log", "log", "Link", "Helpdesk Ticket Reopen Log", 130),
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Subject", "subject", width=180),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Reopen #", "reopen_number", "Int", width=80),
		col("Reopened On", "reopened_on", "Datetime", width=150),
		col("Reopened By", "reopened_by", width=150),
		col("Source", "source", width=120),
		col("Reason", "reason", width=250),
		col("Previous Status", "previous_status", width=110),
		col("Previously Resolved", "previous_resolved_on", "Datetime", width=150),
		col("Previous Resolution (h)", "previous_resolution_hours", "Float", width=150),
		col("Current Status", "status", width=110),
	]
	return columns, rows


# ------------------------------------------------------------------ 14. Category Analysis


def category_analysis(filters):
	w = ticket_where(filters)
	rows = frappe.db.sql(
		f"""
		select t.sd_category as category, t.sd_subcategory as subcategory, count(*) as received,
			sum(t.status_category != 'Resolved') as open, sum(t.status_category = 'Resolved') as resolved,
			avg(case when t.status_category = 'Resolved' then t.sd_resolution_minutes end) as avg_res,
			sum(t.sd_resolution_sla = 'Met') as met, sum(t.sd_resolution_sla = 'Breached') as breached,
			avg(t.sd_transfer_count) as avg_transfers, sum(t.sd_rework_count) as rework,
			sum(t.sd_reopen_count > 0) as reopened
		from {T} where 1=1 {w.sql()} group by t.sd_category, t.sd_subcategory order by received desc""",
		w.params,
		as_dict=True,
	)
	data = [
		{
			"category": r.category or "(Uncategorised)",
			"subcategory": r.subcategory,
			"received": r.received,
			"open": r.open,
			"resolved": r.resolved,
			"avg_resolution_hours": hours(r.avg_res),
			"sla_compliance": pct(r.met, cint(r.met) + cint(r.breached)),
			"avg_transfers": round(flt(r.avg_transfers), 2),
			"rework": cint(r.rework),
			"reopened": cint(r.reopened),
		}
		for r in rows
	]
	columns = [
		col("Category", "category", "Link", "Helpdesk Service Category", 180),
		col("Subcategory", "subcategory", "Link", "Helpdesk Service Category", 160),
		col("Received", "received", "Int", width=90),
		col("Open", "open", "Int", width=80),
		col("Resolved", "resolved", "Int", width=90),
		col("Avg Resolution (h)", "avg_resolution_hours", "Float", width=140),
		col("Resolution SLA %", "sla_compliance", "Percent", width=130),
		col("Avg Transfers", "avg_transfers", "Float", width=110),
		col("Rework", "rework", "Int", width=80),
		col("Reopened", "reopened", "Int", width=90),
	]
	chart = bar_chart([d["category"] for d in data[:10]], {"Received": [d["received"] for d in data[:10]]})
	return columns, data, None, chart


# ------------------------------------------------------------------ 22. Working-Hour Ticket Aging


def ticket_aging(filters):
	rows = _ticket_rows(filters, "and t.status_category != 'Resolved'", fields="t.name, t.sd_service_department, t.sd_registered_on, t.creation")
	labels = [b[2] for b in AGE_BUCKETS]
	matrix: dict[str, OrderedDict] = {}
	for r in rows:
		dept = r.sd_service_department or "(Not routed)"
		matrix.setdefault(dept, OrderedDict((label, 0) for label in labels))
		age = live_hours(r.sd_registered_on or r.creation, department=r.sd_service_department)
		matrix[dept][bucket(age)] += 1
	data = []
	for dept, counts in sorted(matrix.items()):
		row = {"department": dept, "total": sum(counts.values())}
		row.update({_slug(k): v for k, v in counts.items()})
		data.append(row)
	columns = [col("Department", "department", "Link", "Helpdesk Department", 160)]
	columns += [col(label, _slug(label), "Int", width=90) for label in labels]
	columns.append(col("Open Total", "total", "Int", width=100))
	chart = bar_chart(labels, {d["department"]: [d[_slug(l)] for l in labels] for d in data}, stacked=True)
	return columns, data, None, chart


def _slug(label: str) -> str:
	return "age_" + "".join(ch if ch.isalnum() else "_" for ch in label).strip("_").lower()


# ------------------------------------------------------------------ 34. Multi-Department Ticket History / 35. Repeated Transfer and Rework


def _stage_paths(ticket_names: list[str]) -> dict[str, list]:
	if not ticket_names:
		return {}
	stages = frappe.db.sql(
		"""select ticket, stage_number, department, status, total_minutes, transfer_wait_minutes, execution_minutes
		from `tabHelpdesk Department Workflow Stage` where ticket in %(t)s order by ticket, stage_number""",
		{"t": tuple(ticket_names)},
		as_dict=True,
	)
	out: dict[str, list] = {}
	for s in stages:
		out.setdefault(s.ticket, []).append(s)
	return out


def _history_rows(filters, extra_sql: str):
	rows = _ticket_rows(filters, extra_sql)
	paths = _stage_paths([r.name for r in rows])
	data = []
	for r in rows:
		stages = paths.get(r.name, [])
		data.append(
			{
				"ticket": r.name,
				"subject": r.subject,
				"path": " → ".join(f"{s.department}{'' if s.status in ('Completed', 'In Progress', 'On Hold', 'Accepted', 'Queued', 'Awaiting Acceptance') else ' (' + s.status + ')'}" for s in stages),
				"stages": len(stages),
				"departments": len({s.department for s in stages}),
				"transfers": cint(r.sd_transfer_count),
				"rework": cint(r.sd_rework_count),
				"reopened": cint(r.sd_reopen_count),
				"stage_hours": hours(sum(flt(s.total_minutes) for s in stages)),
				"execution_hours": hours(sum(flt(s.execution_minutes) for s in stages)),
				"status": r.status,
				"current_department": r.sd_service_department,
			}
		)
	columns = [
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Subject", "subject", width=180),
		col("Department Path", "path", width=320),
		col("Stages", "stages", "Int", width=70),
		col("Departments", "departments", "Int", width=100),
		col("Transfers", "transfers", "Int", width=90),
		col("Returns / Rework", "rework", "Int", width=120),
		col("Reopened", "reopened", "Int", width=90),
		col("Total Stage (h)", "stage_hours", "Float", width=120),
		col("Execution (h)", "execution_hours", "Float", width=110),
		col("Status", "status", width=110),
		col("Current Department", "current_department", "Link", "Helpdesk Department"),
	]
	return columns, data


def multi_department_history(filters):
	columns, data = _history_rows(filters, "and t.sd_stage_count > 1")
	return columns, [d for d in data if d["departments"] > 1 or d["stages"] > 1]


def repeated_transfer_rework(filters):
	threshold = cint(frappe.db.get_single_value("Helpdesk Service Desk Settings", "rework_alert_count")) or 2
	columns, data = _history_rows(
		filters, f"and (t.sd_transfer_count >= {threshold} or t.sd_rework_count >= 1 or t.sd_reopen_count >= 1)"
	)
	return columns, data
