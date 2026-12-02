"""Final acceptance requirement (spec §20): a complete lifecycle across departments with an
approval, a requester clarification, multiple activities, a delayed transfer with escalation,
the final handover and requester confirmation - one ticket ID throughout - with every
timestamp-derived figure, delay, escalation, report row and audit record checked.

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_acceptance
Timeline: see sibbc_servicedesk/demo.py. Working hours Mon-Fri 09:00-17:00.
"""

from unittest.mock import patch

import frappe
from frappe.desk.query_report import run as run_report
from frappe.model.document import Document

from sibbc_servicedesk import demo
from sibbc_servicedesk.tests.utils import TEST_DEPARTMENT, TEST_EMPLOYEE_IDS, TEST_USER_PREFIX, ServiceDeskTestCase

STAGE = "Helpdesk Department Workflow Stage"


class TestFinalAcceptance(ServiceDeskTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.people = demo.ensure_people(TEST_USER_PREFIX, TEST_DEPARTMENT, TEST_EMPLOYEE_IDS[0])
		# Frappe skips Version rows while tests run (ignore_version = in_test); record them as in production
		original_save = Document._save

		def save_with_versions(self, ignore_permissions=None, ignore_version=None, *args, **kwargs):
			return original_save(self, ignore_permissions, False if ignore_version is None else ignore_version, *args, **kwargs)

		with patch.object(Document, "_save", save_with_versions):
			cls.r = demo.build(cls.people, "SD acceptance - annual day posters")
		frappe.set_user("Administrator")

	def test_one_ticket_id_throughout(self):
		r = self.r
		for doctype, name in ((STAGE, r.media_stage), (STAGE, r.printing_stage), ("Helpdesk Approval Log", r.approval),
		                      ("Helpdesk Clarification Log", r.clarification), *[("Helpdesk Activity Log", a) for a in r.activities]):
			self.assertEqual(frappe.db.get_value(doctype, name, "ticket"), r.ticket, name)
		self.assertEqual(frappe.db.count("HD Ticket", {"subject": "SD acceptance - annual day posters"}), 1)
		t = frappe.get_doc("HD Ticket", r.ticket)
		self.assertEqual((t.status, t.sd_stage_count, t.sd_transfer_count), ("Resolved", 2, 1))
		self.assertEqual(t.raised_by, self.people["requester"])
		self.assertEqual(t.sd_requester_employee_id, TEST_EMPLOYEE_IDS[0])

	def test_department_stage_timings(self):
		m = frappe.get_doc(STAGE, self.r.media_stage)
		# accepted after 30 min, queued 30 min, worked Mon 10:00 -> Tue 10:30 (8.5 h) minus
		# the 2 h clarification and 2 h approval waits = 4.5 h; handover waited Tue 10:30 -> Wed 09:00
		self.assertEqual(
			(m.transfer_wait_minutes, m.queue_wait_minutes, m.execution_minutes, m.paused_minutes, m.handover_wait_minutes),
			(30, 30, 270, 240, 390),
		)
		self.assertEqual((m.acceptance_sla, m.processing_sla, m.delay_minutes), ("Met", "Met", 0))
		p = frappe.get_doc(STAGE, self.r.printing_stage)
		self.assertEqual((p.previous_department, p.transfer_wait_minutes, p.queue_wait_minutes, p.execution_minutes), ("Media", 390, 30, 285))
		# 6.5 h to accept against a 4 h target -> 2.5 h department delay
		self.assertEqual((p.acceptance_sla, p.processing_sla, p.delay_minutes), ("Breached", "Met", 150))

	def test_approval_and_clarification(self):
		a = frappe.get_doc("Helpdesk Approval Log", self.r.approval)
		self.assertEqual((a.status, a.pending_minutes, a.sla_state, a.approver), ("Approved", 120, "Met", self.people["approver"]))
		c = frappe.get_doc("Helpdesk Clarification Log", self.r.clarification)
		self.assertEqual((c.status, c.response_minutes, c.sla_state, c.requested_from), ("Responded", 120, "Met", self.people["requester"]))

	def test_activities(self):
		acts = {a.description: a for a in frappe.get_all("Helpdesk Activity Log", {"ticket": self.r.ticket}, ["description", "working_minutes", "overrun", "department"])}
		self.assertEqual(len(acts), 3)
		self.assertEqual((acts["Draft poster design"].working_minutes, acts["Final artwork"].working_minutes), (120, 120))
		self.assertEqual((acts["Print 200 A3 posters"].working_minutes, acts["Print 200 A3 posters"].overrun), (270, 1))
		self.assertEqual(acts["Print 200 A3 posters"].department, "Printing")

	def test_ticket_resolution_and_confirmation(self):
		t = frappe.get_doc("HD Ticket", self.r.ticket)
		# delivered Wed 14:30 -> confirmed Thu 10:00 = 2.5 h + 1 h
		self.assertEqual(t.sd_confirmation_minutes, 210)
		# Mon 09:00 -> Thu 10:00 = 25 working hours, minus 4 h of requester / approval waiting
		self.assertEqual((t.sd_resolution_minutes, t.sd_excluded_wait_minutes, t.sd_resolution_sla), (1260, 240, "Met"))
		# requester feedback captured on confirmation (5/5, stored by Helpdesk as 0-1)
		self.assertEqual((t.feedback_rating, t.feedback_extra), (1.0, "Excellent posters, delivered as agreed."))

	def test_delays_and_escalation(self):
		delays = {
			d.responsibility: d
			for d in frappe.get_all("Helpdesk Delay Log", {"ticket": self.r.ticket},
			                        ["responsibility", "dependency_type", "working_minutes", "status", "delay_category", "source_rule"])
		}
		self.assertEqual((delays["Requester"].working_minutes, delays["Requester"].dependency_type), (120, "External"))
		self.assertEqual((delays["Approver"].working_minutes, delays["Approver"].delay_category), (120, "Approval pending"))
		esc_delay = delays["Department Coordinator"]
		self.assertEqual((esc_delay.working_minutes, esc_delay.status, esc_delay.source_rule), (150, "Closed", "Escalation: Transfer Not Accepted"))
		logs = frappe.get_all("Helpdesk Escalation Log", {"reference_name": self.r.printing_stage}, ["rule", "notified_users"])
		self.assertEqual([l.rule for l in logs], ["Transfer not accepted - coordinator"])
		self.assertIn(self.people["printing"], logs[0].notified_users)

	def test_handovers_and_history(self):
		handovers = frappe.get_all("Helpdesk Department Handover Log", {"ticket": self.r.ticket},
		                           ["transfer_type", "status", "acceptance_wait_minutes", "acceptance_sla"], order_by="creation")
		self.assertEqual([(h.transfer_type, h.status, h.acceptance_wait_minutes) for h in handovers],
		                 [("Initial", "Accepted", 30), ("Transfer", "Accepted", 390)])
		events = frappe.get_all("Helpdesk Timer Event", {"ticket": self.r.ticket, "scope": "Stage"}, ["event", "reason"], order_by="event_on")
		self.assertEqual([(e.event, e.reason) for e in events],
		                 [("Pause", "Requester Clarification"), ("Resume", "Requester Clarification"), ("Pause", "Approval"), ("Resume", "Approval")])

	def test_reports_show_the_lifecycle(self):
		history = run_report("Multi-Department Ticket History", {"ticket": self.r.ticket, "from_date": "2026-11-01", "to_date": "2026-11-30"})["result"]
		row = next(r for r in history if r["ticket"] == self.r.ticket)
		self.assertEqual(row["path"], "Media → Printing")
		stages = [r for r in run_report("Department Workflow Stage Register", {"ticket": self.r.ticket})["result"] if r.get("ticket") == self.r.ticket]
		self.assertEqual([s["department"] for s in sorted(stages, key=lambda s: s["stage_number"])], ["Media", "Printing"])
		deps = {r["responsibility"] for r in run_report("Dependency Delay Report", {"ticket": self.r.ticket})["result"]}
		self.assertTrue({"Requester", "Approver", "Department Coordinator"} <= deps)

	def test_audit_history(self):
		for doctype, name in (("HD Ticket", self.r.ticket), (STAGE, self.r.media_stage), (STAGE, self.r.printing_stage),
		                      ("Helpdesk Approval Log", self.r.approval), ("Helpdesk Clarification Log", self.r.clarification)):
			self.assertTrue(frappe.db.exists("Version", {"ref_doctype": doctype, "docname": name}), f"no audit trail for {doctype} {name}")
		statuses = []
		for v in frappe.get_all("Version", {"ref_doctype": "HD Ticket", "docname": self.r.ticket}, ["data"], order_by="creation"):
			for change in (frappe.parse_json(v.data) or {}).get("changed", []):
				if change[0] == "status":
					statuses.append(change[2])
		for status in ("Awaiting Requester", "Awaiting Approval", "Awaiting Confirmation", "Resolved"):
			self.assertIn(status, statuses)
