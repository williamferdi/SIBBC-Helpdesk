"""Employee performance / workload (spec §14: 8, 25; §15 balanced indicators)."""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.utils import cint, flt

from .common import Where, col, hours, live_hours, pct


def _stage_where(filters) -> Where:
	w = Where(filters)
	w.dates("s.transfer_initiated_on")
	w.eq("department", "s.department").eq("employee", "s.assigned_employee")
	w.scope("s.department", user_exprs=("s.assigned_employee",))
	return w


def employee_performance(filters):
	"""Not just tickets closed (spec §15): SLA, processing time, quality / rework, holds outside
	the employee's control are excluded from execution time already."""
	w = _stage_where(filters)
	stages = frappe.db.sql(
		f"""select s.assigned_employee as employee, s.department, count(*) as stages,
			sum(s.status = 'Completed') as completed, avg(case when s.status = 'Completed' then s.execution_minutes end) as avg_exec,
			sum(s.processing_sla = 'Met') as met, sum(s.processing_sla = 'Breached') as breached,
			sum(s.status = 'Returned') as returned, sum(s.paused_minutes) as excluded
		from `tabHelpdesk Department Workflow Stage` s where s.assigned_employee is not null {w.sql()}
		group by s.assigned_employee, s.department order by s.assigned_employee""",
		w.params,
		as_dict=True,
	)
	aw = Where(filters)
	aw.dates("coalesce(x.start_on, x.creation)").eq("department", "x.department").eq("employee", "x.assigned_employee")
	aw.scope("x.department", user_exprs=("x.assigned_employee",))
	acts = frappe.db.sql(
		f"""select x.assigned_employee as employee, x.department, sum(x.status = 'Completed') as done, sum(x.overrun) as overruns
		from `tabHelpdesk Activity Log` x where x.assigned_employee is not null {aw.sql()} group by x.assigned_employee, x.department""",
		aw.params,
		as_dict=True,
	)
	cw = Where(filters)
	cw.dates("c.requested_on").eq("department", "c.department").eq("employee", "c.requested_by")
	cw.scope("c.department", user_exprs=("c.requested_by",))
	clar = frappe.db.sql(
		f"""select c.requested_by as employee, c.department, count(*) as n from `tabHelpdesk Clarification Log` c
		where 1=1 {cw.sql()} group by c.requested_by, c.department""",
		cw.params,
		as_dict=True,
	)
	act_map = {(a.employee, a.department): a for a in acts}
	clar_map = {(c.employee, c.department): c.n for c in clar}
	data = []
	for s in stages:
		a = act_map.get((s.employee, s.department)) or frappe._dict()
		data.append(
			{
				"employee": s.employee,
				"employee_name": frappe.db.get_value("User", s.employee, "full_name"),
				"department": s.department,
				"stages": s.stages,
				"completed": s.completed,
				"avg_execution_hours": hours(s.avg_exec),
				"processing_sla": pct(s.met, cint(s.met) + cint(s.breached)),
				"breaches": cint(s.breached),
				"returned": cint(s.returned),
				"excluded_wait_hours": hours(s.excluded),
				"activities_completed": cint(a.done),
				"activity_overruns": cint(a.overruns),
				"clarifications_raised": cint(clar_map.get((s.employee, s.department))),
			}
		)
	columns = [
		col("Employee", "employee", "Link", "User", 170),
		col("Name", "employee_name", width=140),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Stages Handled", "stages", "Int", width=110),
		col("Completed", "completed", "Int", width=90),
		col("Avg Execution (h)", "avg_execution_hours", "Float", width=130),
		col("Processing SLA %", "processing_sla", "Percent", width=130),
		col("SLA Breaches", "breaches", "Int", width=100),
		col("Returned / Rework", "returned", "Int", width=120),
		col("Waits Outside Control (h)", "excluded_wait_hours", "Float", width=170),
		col("Activities Done", "activities_completed", "Int", width=110),
		col("Activity Overruns", "activity_overruns", "Int", width=120),
		col("Clarifications Raised", "clarifications_raised", "Int", width=140),
	]
	return columns, data


def employee_workload(filters):
	w = Where(filters)
	w.eq("department", "s.department").eq("employee", "s.assigned_employee")
	w.scope("s.department", user_exprs=("s.assigned_employee",))
	stages = frappe.db.sql(
		f"""select s.assigned_employee as employee, s.department, s.status, s.accepted_on, s.department as dept
		from `tabHelpdesk Department Workflow Stage` s
		where s.assigned_employee is not null and s.status in ('Accepted', 'Queued', 'In Progress', 'On Hold') {w.sql()}""",
		w.params,
		as_dict=True,
	)
	aw = Where(filters)
	aw.eq("department", "x.department").eq("employee", "x.assigned_employee")
	aw.scope("x.department", user_exprs=("x.assigned_employee",))
	acts = frappe.db.sql(
		f"""select x.assigned_employee as employee, x.department, x.status, x.estimated_hours, x.working_minutes
		from `tabHelpdesk Activity Log` x
		where x.assigned_employee is not null and x.status in ('Pending', 'In Progress', 'On Hold') {aw.sql()}""",
		aw.params,
		as_dict=True,
	)
	rows: dict[tuple, dict] = defaultdict(lambda: defaultdict(float))
	for s in stages:
		r = rows[(s.employee, s.department)]
		r["queued"] += s.status in ("Accepted", "Queued")
		r["in_progress"] += s.status == "In Progress"
		r["on_hold"] += s.status == "On Hold"
		r["oldest"] = max(r["oldest"], live_hours(s.accepted_on, department=s.department) if s.accepted_on else 0)
	for a in acts:
		r = rows[(a.employee, a.department)]
		r["activities"] += 1
		r["remaining_estimate"] += max(0.0, flt(a.estimated_hours) - hours(a.working_minutes))
	data = []
	for (employee, department), r in sorted(rows.items(), key=lambda kv: -(kv[1]["queued"] + kv[1]["in_progress"] + kv[1]["on_hold"])):
		data.append(
			{
				"employee": employee,
				"department": department,
				"queued": int(r["queued"]),
				"in_progress": int(r["in_progress"]),
				"on_hold": int(r["on_hold"]),
				"open_stages": int(r["queued"] + r["in_progress"] + r["on_hold"]),
				"open_activities": int(r["activities"]),
				"remaining_estimate_hours": round(r["remaining_estimate"], 2),
				"oldest_hours": round(r["oldest"], 2),
			}
		)
	columns = [
		col("Employee", "employee", "Link", "User", 170),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Queued", "queued", "Int", width=80),
		col("In Progress", "in_progress", "Int", width=100),
		col("On Hold", "on_hold", "Int", width=80),
		col("Open Stages", "open_stages", "Int", width=100),
		col("Open Activities", "open_activities", "Int", width=110),
		col("Remaining Estimate (h)", "remaining_estimate_hours", "Float", width=150),
		col("Oldest Since Acceptance (h)", "oldest_hours", "Float", width=180),
	]
	return columns, data
