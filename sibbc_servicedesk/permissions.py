"""Document-level permissions for Service Desk records (spec §16).

Role permissions decide *what kind* of record a user may touch; these hooks decide *which*
records: staff see records of their own departments (as member, coordinator, head or HD Team
member), records assigned to / raised by / awaiting them, and records of tickets their
department has handled. Management Viewer, Helpdesk Administrator and System Manager see all.
Field-level restriction (approval amount) is permlevel 1 on the DocType itself.
"""

from __future__ import annotations

import frappe

from sibbc_servicedesk.reports.common import allowed_departments

STAGE_TABLE = "`tabHelpdesk Department Workflow Stage`"

# doctype -> (department fields, user fields, linked to a ticket)
RULES = {
	"Helpdesk Department Workflow Stage": (("department",), ("assigned_employee",), True),
	"Helpdesk Department Handover Log": (("to_department", "from_department"), ("requested_by", "accepted_by", "receiving_coordinator"), True),
	"Helpdesk Activity Log": (("department",), ("assigned_employee", "owner"), True),
	"Helpdesk Delay Log": (("department",), ("responsible_employee", "owner"), True),
	"Helpdesk Approval Log": (("requesting_department", "approver_department"), ("approver", "requesting_employee"), True),
	"Helpdesk Clarification Log": (("department",), ("requested_by",), True),
	"Helpdesk Timer Event": ((), ("recorded_by",), True),
	"Helpdesk Escalation Log": ((), (), True),
	"Helpdesk Ticket Reopen Log": ((), ("reopened_by",), True),
	"Helpdesk Closure Exception": (("service_department",), ("requested_by", "decided_by"), True),
}


def _condition(doctype: str, user: str | None = None) -> str:
	user = user or frappe.session.user
	allowed = allowed_departments(user)
	if allowed is None:
		return ""
	dept_fields, user_fields, by_ticket = RULES[doctype]
	table = f"`tab{doctype}`"
	esc_user = frappe.db.escape(user)
	ors = [f"{table}.`{f}` = {esc_user}" for f in user_fields]
	if allowed:
		depts = ", ".join(frappe.db.escape(d) for d in allowed)
		ors += [f"{table}.`{f}` in ({depts})" for f in dept_fields]
		if by_ticket:
			# tickets any of the user's departments has handled at some stage
			ors.append(f"{table}.`ticket` in (select s.ticket from {STAGE_TABLE} s where s.department in ({depts}))")
	return "(" + " or ".join(ors) + ")" if ors else "1=0"


def _has_permission(doc, ptype: str | None = None, user: str | None = None) -> bool:
	user = user or frappe.session.user
	if ptype == "create" or doc.is_new():
		return True  # creation rules live in the service layer (authz)
	allowed = allowed_departments(user)
	if allowed is None:
		return True
	dept_fields, user_fields, by_ticket = RULES[doc.doctype]
	if any(doc.get(f) == user for f in user_fields):
		return True
	if any(doc.get(f) in allowed for f in dept_fields if doc.get(f)):
		return True
	if by_ticket and doc.get("ticket") and allowed:
		return bool(
			frappe.db.sql(
				f"select 1 from {STAGE_TABLE} where ticket = %s and department in %s limit 1", (doc.ticket, tuple(allowed))
			)
		)
	return False


def _query(doctype):
	def fn(user=None, doctype=doctype):
		return _condition(doctype, user)

	fn.__name__ = "query_" + doctype.lower().replace(" ", "_")
	return fn


def _perm(doctype):
	def fn(doc, ptype=None, user=None, debug=False):
		return _has_permission(doc, ptype, user)

	fn.__name__ = "perm_" + doctype.lower().replace(" ", "_")
	return fn


# module-level callables referenced from hooks.py
for _doctype in RULES:
	globals()[_query(_doctype).__name__] = _query(_doctype)
	globals()[_perm(_doctype).__name__] = _perm(_doctype)


def hook_maps() -> tuple[dict, dict]:
	query = {dt: f"sibbc_servicedesk.permissions.{_query(dt).__name__}" for dt in RULES}
	perm = {dt: f"sibbc_servicedesk.permissions.{_perm(dt).__name__}" for dt in RULES}
	return query, perm
