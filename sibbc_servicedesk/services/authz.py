"""Who may do what, decided server-side for every workflow action."""

from __future__ import annotations

import frappe
from frappe import _

ADMIN_ROLES = {"System Manager", "Helpdesk Administrator"}


def user_or_session(user: str | None) -> str:
	return user or frappe.session.user


def is_admin(user: str | None = None) -> bool:
	user = user_or_session(user)
	return user == "Administrator" or bool(ADMIN_ROLES & set(frappe.get_roles(user)))


def department_roles(department: str, user: str | None = None) -> set[str]:
	"""Roles a user holds inside a department: Head / Coordinator / Agent / Approver / Member / Team."""
	user = user_or_session(user)
	if not department:
		return set()
	dept = frappe.get_cached_doc("Helpdesk Department", department)
	roles = {r.member_role for r in dept.members if r.user == user}
	if dept.department_head == user:
		roles.add("Head")
	if dept.coordinator == user:
		roles.add("Coordinator")
	if dept.hd_team and frappe.db.exists("HD Team Member", {"parent": dept.hd_team, "user": user}):
		roles.add("Team")
	return roles


def can_coordinate(department: str, user: str | None = None) -> bool:
	return is_admin(user) or bool({"Coordinator", "Head"} & department_roles(department, user))


def can_work(department: str, assigned_employee: str | None = None, user: str | None = None) -> bool:
	user = user_or_session(user)
	if assigned_employee and assigned_employee == user:
		return True
	return is_admin(user) or bool({"Coordinator", "Head", "Agent", "Team"} & department_roles(department, user))


def require(condition: bool, message: str):
	if not condition:
		frappe.throw(message, frappe.PermissionError)


def require_coordinator(department: str):
	require(can_coordinate(department), _("Only the coordinator or head of {0} can do this").format(department))


def require_worker(department: str, assigned_employee: str | None = None):
	require(
		can_work(department, assigned_employee),
		_("Only members of {0} or the assigned employee can do this").format(department),
	)
