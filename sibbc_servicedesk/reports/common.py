"""Shared building blocks for the Service Desk MIS (spec §12-§14).

- Row-level scope: Script Reports bypass document permissions, so every query applies
  ``allowed_departments``: management / administrators see everything, department heads,
  coordinators and agents only their departments, approvers their own approvals.
- Working-hour figures come from the stored engine values (refreshed every 15 min) or are
  computed live for pending items; reports show hours.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_datetime, getdate, now_datetime

from sibbc_servicedesk.engine.calendar_loader import minutes_between, union_minutes

FULL_ACCESS_ROLES = {"System Manager", "Helpdesk Administrator", "Management Viewer"}
STAGE_OPEN = ("Transfer Initiated", "Awaiting Acceptance", "Accepted", "Queued", "In Progress", "On Hold")
AGE_BUCKETS = ((0, 8, "0-8 h"), (8, 16, "8-16 h"), (16, 40, "16-40 h"), (40, 80, "40-80 h"), (80, None, "> 80 h"))
SHORT_BUCKETS = ((0, 4, "0-4 h"), (4, 8, "4-8 h"), (8, 16, "8-16 h"), (16, 40, "16-40 h"), (40, None, "> 40 h"))


# ------------------------------------------------------------------ scope


def full_access(user: str | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or bool(FULL_ACCESS_ROLES & set(frappe.get_roles(user)))


def allowed_departments(user: str | None = None) -> list[str] | None:
	"""None = everything; otherwise the departments the user belongs to (may be empty)."""
	user = user or frappe.session.user
	if full_access(user):
		return None
	depts = set(
		frappe.db.sql_list(
			"select parent from `tabHelpdesk Department Member` where user=%s and parenttype='Helpdesk Department'", user
		)
	)
	depts |= set(frappe.db.sql_list("select name from `tabHelpdesk Department` where department_head=%s or coordinator=%s", (user, user)))
	teams = frappe.db.sql_list("select parent from `tabHD Team Member` where user=%s", user)
	if teams:
		depts |= set(frappe.get_all("Helpdesk Department", {"hd_team": ["in", teams]}, pluck="name"))
	return sorted(depts)


def can_see_amounts(user: str | None = None) -> bool:
	"""Approval amounts are permlevel 1 (spec §16: financial data restricted)."""
	user = user or frappe.session.user
	return user == "Administrator" or bool(
		{"System Manager", "Helpdesk Administrator", "Helpdesk Finance", "Approver"} & set(frappe.get_roles(user))
	)


# ------------------------------------------------------------------ conditions


class Where:
	"""Collects SQL conditions + parameters from report filters."""

	def __init__(self, filters):
		self.f = frappe._dict(filters or {})
		self.parts: list[str] = []
		self.params: dict = {"now": now_datetime()}

	def add(self, sql: str, **params):
		self.parts.append(sql)
		self.params.update(params)
		return self

	def sql(self) -> str:
		return "".join(f" and {p}" for p in self.parts)

	def dates(self, expr: str):
		if self.f.get("from_date"):
			self.add(f"{expr} >= %(from_date)s", from_date=getdate(self.f.from_date))
		if self.f.get("to_date"):
			self.add(f"{expr} < %(to_date_next)s", to_date_next=add_days(getdate(self.f.to_date), 1))
		return self

	def eq(self, key: str, expr: str):
		if self.f.get(key):
			self.add(f"{expr} = %({key})s", **{key: self.f.get(key)})
		return self

	def like_json(self, key: str, expr: str):
		if self.f.get(key):
			self.add(f"{expr} like %({key}_like)s", **{f"{key}_like": f'%"{self.f.get(key)}"%'})
		return self

	def category(self, cat_expr: str, sub_expr: str):
		if self.f.get("category"):
			self.add(f"({cat_expr} = %(category)s or {sub_expr} = %(category)s)", category=self.f.category)
		return self

	def scope(self, *dept_exprs: str, user_exprs: tuple[str, ...] = ()):
		allowed = allowed_departments()
		if allowed is None:
			return self
		ors = [f"{e} in %(scope_depts)s" for e in dept_exprs] if allowed else []
		ors += [f"{e} = %(scope_user)s" for e in user_exprs]
		self.add("(" + (" or ".join(ors) or "1=0") + ")", scope_depts=tuple(allowed) or ("",), scope_user=frappe.session.user)
		return self


def ticket_where(filters, alias: str = "t", date_expr: str | None = None) -> Where:
	w = Where(filters)
	w.dates(date_expr or f"coalesce({alias}.sd_registered_on, {alias}.creation)")
	w.eq("department", f"{alias}.sd_service_department")
	w.eq("requesting_department", f"{alias}.sd_requesting_department")
	w.category(f"{alias}.sd_category", f"{alias}.sd_subcategory")
	w.eq("priority", f"{alias}.priority").eq("status", f"{alias}.status").eq("requester", f"{alias}.raised_by")
	w.eq("sla", f"{alias}.sd_resolution_sla")
	w.like_json("employee", f"{alias}._assign")
	w.scope(f"{alias}.sd_service_department", f"{alias}.sd_requesting_department")
	return w


# ------------------------------------------------------------------ formatting


def col(label: str, fieldname: str, fieldtype: str = "Data", options: str | None = None, width: int = 120) -> dict:
	c = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
	if options:
		c["options"] = options
	return c


def hours(minutes) -> float:
	return round(flt(minutes) / 60.0, 2)


def pct(part, whole) -> float | None:
	return round(100.0 * flt(part) / flt(whole), 1) if flt(whole) else None


def live_hours(start, end=None, department: str | None = None) -> float:
	return hours(minutes_between(start, end or now_datetime(), department=department)) if start else 0.0


def bucket(value_hours: float, buckets=AGE_BUCKETS) -> str:
	for lo, hi, label in buckets:
		if value_hours >= lo and (hi is None or value_hours < hi):
			return label
	return buckets[-1][2]


def net_hours(intervals, department: str | None = None) -> float:
	"""Working hours covered by intervals, overlaps counted once (spec §2, §9)."""
	return hours(union_minutes([(s, e) for s, e in intervals if s], department=department))


def bar_chart(labels, datasets: dict, kind: str = "bar", stacked: bool = False) -> dict:
	chart = {
		"data": {"labels": list(labels), "datasets": [{"name": _(n), "values": list(v)} for n, v in datasets.items()]},
		"type": kind,
	}
	if stacked:
		chart["barOptions"] = {"stacked": 1}
	return chart


def summary(label: str, value, datatype: str = "Int", indicator: str = "Blue") -> dict:
	return {"label": _(label), "value": value, "datatype": datatype, "indicator": indicator}


def service_departments() -> list[str]:
	allowed = allowed_departments()
	names = frappe.get_all("Helpdesk Department", {"is_service_department": 1, "disabled": 0}, pluck="name", order_by="name")
	return [d for d in names if allowed is None or d in allowed]


def is_after(moment) -> bool:
	return bool(moment) and get_datetime(moment) < now_datetime()
