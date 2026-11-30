"""Approval reports (spec §6.4 / §14: 15-21)."""

from __future__ import annotations

from collections import OrderedDict

import frappe
from frappe.utils import cint, flt

from .common import SHORT_BUCKETS, Where, bar_chart, bucket, can_see_amounts, col, hours, live_hours, pct, summary


def _where(filters) -> Where:
	w = Where(filters)
	w.dates("a.requested_on")
	w.eq("department", "a.requesting_department").eq("approver", "a.approver").eq("approval_type", "a.approval_type")
	w.eq("approval_status", "a.status").eq("ticket", "a.ticket").eq("sla", "a.sla_state")
	if (filters or {}).get("approval_level"):
		w.add("a.approval_level = %(approval_level)s", approval_level=cint(filters.get("approval_level")))
	w.scope("a.requesting_department", "a.approver_department", user_exprs=("a.approver", "a.requesting_employee"))
	return w


def _rows(filters, extra: str = ""):
	w = _where(filters)
	return frappe.db.sql(
		f"select a.* from `tabHelpdesk Approval Log` a where 1=1 {extra} {w.sql()} order by a.requested_on desc",
		w.params,
		as_dict=True,
	)


def _waited(a) -> float:
	return hours(a.pending_minutes) if a.status != "Pending" else live_hours(a.requested_on)


# ------------------------------------------------------------------ 15. Pending Approval Register


def pending_register(filters):
	rows = _rows(filters, "and a.status = 'Pending'")
	show_amount = can_see_amounts()
	data = []
	for a in rows:
		waited = _waited(a)
		row = {
			"approval": a.name,
			"ticket": a.ticket,
			"approval_type": a.approval_type,
			"level": a.approval_level,
			"approver": a.approver,
			"requesting_department": a.requesting_department,
			"requesting_employee": a.requesting_employee,
			"request_details": a.request_details,
			"requested_on": a.requested_on,
			"due_on": a.due_on,
			"pending_hours": waited,
			"delay_hours": round(max(0.0, waited - flt(a.sla_target_hours)), 2) if flt(a.sla_target_hours) else 0,
			"overdue": 1 if flt(a.sla_target_hours) and waited > flt(a.sla_target_hours) else 0,
			"reminders": cint(a.reminder_count),
			"escalation_level": cint(a.escalation_level),
			"resubmission": cint(a.resubmission_count),
		}
		if show_amount:
			row["amount"] = a.amount
		data.append(row)
	columns = [
		col("Approval", "approval", "Link", "Helpdesk Approval Log", 120),
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Type", "approval_type", width=110),
		col("Level", "level", "Int", width=60),
		col("Approver", "approver", "Link", "User", 160),
		col("Requesting Dept", "requesting_department", "Link", "Helpdesk Department"),
		col("Requested By", "requesting_employee", "Link", "User", 150),
		col("Request", "request_details", width=200),
		col("Requested On", "requested_on", "Datetime", width=150),
		col("Due", "due_on", "Datetime", width=150),
		col("Pending (h)", "pending_hours", "Float", width=100),
		col("Delay Beyond SLA (h)", "delay_hours", "Float", width=140),
		col("Overdue", "overdue", "Check", width=80),
		col("Reminders", "reminders", "Int", width=90),
		col("Escalation Level", "escalation_level", "Int", width=110),
		col("Resubmission #", "resubmission", "Int", width=110),
	]
	if show_amount:
		columns.insert(8, col("Amount", "amount", "Currency", width=110))
	report_summary = [
		summary("Pending Approvals", len(data), indicator="Orange"),
		summary("Overdue", sum(d["overdue"] for d in data), indicator="Red"),
	]
	return columns, data, None, None, report_summary


# ------------------------------------------------------------------ grouped analyses


def _grouped(filters, key_fn, key_columns):
	rows = _rows(filters)
	groups: dict[tuple, list] = OrderedDict()
	for a in rows:
		groups.setdefault(key_fn(a), []).append(a)
	data = []
	for key, items in sorted(groups.items(), key=lambda kv: tuple(str(k) for k in kv[0])):
		decided = [a for a in items if a.status not in ("Pending", "Cancelled")]
		met = sum(1 for a in decided if a.sla_state == "Met")
		breached = sum(1 for a in decided if a.sla_state == "Breached")
		waited = [_waited(a) for a in items if a.status != "Cancelled"]
		row = dict(zip([c["fieldname"] for c in key_columns], key))
		row.update(
			{
				"requests": len(items),
				"decided": len(decided),
				"pending": sum(1 for a in items if a.status == "Pending"),
				"approved": sum(1 for a in items if a.status == "Approved"),
				"rejected_returned": sum(1 for a in items if a.status in ("Rejected", "Returned for Clarification")),
				"avg_wait_hours": round(sum(waited) / len(waited), 2) if waited else 0,
				"max_wait_hours": round(max(waited), 2) if waited else 0,
				"total_wait_hours": round(sum(waited), 2),
				"total_delay_hours": round(sum(max(0.0, _waited(a) - flt(a.sla_target_hours)) for a in items if flt(a.sla_target_hours) and a.status != "Cancelled"), 2),
				"sla_compliance": pct(met, met + breached),
			}
		)
		data.append(row)
	columns = key_columns + [
		col("Requests", "requests", "Int", width=90),
		col("Decided", "decided", "Int", width=80),
		col("Pending", "pending", "Int", width=80),
		col("Approved", "approved", "Int", width=90),
		col("Rejected / Returned", "rejected_returned", "Int", width=130),
		col("Avg Wait (h)", "avg_wait_hours", "Float", width=100),
		col("Max Wait (h)", "max_wait_hours", "Float", width=100),
		col("Total Wait (h)", "total_wait_hours", "Float", width=110),
		col("Delay Beyond SLA (h)", "total_delay_hours", "Float", width=140),
		col("Approval SLA %", "sla_compliance", "Percent", width=120),
	]
	return columns, data


def approver_delay(filters):
	return _grouped(filters, lambda a: (a.approver,), [col("Approver", "approver", "Link", "User", 170)])


def department_approval_delay(filters):
	return _grouped(filters, lambda a: (a.requesting_department,), [col("Requesting Department", "department", "Link", "Helpdesk Department", 170)])


def level_analysis(filters):
	return _grouped(
		filters,
		lambda a: (cint(a.approval_level), a.approval_type),
		[col("Level", "level", "Int", width=70), col("Type", "approval_type", width=120)],
	)


def sla_compliance(filters):
	columns, data = _grouped(
		filters,
		lambda a: (a.approval_type, a.approver_department),
		[col("Type", "approval_type", width=120), col("Approver Department", "approver_department", "Link", "Helpdesk Department", 160)],
	)
	chart = bar_chart([f"{d['approval_type']}" for d in data], {"SLA %": [d["sla_compliance"] or 0 for d in data]})
	return columns, data, None, chart


# ------------------------------------------------------------------ 20. Approval Aging


def aging(filters):
	rows = _rows(filters, "and a.status = 'Pending'")
	labels = [b[2] for b in SHORT_BUCKETS]
	matrix: dict[str, dict] = OrderedDict()
	for a in rows:
		row = matrix.setdefault(a.approver, {"approver": a.approver, **{_slug(l): 0 for l in labels}, "total": 0})
		row[_slug(bucket(_waited(a), SHORT_BUCKETS))] += 1
		row["total"] += 1
	columns = [col("Approver", "approver", "Link", "User", 170)] + [col(l, _slug(l), "Int", width=90) for l in labels]
	columns.append(col("Pending Total", "total", "Int", width=100))
	data = list(matrix.values())
	chart = bar_chart(labels, {"Pending approvals": [sum(d[_slug(l)] for d in data) for l in labels]})
	return columns, data, None, chart


def _slug(label: str) -> str:
	return "age_" + "".join(ch if ch.isalnum() else "_" for ch in label).strip("_").lower()


# ------------------------------------------------------------------ 21. Rejected and Returned Approval Report


def rejected_returned(filters):
	rows = _rows(filters, "and a.status in ('Rejected', 'Returned for Clarification')")
	resubmitted = {
		r.previous_approval: r.name
		for r in frappe.get_all(
			"Helpdesk Approval Log", {"previous_approval": ["in", [a.name for a in rows] or [""]]}, ["name", "previous_approval"]
		)
	}
	data = [
		{
			"approval": a.name,
			"ticket": a.ticket,
			"approval_type": a.approval_type,
			"level": a.approval_level,
			"approver": a.approver,
			"requesting_department": a.requesting_department,
			"status": a.status,
			"decided_on": a.decided_on,
			"waited_hours": hours(a.pending_minutes),
			"approver_remarks": a.approver_remarks,
			"resubmitted_as": resubmitted.get(a.name),
			"resubmission_of": a.previous_approval,
		}
		for a in rows
	]
	columns = [
		col("Approval", "approval", "Link", "Helpdesk Approval Log", 120),
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Type", "approval_type", width=110),
		col("Level", "level", "Int", width=60),
		col("Approver", "approver", "Link", "User", 160),
		col("Requesting Dept", "requesting_department", "Link", "Helpdesk Department"),
		col("Decision", "status", width=170),
		col("Decided On", "decided_on", "Datetime", width=150),
		col("Waited (h)", "waited_hours", "Float", width=90),
		col("Approver Remarks", "approver_remarks", width=220),
		col("Resubmitted As", "resubmitted_as", "Link", "Helpdesk Approval Log", 120),
		col("Resubmission Of", "resubmission_of", "Link", "Helpdesk Approval Log", 120),
	]
	return columns, data
