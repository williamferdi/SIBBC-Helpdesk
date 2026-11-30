"""Requester clarification reports (spec §7.6 / §14: 36-42)."""

from __future__ import annotations

from collections import OrderedDict, defaultdict

import frappe
from frappe.utils import cint, flt, now_datetime

from .common import SHORT_BUCKETS, Where, bar_chart, bucket, col, hours, live_hours, net_hours, pct, summary


def _where(filters) -> Where:
	w = Where(filters)
	w.dates("c.requested_on")
	w.eq("department", "c.department").eq("requester", "c.requested_from").eq("employee", "c.requested_by")
	w.eq("clarification_status", "c.status").eq("ticket", "c.ticket").eq("clarification_category", "c.clarification_category")
	w.eq("sla", "c.sla_state")
	w.scope("c.department", user_exprs=("c.requested_by",))
	return w


def _rows(filters, extra: str = ""):
	w = _where(filters)
	return frappe.db.sql(
		f"select c.* from `tabHelpdesk Clarification Log` c where 1=1 {extra} {w.sql()} order by c.requested_on desc",
		w.params,
		as_dict=True,
	)


def _waited(c) -> float:
	return live_hours(c.requested_on, department=c.department) if c.status == "Pending" else hours(c.response_minutes)


# ------------------------------------------------------------------ 36. Requester Clarification Pending Register


def pending_register(filters):
	rows = _rows(filters, "and c.status = 'Pending'")
	data = []
	for c in rows:
		age = _waited(c)
		target = flt(c.sla_target_hours)
		data.append(
			{
				"clarification": c.name,
				"ticket": c.ticket,
				"department": c.department,
				"category": c.clarification_category,
				"requested_by": c.requested_by,
				"requested_from": c.requested_from,
				"requested_on": c.requested_on,
				"due_on": c.due_on,
				"age_hours": age,
				"overdue": 1 if target and age > target else 0,
				"reminders": cint(c.reminder_count),
				"escalation_level": cint(c.escalation_level),
				"question": c.description,
			}
		)
	columns = [
		col("Clarification", "clarification", "Link", "Helpdesk Clarification Log", 120),
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Category", "category", width=170),
		col("Asked By", "requested_by", "Link", "User", 150),
		col("Requester", "requested_from", width=180),
		col("Requested On", "requested_on", "Datetime", width=150),
		col("Due", "due_on", "Datetime", width=150),
		col("Pending Age (h)", "age_hours", "Float", width=110),
		col("Overdue", "overdue", "Check", width=80),
		col("Reminders", "reminders", "Int", width=90),
		col("Escalation Level", "escalation_level", "Int", width=110),
		col("Question", "question", width=250),
	]
	report_summary = [
		summary("Tickets Awaiting Requester", len({d["ticket"] for d in data}), indicator="Orange"),
		summary("Pending Clarifications", len(data), indicator="Orange"),
		summary("Overdue", sum(d["overdue"] for d in data), indicator="Red"),
	]
	return columns, data, None, None, report_summary


# ------------------------------------------------------------------ grouped analyses


def _grouped(filters, key_fn, key_columns, net_by_ticket: bool = False):
	rows = _rows(filters)
	groups: dict[tuple, list] = OrderedDict()
	for c in rows:
		groups.setdefault(key_fn(c), []).append(c)
	now = now_datetime()
	data = []
	for key, items in sorted(groups.items(), key=lambda kv: tuple(str(k) for k in kv[0])):
		answered = [c for c in items if c.status == "Responded"]
		met = sum(1 for c in answered if c.sla_state == "Met")
		breached = sum(1 for c in answered if c.sla_state == "Breached")
		waits = [_waited(c) for c in items if c.status != "Cancelled"]
		row = dict(zip([col_["fieldname"] for col_ in key_columns], key))
		row.update(
			{
				"requests": len(items),
				"responded": len(answered),
				"pending": sum(1 for c in items if c.status == "Pending"),
				"cancelled": sum(1 for c in items if c.status == "Cancelled"),
				"tickets": len({c.ticket for c in items}),
				"avg_response_hours": round(sum(hours(c.response_minutes) for c in answered) / len(answered), 2) if answered else 0,
				"max_wait_hours": round(max(waits), 2) if waits else 0,
				"total_wait_hours": round(sum(waits), 2),
				"sla_compliance": pct(met, met + breached),
			}
		)
		if net_by_ticket:
			per_ticket = defaultdict(list)
			for c in items:
				if c.status != "Cancelled":
					per_ticket[c.ticket].append((c.requested_on, c.response_on or now))
			row["net_wait_hours"] = round(sum(net_hours(ivs, department=c.department) for ivs in per_ticket.values()), 2)
		data.append(row)
	columns = key_columns + [
		col("Requests", "requests", "Int", width=90),
		col("Responded", "responded", "Int", width=100),
		col("Pending", "pending", "Int", width=80),
		col("Cancelled", "cancelled", "Int", width=90),
		col("Tickets", "tickets", "Int", width=80),
		col("Avg Response (h)", "avg_response_hours", "Float", width=130),
		col("Max Wait (h)", "max_wait_hours", "Float", width=100),
		col("Total Wait (h)", "total_wait_hours", "Float", width=110),
		col("Response SLA %", "sla_compliance", "Percent", width=120),
	]
	if net_by_ticket:
		columns.append(col("Net Wait, Overlaps Once (h)", "net_wait_hours", "Float", width=190))
	return columns, data


def requester_avg_response(filters):
	return _grouped(filters, lambda c: (c.requested_from,), [col("Requester", "requester", width=220)])


def department_wait(filters):
	return _grouped(filters, lambda c: (c.department,), [col("Department", "department", "Link", "Helpdesk Department", 160)], net_by_ticket=True)


def agent_requests(filters):
	return _grouped(filters, lambda c: (c.requested_by,), [col("Agent", "agent", "Link", "User", 170)])


def sla_compliance(filters):
	columns, data = _grouped(
		filters,
		lambda c: (c.department, c.clarification_category),
		[col("Department", "department", "Link", "Helpdesk Department", 160), col("Category", "category", width=180)],
	)
	return columns, data


# ------------------------------------------------------------------ 41. Clarification Aging Report


def aging(filters):
	rows = _rows(filters, "and c.status = 'Pending'")
	labels = [b[2] for b in SHORT_BUCKETS]
	matrix: dict[str, dict] = OrderedDict()
	for c in rows:
		key = c.department or "(None)"
		row = matrix.setdefault(key, {"department": key, **{_slug(l): 0 for l in labels}, "total": 0})
		row[_slug(bucket(_waited(c), SHORT_BUCKETS))] += 1
		row["total"] += 1
	columns = [col("Department", "department", "Link", "Helpdesk Department", 160)] + [col(l, _slug(l), "Int", width=90) for l in labels]
	columns.append(col("Pending Total", "total", "Int", width=100))
	data = list(matrix.values())
	chart = bar_chart(labels, {"Pending clarifications": [sum(d[_slug(l)] for d in data) for l in labels]})
	return columns, data, None, chart


def _slug(label: str) -> str:
	return "age_" + "".join(ch if ch.isalnum() else "_" for ch in label).strip("_").lower()


# ------------------------------------------------------------------ 42. Repeated Clarification Requests Report


def repeated(filters):
	rows = _rows(filters)
	per_ticket: dict[str, list] = defaultdict(list)
	for c in rows:
		per_ticket[c.ticket].append(c)
	data = []
	now = now_datetime()
	for ticket, items in per_ticket.items():
		if len(items) < 2:
			continue
		items.sort(key=lambda c: c.requested_on)
		data.append(
			{
				"ticket": ticket,
				"department": items[0].department,
				"requester": items[0].requested_from,
				"requests": len(items),
				"pending": sum(1 for c in items if c.status == "Pending"),
				"net_wait_hours": net_hours(
					[(c.requested_on, c.response_on or now) for c in items if c.status != "Cancelled"], department=items[0].department
				),
				"clarifications": ", ".join(c.name for c in items),
				"categories": ", ".join(sorted({c.clarification_category for c in items})),
			}
		)
	data.sort(key=lambda d: -d["requests"])
	columns = [
		col("Ticket", "ticket", "Link", "HD Ticket", 90),
		col("Department", "department", "Link", "Helpdesk Department"),
		col("Requester", "requester", width=180),
		col("Clarification Cycles", "requests", "Int", width=130),
		col("Pending", "pending", "Int", width=80),
		col("Requester Wait, Overlaps Once (h)", "net_wait_hours", "Float", width=220),
		col("Clarifications", "clarifications", width=260),
		col("Categories", "categories", width=220),
	]
	return columns, data
