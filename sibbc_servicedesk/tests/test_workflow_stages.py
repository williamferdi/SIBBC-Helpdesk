"""Phase 3: department workflow stages, transfers, handovers, activities, delays (spec §5, §8, §9, §19).

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_workflow_stages

A fake clock (patched now_datetime in the service modules) drives every action so the
working-minute figures are exact under the Mon-Fri 09:00-17:00 calendar.
"""

from contextlib import ExitStack, contextmanager
from datetime import datetime
from unittest.mock import patch

import frappe
from sibbc_servicedesk.tests.utils import ServiceDeskTestCase

from sibbc_servicedesk import api
from sibbc_servicedesk.services import activity as act
from sibbc_servicedesk.services import stage as svc
from sibbc_servicedesk.tests.test_ticket_integration import REQUESTER, make_requester

STAGE = "Helpdesk Department Workflow Stage"
HANDOVER = "Helpdesk Department Handover Log"
OUTSIDER = "sd.test.outsider@example.com"

CLOCKED = (
	"sibbc_servicedesk.services.stage",
	"sibbc_servicedesk.services.timing",
	"sibbc_servicedesk.services.timers",
	"sibbc_servicedesk.services.activity",
	"sibbc_servicedesk.services.ticket",
	"sibbc_servicedesk.engine.calendar_loader",
)

# Week of Monday 23 Nov 2026
MON, TUE, WED = 23, 24, 25


def at(day: int, hour: int, minute: int = 0) -> datetime:
	return datetime(2026, 11, day, hour, minute)


@contextmanager
def clock(moment: datetime):
	with ExitStack() as stack:
		for module in CLOCKED:
			stack.enter_context(patch(f"{module}.now_datetime", return_value=moment))
		yield


def new_ticket(category="Design and Printing", moment=None):
	with clock(moment or at(MON, 10)):
		doc = frappe.get_doc(
			{
				"doctype": "HD Ticket",
				"subject": "SD workflow test",
				"description": "Design and print a banner.",
				"raised_by": REQUESTER,
				"sd_service_category": category,
			}
		).insert(ignore_permissions=True)
	return frappe.get_doc("HD Ticket", doc.name)


def stage_doc(name):
	return frappe.get_doc(STAGE, name)


class TestWorkflowStages(ServiceDeskTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		make_requester()
		if not frappe.db.exists("User", OUTSIDER):
			frappe.get_doc(
				{"doctype": "User", "email": OUTSIDER, "first_name": "Outsider", "send_welcome_email": 0,
				 "roles": [{"role": "Agent"}]}
			).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_initial_stage_created(self):
		t = new_ticket()
		self.assertTrue(t.sd_current_stage)
		s = stage_doc(t.sd_current_stage)
		self.assertEqual((s.department, s.status, s.stage_number, s.stage_type), ("Media", "Awaiting Acceptance", 1, "Design"))
		self.assertEqual(s.transfer_initiated_on, t.sd_registered_on)
		h = frappe.get_doc(HANDOVER, s.inbound_handover)
		self.assertEqual((h.transfer_type, h.status, h.to_department), ("Initial", "Pending", "Media"))
		self.assertEqual(t.sd_operational_stage, "Awaiting Acceptance")
		actions = {a["action"] for a in api.workflow_actions(t.name)}
		self.assertIn("accept", actions)

	def test_requester_who_is_an_agent_confirms_from_the_agent_screen(self):
		"""Ticket 0517: the requester is an agent, so sees the agent screen and needs the confirm action there."""
		with clock(at(MON, 10)):
			doc = frappe.get_doc(
				{"doctype": "HD Ticket", "subject": "SD agent requester test", "description": "Banner.",
				 "raised_by": OUTSIDER, "sd_service_category": "Design and Printing"}
			).insert(ignore_permissions=True)
		media = frappe.db.get_value("HD Ticket", doc.name, "sd_current_stage")
		with clock(at(MON, 11)):
			svc.accept(media)
			svc.start(media)
			svc.complete(media)
		frappe.set_user(OUTSIDER)
		self.assertNotIn("confirm_completion", {a["action"] for a in svc.available_actions(doc.name)})
		frappe.set_user("Administrator")
		with clock(at(MON, 12)):
			svc.request_confirmation(doc.name)
		self.assertNotIn("confirm_completion", {a["action"] for a in svc.available_actions(doc.name)})
		frappe.set_user(OUTSIDER)
		self.assertIn("confirm_completion", {a["action"] for a in svc.available_actions(doc.name)})
		with clock(at(MON, 14)):
			api.confirm_completion(doc.name, rating=4, comment="Good work")
		frappe.set_user("Administrator")
		status, rating, confirmed = frappe.db.get_value("HD Ticket", doc.name, ["status", "feedback_rating", "sd_confirmed_on"])
		self.assertEqual((status, round(float(rating), 2), bool(confirmed)), ("Resolved", 0.8, True))
		# resolved / closed: no stage actions; the ticket must be reopened with a reason first (0517)
		self.assertEqual(svc.available_actions(doc.name), [])
		for action in ("request_confirmation", "transfer"):
			with self.assertRaisesRegex(frappe.ValidationError, "Reopen it with a reason"):
				api.workflow_do(doc.name, action, to_department="Printing")
		with self.assertRaisesRegex(frappe.ValidationError, "Reopen it with a reason"):
			svc.request_confirmation(doc.name)
		self.assertEqual(frappe.db.get_value("HD Ticket", doc.name, "status"), "Resolved")

	def test_media_to_printing_to_requester(self):
		"""Spec §19 transfer tests: one ticket ID, a stage per department, separate timings."""
		t = new_ticket(moment=at(MON, 10))
		media = t.sd_current_stage
		with clock(at(MON, 11)):
			svc.accept(media)
			svc.assign(media, "Administrator")
		with clock(at(MON, 13)):
			svc.start(media)
		with clock(at(MON, 14)):
			svc.hold(media, "Vendor / Material", "Waiting for paper stock")
		with clock(at(MON, 15)):
			svc.resume(media)
		with clock(at(MON, 16)):
			svc.complete(media, "Design approved")
			printing = svc.transfer(media, "Printing", "Print 200 copies").name
		with clock(at(TUE, 10)):
			svc.accept(printing)
		with clock(at(TUE, 11)):
			svc.start(printing)
		with clock(at(TUE, 15)):
			svc.complete(printing)
			svc.request_confirmation(t.name, "Collect from Printing")

		frappe.set_user(REQUESTER)
		with clock(at(WED, 10)):
			api.confirm_completion(t.name)
		frappe.set_user("Administrator")

		m, p = stage_doc(media), stage_doc(printing)
		# Media: accepted after 1 h, queued 2 h, worked 13-16 with a 1 h vendor hold
		self.assertEqual(m.transfer_wait_minutes, 60)
		self.assertEqual(m.queue_wait_minutes, 120)
		self.assertEqual(m.execution_minutes, 120)
		self.assertEqual(m.paused_minutes, 60)
		# Media handover Mon 16:00 -> Printing accepted Tue 10:00 = 1 h + 1 h
		self.assertEqual(m.handover_wait_minutes, 120)
		self.assertEqual(m.next_department, "Printing")
		self.assertEqual((m.acceptance_sla, m.processing_sla, m.delay_minutes), ("Met", "Met", 0))
		# Printing
		self.assertEqual((p.previous_department, p.stage_number, p.status), ("Media", 2, "Completed"))
		self.assertEqual(p.transfer_wait_minutes, 120)
		self.assertEqual(p.queue_wait_minutes, 60)
		self.assertEqual(p.execution_minutes, 240)

		t.reload()
		self.assertEqual(t.status, "Resolved")
		self.assertEqual(t.sd_transfer_count, 1)
		self.assertEqual(t.sd_stage_count, 2)
		# delivered Tue 15:00 -> confirmed Wed 10:00 = 2 h + 1 h
		self.assertEqual(t.sd_confirmation_minutes, 180)
		self.assertEqual(frappe.db.count(STAGE, {"ticket": t.name}), 2)
		handovers = frappe.get_all(HANDOVER, {"ticket": t.name}, ["transfer_type", "status", "acceptance_wait_minutes"], order_by="creation")
		self.assertEqual([(h.transfer_type, h.status) for h in handovers], [("Initial", "Accepted"), ("Transfer", "Accepted")])
		self.assertEqual(handovers[1].acceptance_wait_minutes, 120)
		# the vendor hold is recorded as a closed external delay, not charged to Media
		delay = frappe.get_all("Helpdesk Delay Log", {"stage": media}, ["delay_category", "responsibility", "dependency_type", "working_minutes", "status"])
		self.assertEqual(len(delay), 1)
		self.assertEqual((delay[0].delay_category, delay[0].responsibility, delay[0].dependency_type), ("Vendor delay", "Vendor", "External"))
		self.assertEqual((delay[0].working_minutes, delay[0].status), (60, "Closed"))
		self.assertEqual(frappe.db.count("Helpdesk Timer Event", {"stage": media}), 2)

	def test_unaccepted_transfer_breaches_acceptance_sla(self):
		t = new_ticket(moment=at(MON, 9))
		# Media acceptance target is 4 working hours; still waiting at Tue 12:00 = 8 + 3 = 11 h
		with clock(at(TUE, 12)):
			s = stage_doc(t.sd_current_stage)
			from sibbc_servicedesk.services import timing

			timing.recompute_stage(s)
		self.assertEqual(s.transfer_wait_minutes, 11 * 60)
		self.assertEqual(s.acceptance_sla, "Breached")
		self.assertEqual(s.delay_minutes, 7 * 60)

	def test_reject_transfer_returns_work(self):
		t = new_ticket()
		media = t.sd_current_stage
		svc.accept(media)
		svc.start(media)
		svc.complete(media)
		printing = svc.transfer(media, "Printing", "please print").name
		rework = svc.send_back(printing, "Artwork resolution too low")
		self.assertEqual(stage_doc(printing).status, "Returned")
		h = frappe.get_doc(HANDOVER, stage_doc(printing).inbound_handover)
		self.assertEqual((h.status, h.rejection_reason), ("Rejected", "Artwork resolution too low"))
		self.assertEqual((rework.department, rework.stage_type, rework.rework_count), ("Media", "Rework", 1))
		t.reload()
		self.assertEqual((t.sd_current_stage, t.sd_rework_count, t.agent_group), (rework.name, 1, "Media"))

	def test_department_edit_after_acceptance_requires_transfer(self):
		t = new_ticket()
		svc.accept(t.sd_current_stage)
		t.reload()
		t.sd_service_category = "IT - General"
		with self.assertRaisesRegex(frappe.ValidationError, "Use the Transfer action"):
			t.save(ignore_permissions=True)

	def test_open_stage_blocks_closure(self):
		t = new_ticket()
		t.status = "Resolved"
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be resolved or closed"):
			t.save(ignore_permissions=True)

	def test_activities(self):
		t = new_ticket(moment=at(MON, 9))
		with clock(at(MON, 9)):
			svc.accept(t.sd_current_stage)
			a = frappe.get_doc(
				{"doctype": "Helpdesk Activity Log", "ticket": t.name, "activity_category": "Design",
				 "description": "Draft banner", "estimated_hours": 1}
			).insert()
			self.assertEqual((a.stage, a.department, a.status), (t.sd_current_stage, "Media", "Pending"))
			act.start(a.name)
		# first activity started the department's work
		self.assertEqual(stage_doc(t.sd_current_stage).status, "In Progress")
		with clock(at(MON, 10)):
			act.hold(a.name, "waiting for logo")
		with clock(at(MON, 11)):
			act.resume(a.name)
		with self.assertRaisesRegex(frappe.ValidationError, "activities first"):
			with clock(at(MON, 11)):
				svc.complete(t.sd_current_stage)
		with clock(at(MON, 12)):
			act.complete(a.name)
		a.reload()
		self.assertEqual((a.working_minutes, a.paused_minutes, a.overrun), (120, 60, 1))
		# activity records cannot be edited outside the workflow
		a.working_minutes = 5
		with self.assertRaises(frappe.PermissionError):
			a.save()

	def test_outsider_cannot_accept(self):
		t = new_ticket()
		frappe.set_user(OUTSIDER)
		with self.assertRaises(frappe.PermissionError):
			svc.accept(t.sd_current_stage)
		# an agent outside the team either cannot open the ticket or is offered nothing
		try:
			self.assertEqual(api.workflow_actions(t.name), [])
		except frappe.PermissionError:
			pass

	def test_stage_fields_are_protected(self):
		t = new_ticket()
		s = stage_doc(t.sd_current_stage)
		s.status = "Completed"
		with self.assertRaises(frappe.PermissionError):
			s.save()
		s.reload()
		s.delay_reason = "Short of staff"  # editable note
		s.save()
