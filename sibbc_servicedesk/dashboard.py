"""Number-card data for the Service Desk workspaces (spec §12 management, §13 operational).

Every card is scoped to the viewer's departments (``allowed_departments``) and links to the
report holding the underlying records (drill-down).
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime, today

from sibbc_servicedesk.engine.calendar_loader import minutes_between
from sibbc_servicedesk.reports.common import allowed_departments


def _scope(column: str, params: dict, users: tuple[str, ...] = ()) -> str:
	allowed = allowed_departments()
	if allowed is None:
		return ""
	params["scope_depts"] = tuple(allowed) or ("",)
	params["scope_user"] = frappe.session.user
	ors = [f"{column} in %(scope_depts)s"] + [f"{u} = %(scope_user)s" for u in users]
	return " and (" + " or ".join(ors) + ")"


def _value(sql: str, params: dict | None = None) -> float:
	r = frappe.db.sql(sql, params or {})
	return flt(r[0][0]) if r and r[0][0] is not None else 0


def _tickets(where: str, params: dict | None = None) -> float:
	params = dict(params or {}, now=now_datetime(), today=getdate(today()))
	return _value(f"select count(*) from `tabHD Ticket` t where {where} {_scope('t.sd_service_department', params)}", params)


def _card(value, report: str | None = None, fieldtype: str = "Int", route_options: dict | None = None) -> dict:
	out = {"value": round(value, 2) if fieldtype != "Int" else cint(value), "fieldtype": fieldtype}
	if report:
		out["route"] = ["query-report", report]
		out["route_options"] = route_options or {}
	return out


APPROVAL_LIST = ["List", "Helpdesk Approval Log"]


def _approval_card(value, mine: bool = False, overdue: bool = False) -> dict:
	"""Approval counts open the approval list itself (where the approver decides), not a report."""
	options = {"status": "Pending"}
	if mine:
		options["approver"] = frappe.session.user
	if overdue:
		options["due_on"] = ["<", str(now_datetime())]
	return {"value": cint(value), "fieldtype": "Int", "route": APPROVAL_LIST, "route_options": options}


OPEN = "t.status_category != 'Resolved'"


# ------------------------------------------------------------------ management (spec §12)


def total_tickets():
	return _card(_tickets("1=1"), "Daily Ticket Register")


def open_tickets():
	return _card(_tickets(OPEN), "Open and Pending Ticket Report")


def resolved_tickets():
	return _card(_tickets("t.status = 'Resolved'"), "Daily Ticket Register", route_options={"status": "Resolved"})


def closed_tickets():
	return _card(_tickets("t.status = 'Closed'"), "Daily Ticket Register", route_options={"status": "Closed"})


def overdue_tickets():
	return _card(_tickets(f"{OPEN} and t.sd_resolution_due < %(now)s"), "Overdue Ticket Report")


def awaiting_clarification():
	return _card(_tickets(f"{OPEN} and t.sd_pending_clarifications > 0"), "Requester Clarification Pending Register")


def pending_approvals():
	params = {}
	where = _scope("a.requesting_department", params, users=("a.approver",))
	return _approval_card(_value(f"select count(*) from `tabHelpdesk Approval Log` a where a.status = 'Pending' {where}", params))


def overdue_approvals():
	params = {"now": now_datetime()}
	where = _scope("a.requesting_department", params, users=("a.approver",))
	return _approval_card(
		_value(f"select count(*) from `tabHelpdesk Approval Log` a where a.status = 'Pending' and a.due_on < %(now)s {where}", params),
		overdue=True,
	)


def pending_transfers():
	params = {}
	where = _scope("h.to_department", params)
	return _card(
		_value(f"select count(*) from `tabHelpdesk Department Handover Log` h where h.status = 'Pending' {where}", params),
		"Pending Transfer Report",
	)


def unaccepted_handovers():
	params = {"now": now_datetime()}
	where = _scope("h.to_department", params)
	return _card(
		_value(
			f"select count(*) from `tabHelpdesk Department Handover Log` h where h.status = 'Pending' and h.acceptance_due < %(now)s {where}",
			params,
		),
		"Pending Transfer Report",
	)


def queue_backlog():
	params = {}
	where = _scope("s.department", params)
	return _card(
		_value(
			f"select count(*) from `tabHelpdesk Department Workflow Stage` s where s.status in ('Accepted', 'Queued') {where}", params
		),
		"Department Queue Waiting Report",
	)


def _since(days: int = 90) -> dict:
	return {"since": add_days(getdate(today()), -days)}


def avg_resolution_hours():
	params = _since()
	where = _scope("t.sd_service_department", params)
	v = _value(
		f"""select avg(t.sd_resolution_minutes) from `tabHD Ticket` t
		where t.status_category = 'Resolved' and t.sd_resolved_on >= %(since)s {where}""",
		params,
	)
	return _card(v / 60, "Average Working-Hour Resolution Report", "Float")


def avg_requester_response_hours():
	params = _since()
	where = _scope("c.department", params)
	v = _value(
		f"""select avg(c.response_minutes) from `tabHelpdesk Clarification Log` c
		where c.status = 'Responded' and c.requested_on >= %(since)s {where}""",
		params,
	)
	return _card(v / 60, "Requester-wise Average Response Time", "Float")


def avg_approval_wait_hours():
	params = _since()
	where = _scope("a.requesting_department", params, users=("a.approver",))
	v = _value(
		f"""select avg(a.pending_minutes) from `tabHelpdesk Approval Log` a
		where a.status in ('Approved', 'Rejected', 'Returned for Clarification') and a.requested_on >= %(since)s {where}""",
		params,
	)
	return _card(v / 60, "Approver-wise Delay Report", "Float")


def avg_transfer_acceptance_hours():
	params = _since()
	where = _scope("h.to_department", params)
	v = _value(
		f"""select avg(h.acceptance_wait_minutes) from `tabHelpdesk Department Handover Log` h
		where h.status = 'Accepted' and h.transfer_type != 'Initial' and h.transfer_on >= %(since)s {where}""",
		params,
	)
	return _card(v / 60, "Department Acceptance Delay Report", "Float")


def sla_compliance():
	params = _since()
	where = _scope("t.sd_service_department", params)
	r = frappe.db.sql(
		f"""select sum(t.sd_resolution_sla = 'Met'), sum(t.sd_resolution_sla = 'Breached') from `tabHD Ticket` t
		where t.sd_resolved_on >= %(since)s {where}""",
		params,
	)[0]
	met, breached = flt(r[0]), flt(r[1])
	return _card(100.0 * met / (met + breached) if met + breached else 0, "SLA Compliance Report", "Percent")


def reopen_percent():
	params = _since()
	where = _scope("t.sd_service_department", params)
	r = frappe.db.sql(
		f"""select sum(t.sd_reopen_count > 0), count(*) from `tabHD Ticket` t
		where coalesce(t.sd_registered_on, t.creation) >= %(since)s {where}""",
		params,
	)[0]
	return _card(100.0 * flt(r[0]) / flt(r[1]) if flt(r[1]) else 0, "Reopened Ticket Report", "Percent")


def requester_satisfaction():
	params = _since()
	where = _scope("t.sd_service_department", params)
	v = _value(
		f"""select avg(t.feedback_rating) from `tabHD Ticket` t
		where t.feedback_rating > 0 and t.sd_resolved_on >= %(since)s {where}""",
		params,
	)
	return _card(v * 5, "Monthly MIS Report", "Float")


# ------------------------------------------------------------------ operational (spec §13)


def new_today():
	return _card(_tickets("date(coalesce(t.sd_registered_on, t.creation)) = %(today)s"), "Daily Ticket Register",
	             route_options={"from_date": today(), "to_date": today()})


def unassigned():
	return _card(_tickets(f"{OPEN} and ifnull(t._assign, '') in ('', '[]')"), "Open and Pending Ticket Report")


def due_today():
	return _card(_tickets(f"{OPEN} and date(t.sd_resolution_due) = %(today)s"), "Open and Pending Ticket Report")


def approvals_due_today():
	params = {"today": getdate(today())}
	where = _scope("a.requesting_department", params, users=("a.approver",))
	return _card(
		_value(f"select count(*) from `tabHelpdesk Approval Log` a where a.status = 'Pending' and date(a.due_on) <= %(today)s {where}", params),
		"Pending Approval Register",
	)


def activities_in_progress():
	params = {}
	where = _scope("x.department", params, users=("x.assigned_employee",))
	return _card(
		_value(f"select count(*) from `tabHelpdesk Activity Log` x where x.status = 'In Progress' {where}", params), "Ticket Activity Log",
		route_options={"activity_status": "In Progress"},
	)


def no_recent_update():
	hours = flt(frappe.db.get_single_value("Helpdesk Service Desk Settings", "no_update_alert_hours")) or 16
	params = {}
	rows = frappe.db.sql(
		f"select t.modified, t.sd_service_department from `tabHD Ticket` t where {OPEN} {_scope('t.sd_service_department', params)}",
		params,
		as_dict=True,
	)
	now = now_datetime()
	count = sum(1 for r in rows if minutes_between(r.modified, now, department=r.sd_service_department) >= hours * 60)
	return _card(count, "Open and Pending Ticket Report")


def pending_clarifications():
	params = {}
	where = _scope("c.department", params, users=("c.requested_by",))
	return _card(
		_value(f"select count(*) from `tabHelpdesk Clarification Log` c where c.status = 'Pending' {where}", params),
		"Requester Clarification Pending Register",
	)


def waiting_materials():
	return _card(_tickets(f"{OPEN} and t.sd_operational_stage = 'Waiting for Vendor/Material'"), "Open and Pending Ticket Report")


def awaiting_confirmation():
	return _card(_tickets("t.status = 'Awaiting Confirmation'"), "Open and Pending Ticket Report", route_options={"status": "Awaiting Confirmation"})


# ------------------------------------------------------------------ approver view


def my_pending_approvals():
	return _approval_card(
		_value("select count(*) from `tabHelpdesk Approval Log` where status = 'Pending' and approver = %s", (frappe.session.user,)),
		mine=True,
	)


def my_overdue_approvals():
	return _approval_card(
		_value(
			"select count(*) from `tabHelpdesk Approval Log` where status = 'Pending' and approver = %s and due_on < %s",
			(frappe.session.user, now_datetime()),
		),
		mine=True,
		overdue=True,
	)


# Number Card "method" must point at a whitelisted function taking ``filters``.
CARD_FUNCTIONS = {
	name: fn
	for name, fn in list(globals().items())
	if callable(fn) and not name.startswith("_") and fn.__module__ == __name__ and name not in ("CARD_FUNCTIONS",)
}


def _whitelisted(fn):
	def card(filters=None):
		return fn()

	card.__name__ = fn.__name__
	card.__doc__ = fn.__doc__
	return frappe.whitelist()(card)


for _name, _fn in CARD_FUNCTIONS.items():
	globals()[_name] = _whitelisted(_fn)
