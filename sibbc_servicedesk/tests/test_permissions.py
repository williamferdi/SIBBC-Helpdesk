"""Spec §19 integrity & security: unauthorised departments cannot access restricted records,
document-level and field-level checks are enforced server-side (spec §16).

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_permissions
"""

import frappe

from sibbc_servicedesk import demo
from sibbc_servicedesk.tests.utils import TEST_DEPARTMENT, TEST_EMPLOYEE_IDS, TEST_USER_PREFIX, ServiceDeskTestCase

STAGE = "Helpdesk Department Workflow Stage"
IT_AGENT = f"{TEST_USER_PREFIX}it.agent@example.com"
MANAGER = f"{TEST_USER_PREFIX}manager@example.com"


class TestPermissions(ServiceDeskTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.people = demo.ensure_people(TEST_USER_PREFIX, TEST_DEPARTMENT, TEST_EMPLOYEE_IDS[0])
		cls.r = demo.build(cls.people, "SD permissions scenario")
		for email, roles in ((IT_AGENT, ["Agent", "Department Coordinator"]), (MANAGER, ["Management Viewer"])):
			if not frappe.db.exists("User", email):
				frappe.get_doc({"doctype": "User", "email": email, "first_name": "Perm", "send_welcome_email": 0,
				                "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
		it = frappe.get_doc("Helpdesk Department", "IT")
		it.append("members", {"user": IT_AGENT, "member_role": "Coordinator"})
		it.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Helpdesk Department")
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")

	def records(self):
		r = self.r
		return [(STAGE, r.media_stage), (STAGE, r.printing_stage), ("Helpdesk Approval Log", r.approval),
		        ("Helpdesk Clarification Log", r.clarification), ("Helpdesk Activity Log", r.activities[0])]

	def test_other_department_cannot_read(self):
		frappe.set_user(IT_AGENT)
		for doctype, name in self.records():
			with self.subTest(record=name):
				self.assertFalse(frappe.has_permission(doctype, "read", doc=name), f"IT agent can read {doctype} {name}")
				self.assertNotIn(name, frappe.get_list(doctype, pluck="name"))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(STAGE, self.r.media_stage).check_permission("read")

	def test_own_department_can_read_ticket_history(self):
		frappe.set_user(self.people["printing"])
		# Printing sees its own stage and the Media stage of a ticket it handled (handover context)
		self.assertTrue(frappe.has_permission(STAGE, "read", doc=self.r.printing_stage))
		self.assertTrue(frappe.has_permission(STAGE, "read", doc=self.r.media_stage))
		self.assertIn(self.r.printing_stage, frappe.get_list(STAGE, pluck="name"))

	def test_approver_sees_own_approvals_only(self):
		frappe.set_user(self.people["approver"])
		self.assertTrue(frappe.has_permission("Helpdesk Approval Log", "read", doc=self.r.approval))
		self.assertFalse(frappe.has_permission(STAGE, "read", doc=self.r.media_stage))

	def test_management_sees_everything(self):
		frappe.set_user(MANAGER)
		for doctype, name in self.records():
			self.assertTrue(frappe.has_permission(doctype, "read", doc=name), f"{doctype} {name}")
		# but cannot change workflow records
		self.assertFalse(frappe.has_permission(STAGE, "write", doc=self.r.media_stage))

	def test_amount_field_level(self):
		self.assertEqual(frappe.get_meta("Helpdesk Approval Log").get_field("amount").permlevel, 1)
		frappe.set_user(self.people["media"])
		permitted = frappe.model.get_permitted_fields("Helpdesk Approval Log", user=self.people["media"])
		self.assertNotIn("amount", permitted)
		frappe.set_user("Administrator")
		self.assertIn("amount", frappe.model.get_permitted_fields("Helpdesk Approval Log", user="Administrator"))

	def test_unauthorised_actions_rejected(self):
		from sibbc_servicedesk.services import approval as apr
		from sibbc_servicedesk.services import stage as svc

		frappe.set_user(IT_AGENT)
		with self.assertRaises(frappe.PermissionError):
			svc.send_back(self.r.printing_stage, "not mine")
		frappe.set_user(self.people["media"])
		with self.assertRaises(frappe.PermissionError):
			apr.decide(self.r.approval, "Rejected", "I am not the approver")
		# system fields cannot be edited even by a permitted user
		stage = frappe.get_doc(STAGE, self.r.media_stage)
		stage.execution_minutes = 1
		with self.assertRaises(frappe.PermissionError):
			stage.save()
