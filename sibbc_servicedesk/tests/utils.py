"""Shared test base: tests must never leave data behind.

Frappe's e-mail queue commits while sending (and test-mode notifications send at once),
which turned rolled-back test data into committed data. The base class mutes e-mail and
turns ``frappe.db.commit`` into a no-op for the duration of each test class, then rolls
back and, as a last line of defence, purges anything carrying the test markers.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

TEST_USER_PREFIX = "sd.test."
TEST_TICKET_PREFIX = "SD "  # every test ticket subject starts with this
TEST_DEPARTMENT = "SD Test Requesting Dept"
TEST_EMPLOYEE_IDS = ("SDT-0001",)


class ServiceDeskTestCase(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.flags.mute_emails = True
		cls._commit_patch = patch.object(frappe.db, "commit", lambda *a, **k: None)
		cls._commit_patch.start()

	@classmethod
	def tearDownClass(cls):
		cls._commit_patch.stop()
		frappe.db.rollback()
		frappe.set_user("Administrator")
		purge_test_data()
		frappe.db.commit()
		frappe.flags.mute_emails = False
		super().tearDownClass()


def purge_test_data(verbose: bool = False) -> dict:
	"""Delete test tickets, everything linked to them, and the test users / masters."""
	frappe.set_user("Administrator")
	counts: dict[str, int] = {}
	tickets = frappe.get_all("HD Ticket", {"subject": ["like", f"{TEST_TICKET_PREFIX}%"]}, pluck="name")
	users = frappe.get_all("User", {"name": ["like", f"{TEST_USER_PREFIX}%"]}, pluck="name")

	if tickets:
		# every Link field pointing at HD Ticket (standard and custom)
		links = frappe.get_all("DocField", {"fieldtype": "Link", "options": "HD Ticket"}, ["parent", "fieldname"])
		links += frappe.get_all("Custom Field", {"fieldtype": "Link", "options": "HD Ticket"}, ["dt as parent", "fieldname"])
		for row in links:
			if row.parent == "HD Ticket" or frappe.get_meta(row.parent).istable or frappe.get_meta(row.parent).issingle:
				continue
			n = frappe.db.count(row.parent, {row.fieldname: ["in", tickets]})
			if n:
				frappe.db.delete(row.parent, {row.fieldname: ["in", tickets]})
				counts[row.parent] = counts.get(row.parent, 0) + n
		for doctype, dt_field, name_field in (
			("Communication", "reference_doctype", "reference_name"),
			("ToDo", "reference_type", "reference_name"),
			("Comment", "reference_doctype", "reference_name"),
			("Version", "ref_doctype", "docname"),
			("Notification Log", "document_type", "document_name"),
			("Email Queue", "reference_doctype", "reference_name"),
			("File", "attached_to_doctype", "attached_to_name"),
		):
			n = frappe.db.count(doctype, {dt_field: "HD Ticket", name_field: ["in", tickets]})
			if n:
				frappe.db.delete(doctype, {dt_field: "HD Ticket", name_field: ["in", tickets]})
				counts[doctype] = counts.get(doctype, 0) + n
		for name in tickets:
			frappe.delete_doc("HD Ticket", name, force=True, ignore_permissions=True, ignore_on_trash=True, delete_permanently=True)
		counts["HD Ticket"] = len(tickets)

	# notifications / logs about test records that no longer exist
	for doctype in ("Notification Log",):
		n = frappe.db.count(doctype, {"for_user": ["in", users or [""]]})
		if n:
			frappe.db.delete(doctype, {"for_user": ["in", users]})
			counts[doctype] = counts.get(doctype, 0) + n

	# masters touched by tests
	for dept_name in frappe.get_all("Helpdesk Department", pluck="name"):
		dept = frappe.get_doc("Helpdesk Department", dept_name)
		changed = False
		if dept.coordinator in users:
			dept.coordinator = None
			changed = True
		if dept.department_head in users:
			dept.department_head = None
			changed = True
		kept = [m for m in dept.members if m.user not in users]
		if len(kept) != len(dept.members):
			dept.members = kept
			changed = True
		if changed:
			dept.flags.ignore_permissions = True
			dept.save()
			counts["Helpdesk Department (restored)"] = counts.get("Helpdesk Department (restored)", 0) + 1
	for team_name in frappe.get_all("HD Team", pluck="name"):
		team = frappe.get_doc("HD Team", team_name)
		kept = [u for u in team.users if u.user not in users]
		if len(kept) != len(team.users):
			team.users = kept
			team.flags.ignore_permissions = True
			team.flags.ignore_mandatory = True
			team.save()
			counts["HD Team (restored)"] = counts.get("HD Team (restored)", 0) + 1
	for employee_id in TEST_EMPLOYEE_IDS:
		if frappe.db.exists("Helpdesk Employee Profile", employee_id):
			frappe.delete_doc("Helpdesk Employee Profile", employee_id, force=True, ignore_permissions=True)
			counts["Helpdesk Employee Profile"] = counts.get("Helpdesk Employee Profile", 0) + 1
	if frappe.db.exists("Helpdesk Department", TEST_DEPARTMENT):
		frappe.delete_doc("Helpdesk Department", TEST_DEPARTMENT, force=True, ignore_permissions=True)
		counts["Helpdesk Department"] = 1
	for user in users:
		if frappe.db.exists("HD Agent", {"user": user}):
			frappe.delete_doc("HD Agent", frappe.db.get_value("HD Agent", {"user": user}), force=True, ignore_permissions=True)
		for contact in frappe.get_all("Contact", {"user": user}, pluck="name") + frappe.get_all("Contact", {"email_id": user}, pluck="name"):
			frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
		frappe.delete_doc("User", user, force=True, ignore_permissions=True)
	if users:
		counts["User"] = len(users)
	frappe.clear_cache()
	if verbose:
		print(counts)
	return counts


def purge_and_commit():
	"""bench --site erp.sibbc.org execute sibbc_servicedesk.tests.utils.purge_and_commit"""
	counts = purge_test_data(verbose=True)
	frappe.db.commit()
	return counts
