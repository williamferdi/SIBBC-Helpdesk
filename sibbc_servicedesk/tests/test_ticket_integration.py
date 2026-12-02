"""Phase 2 integration tests: HD Ticket routing, SLA deadlines, Helpdesk SLA sync,
closure guard + exception, resolution metrics, reopen history.

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_ticket_integration
"""

from unittest.mock import patch

import frappe
from sibbc_servicedesk.tests.utils import ServiceDeskTestCase
from frappe.utils import get_datetime

from sibbc_servicedesk import api
from sibbc_servicedesk.engine.calendar_loader import due_after, to_time
from sibbc_servicedesk.services import closure
from sibbc_servicedesk.services.hd_sla_sync import HOLIDAY_LIST

REQUESTER = "sd.test.requester@example.com"
REQ_DEPT = "SD Test Requesting Dept"


def make_requester():
	if not frappe.db.exists("User", REQUESTER):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": REQUESTER,
				"first_name": "SD Test",
				"last_name": "Requester",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("Helpdesk Department", REQ_DEPT):
		frappe.get_doc({"doctype": "Helpdesk Department", "department_name": REQ_DEPT}).insert(ignore_permissions=True)
	if not frappe.db.exists("Helpdesk Employee Profile", "SDT-0001"):
		frappe.get_doc(
			{
				"doctype": "Helpdesk Employee Profile",
				"employee_id": "SDT-0001",
				"user": REQUESTER,
				"department": REQ_DEPT,
			}
		).insert(ignore_permissions=True)


def make_ticket(category="Design and Printing", **kw):
	doc = frappe.get_doc(
		{
			"doctype": "HD Ticket",
			"subject": "SD integration test ticket",
			"description": "Please design and print 200 brochures.",
			"raised_by": REQUESTER,
			"sd_service_category": category,
			**kw,
		}
	)
	doc.insert(ignore_permissions=True)
	# Helpdesk touches the ticket again after insert (assignment etc.); work on a fresh copy.
	return frappe.get_doc("HD Ticket", doc.name)


def finish_current_stage(ticket: str):
	"""Accept, start and complete the ticket's current stage as Administrator."""
	from sibbc_servicedesk.services import stage as svc

	stage = svc.current_stage(ticket)
	svc.accept(stage)
	svc.start(stage.name)
	svc.complete(stage.name)


class TestTicketIntegration(ServiceDeskTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		make_requester()

	def test_routing_and_requester(self):
		t = make_ticket()
		self.assertEqual(t.sd_requester_employee_id, "SDT-0001")
		self.assertEqual(t.sd_requesting_department, REQ_DEPT)
		self.assertEqual(t.sd_category, "Design and Printing")
		self.assertIsNone(t.sd_subcategory)
		self.assertEqual(t.sd_service_department, "Media")
		self.assertEqual(t.agent_group, "Media")
		self.assertEqual(t.priority, "Medium")
		# routed tickets wait for the department to accept their first stage
		self.assertEqual(t.sd_operational_stage, "Awaiting Acceptance")

	def test_sla_rule_and_working_hour_deadlines(self):
		t = make_ticket()
		self.assertEqual(t.sd_sla_rule, "Priority - Medium")
		rule = frappe.get_doc("Helpdesk SLA Rule", "Priority - Medium")
		self.assertEqual(
			get_datetime(t.sd_first_response_due),
			due_after(t.sd_registered_on, rule.first_response_hours, department="Media"),
		)
		self.assertEqual(
			get_datetime(t.sd_resolution_due),
			due_after(t.sd_registered_on, rule.resolution_hours, department="Media"),
		)

	def test_priority_change_replans(self):
		t = make_ticket()
		t.priority = "Urgent"
		t.save(ignore_permissions=True)
		self.assertEqual(t.sd_sla_rule, "Priority - Urgent")
		self.assertEqual(
			get_datetime(t.sd_resolution_due),
			due_after(t.sd_registered_on, 8, department="Media"),
		)

	def test_category_change_reroutes(self):
		t = make_ticket()
		first_stage = t.sd_current_stage
		t.sd_service_category = "IT - General"
		t.save(ignore_permissions=True)
		t.reload()
		self.assertEqual(t.sd_service_department, "IT")
		self.assertEqual(t.agent_group, "IT")
		# not yet accepted -> the Media stage is cancelled and an IT stage opened
		self.assertEqual(frappe.db.get_value("Helpdesk Department Workflow Stage", first_stage, "status"), "Cancelled")
		new_stage = frappe.get_doc("Helpdesk Department Workflow Stage", t.sd_current_stage)
		self.assertEqual(new_stage.department, "IT")
		self.assertEqual(frappe.db.get_value("Helpdesk Department Handover Log", new_stage.inbound_handover, "transfer_type"), "Reassignment")

	def test_helpdesk_sla_follows_calendar(self):
		sla = frappe.get_doc("HD Service Level Agreement", {"default_sla": 1})
		days = {r.workday: (to_time(r.start_time).hour, to_time(r.end_time).hour) for r in sla.support_and_resolution}
		self.assertEqual(days, {d: (9, 17) for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")})
		self.assertEqual(sla.holiday_list, HOLIDAY_LIST)
		medium = next(p for p in sla.priorities if p.priority == "Medium")
		self.assertEqual(float(medium.response_time), 4 * 3600)
		self.assertEqual(float(medium.resolution_time), 24 * 3600)

	def test_statuses_and_template(self):
		for name in ("Awaiting Requester", "Awaiting Approval", "Awaiting Confirmation"):
			self.assertEqual(frappe.db.get_value("HD Ticket Status", name, "category"), "Paused")
		fields = frappe.get_all("HD Ticket Template Field", {"parent": "Default"}, pluck="fieldname")
		self.assertIn("sd_service_category", fields)
		self.assertEqual(frappe.db.get_single_value("HD Settings", "restrict_tickets_by_agent_group"), 1)

	def test_resolution_metrics_close_and_reopen(self):
		t = make_ticket()
		finish_current_stage(t.name)
		t.reload()
		t.status = "Resolved"
		t.save(ignore_permissions=True)
		t.reload()
		self.assertIsNotNone(t.sd_resolved_on)
		self.assertEqual(t.sd_resolution_sla, "Met")
		self.assertEqual(t.sd_operational_stage, "Completed")
		self.assertGreaterEqual(t.sd_resolution_minutes, 0)

		t.status = "Closed"
		t.save(ignore_permissions=True)
		t.reload()
		self.assertIsNotNone(t.sd_closed_on)

		with self.assertRaisesRegex(frappe.ValidationError, "reason is required"):
			api.reopen_ticket(t.name, "  ")
		api.reopen_ticket(t.name, "Printed brochures were the wrong size")
		t.reload()
		self.assertEqual(t.status_category, "Open")
		self.assertEqual(t.sd_reopen_count, 1)
		self.assertIsNone(t.sd_closed_on)
		self.assertIsNone(t.sd_resolved_on)
		# reopened work waits for the department to accept the new rework stage
		self.assertEqual(t.sd_operational_stage, "Awaiting Acceptance")
		log = frappe.get_all(
			"Helpdesk Ticket Reopen Log", {"ticket": t.name}, ["reason", "reopen_number", "previous_status", "source"]
		)
		self.assertEqual(len(log), 1)
		self.assertEqual(log[0].reason, "Printed brochures were the wrong size")
		self.assertEqual(log[0].reopen_number, 1)
		self.assertEqual(log[0].previous_status, "Closed")
		self.assertEqual(log[0].source, "Agent")
		# reopened work gets a fresh rework stage; earlier stages are untouched
		stage = frappe.get_doc("Helpdesk Department Workflow Stage", t.sd_current_stage)
		self.assertEqual(stage.stage_number, 2)
		self.assertEqual(stage.stage_type, "Rework")
		self.assertEqual(frappe.db.get_value("Helpdesk Department Handover Log", stage.inbound_handover, "transfer_type"), "Reopen")

	def test_closure_guard_and_exception(self):
		t = make_ticket()
		fake = [{"doctype": "Helpdesk Approval Log", "name": "APR-TEST", "status": "Pending", "label": "approval"}]
		with patch.object(closure, "open_items", return_value=fake):
			t.status = "Resolved"
			with self.assertRaisesRegex(frappe.ValidationError, "cannot be resolved or closed"):
				t.save(ignore_permissions=True)
			t.reload()
			self.assertNotEqual(t.status_category, "Resolved")

			exc = frappe.get_doc({"doctype": "Helpdesk Closure Exception", "ticket": t.name, "reason": "Test"}).insert()
			self.assertEqual(exc.status, "Pending")
			# status may only change through approve/reject
			exc.status = "Approved"
			with self.assertRaisesRegex(frappe.ValidationError, "Approve / Reject"):
				exc.save()
			exc.reload()
			exc.approve("Approved for test")
			self.assertEqual(exc.status, "Approved")

			t.status = "Resolved"
			t.save(ignore_permissions=True)
			self.assertEqual(t.status_category, "Resolved")

	def test_empty_team_rule_disabled_and_reenabled(self):
		rule_name = frappe.db.get_value("HD Team", "Civil", "assignment_rule")
		self.assertTrue(rule_name)
		self.assertEqual(frappe.db.get_value("Assignment Rule", rule_name, "disabled"), 1)
		team = frappe.get_doc("HD Team", "Civil")
		team.append("users", {"user": "Administrator"})
		team.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Assignment Rule", rule_name, "disabled"), 0)
		team.users = []
		team.flags.ignore_mandatory = True
		team.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Assignment Rule", rule_name, "disabled"), 1)

	def test_portal_categories(self):
		options = api.portal_service_categories()
		values = {o["value"] for o in options}
		self.assertIn("IT - General", values)
		self.assertIn("Design and Printing", values)
